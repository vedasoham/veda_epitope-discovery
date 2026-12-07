"""The cutover: the environment list, the launcher, and the built client.

Phase 5 replaces four installer files and edits six (installer/cutover.patch).
Three of those changes are the kind that cannot be checked by reading:

  * The launcher is a GENERATOR. installer/lib/launcher.sh is shell that
    writes shell, and a quoting mistake in the heredoc produces a file that
    is syntactically broken, or -- worse -- one that is valid and silently
    missing a line. The whole reason the launcher exists is the environment
    scrubbing it performs, so each scrub is asserted on the generated text.

  * The dependency list is what makes `./install.sh --only envs` produce a
    working app. "Streamlit is gone" has to mean gone from the list, not
    gone from the imports.

  * The client bundle is tracked in the repository (decision 28.3), which
    buys the zero-Node install and introduces exactly one new failure mode:
    a half-committed bundle whose index.html names assets that are not
    there. That is a blank page with a 404 in the console, and nothing in a
    terminal.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
INSTALLER = ROOT / "installer"
PIP_TXT = INSTALLER / "envs" / "veda-ui.pip.txt"
UI_YML = INSTALLER / "envs" / "veda-ui.yml"
LAUNCHER = INSTALLER / "lib" / "launcher.sh"
DIST = ROOT / "web" / "dist"


def requirements():
    """The requirement lines, comments and blanks dropped."""
    return [line.strip() for line in PIP_TXT.read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


# --- the environment --------------------------------------------------------

def test_the_four_additions_are_there():
    names = {re.split(r"[=<>\[]", line)[0] for line in requirements()}
    assert {"fastapi", "uvicorn", "python-multipart", "sse-starlette"} <= names


def test_uvicorn_brings_its_extras():
    """[standard] is not cosmetic: websockets carries the telemetry socket,
    and without it uvicorn falls back to a pure-Python implementation."""
    assert any(line.startswith("uvicorn[standard]==") for line in requirements())


@pytest.mark.parametrize("gone", ["streamlit", "watchdog", "plotly",
                                  "matplotlib-venn", "pybiolib"])
def test_what_the_cutover_removes_is_removed(gone):
    names = {re.split(r"[=<>\[]", line)[0] for line in requirements()}
    assert gone not in names


def test_every_requirement_is_pinned():
    """§27.1: "Pin versions at scaffold time." An unpinned line is how the
    installed environment came to hold psutil 7.2.1 against a suite that
    passes on 7.2.2."""
    loose = [line for line in requirements() if "==" not in line]
    assert loose == []


def test_nothing_in_the_package_imports_what_was_dropped():
    """The removals are only safe while they stay unimported. This is the
    grep the pip file's own comment tells you to re-run."""
    offenders = []
    for path in sorted((ROOT / "veda").rglob("*.py")):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if re.match(r"(import|from)\s+(plotly|matplotlib|streamlit)\b",
                        stripped):
                offenders.append(f"{path.name}:{number}: {stripped}")
    assert offenders == []


def test_the_conda_half_still_has_what_deeploc_needs():
    """matplotlib-base and setuptools<81 are both load-bearing for DeepLoc2,
    which imports matplotlib and pkg_resources directly. Dropping either
    fails at prediction time, long after the install reports success."""
    text = UI_YML.read_text()
    assert "matplotlib-base" in text
    assert "setuptools<81" in text


# --- the launcher -----------------------------------------------------------

#: The list the launcher unsets, which must match veda/config.py:SCRUB_VARS.
SCRUB = [
    "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE",
    "PYTHONWARNINGS", "CONDA_PREFIX", "CONDA_DEFAULT_ENV", "CONDA_SHLVL",
    "CONDA_PROMPT_MODIFIER", "CONDA_PYTHON_EXE", "CONDA_EXE",
    "_CE_CONDA", "_CE_M", "PERL5LIB", "PERL_MM_OPT", "PERL_MB_OPT",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
    "PIP_USER", "PIP_TARGET", "PIP_PREFIX", "PIP_REQUIRE_VIRTUALENV",
]

#: Stands in for installer/lib/common.sh. The installer's own logging and
#: prompting are not what is under test; the generated file is.
HARNESS = """#!/usr/bin/env bash
set -Eeuo pipefail
export HOME="{home}"
VEDA_HOME="{home}/.veda-probe"
VEDA_APP_DIR="{app}"
VEDA_MAMBA_ROOT="$VEDA_HOME/mamba"
VEDA_SCRUB_VARS=({scrub})
stage_header() {{ :; }}
log_ok()   {{ :; }}
log_info() {{ :; }}
log_warn() {{ :; }}
confirm()  {{ return 1; }}
have()     {{ command -v "$1" >/dev/null 2>&1; }}
atomic_write() {{ cat >"$1"; }}
. "{launcher}"
VEDA_CMD=veda-probe
veda::_launcher_script
"""


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    """The launcher the installer would write, produced by running the
    installer stage with the logging stubbed out."""
    if not shutil_which("bash"):
        pytest.skip("no bash")
    home = tmp_path_factory.mktemp("launcher-home")
    driver = home / "drive.sh"
    driver.write_text(HARNESS.format(
        home=home, app=ROOT, scrub=" ".join(SCRUB), launcher=LAUNCHER))
    subprocess.run(["bash", str(driver)], check=True, capture_output=True)
    return (home / ".veda-probe" / "bin" / "veda-probe").read_text()


def shutil_which(name):
    from shutil import which
    return which(name)


def test_the_generated_launcher_is_valid_shell(generated, tmp_path):
    script = tmp_path / "veda"
    script.write_text(generated)
    done = subprocess.run(["bash", "-n", str(script)], capture_output=True,
                          text=True)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("name", SCRUB)
def test_the_generated_launcher_unsets_every_hostile_variable(generated, name):
    unset = next((line for line in generated.splitlines()
                  if line.startswith("unset ")), "")
    assert name in unset.split()


@pytest.mark.parametrize("fragment", [
    "export PYTHONNOUSERSITE=1",          # the import isolation
    "_veda_filter_path path \"$PATH\"",   # PATH filtered, veda-ui first
    "_veda_filter_path ld \"$LD_LIBRARY_PATH\"",
    "export LC_ALL=C.UTF-8 LANG=C.UTF-8",  # the tcsh/Perl locale fix
    'export TMPDIR="${TMPDIR:-$VEDA_HOME/tmp}"',
    'export TORCH_HOME="$VEDA_HOME/cache/torch"',
    'export HF_HOME="$VEDA_HOME/cache/huggingface"',
])
def test_the_scrubbing_survived_the_port(generated, fragment):
    """§27.2: "Preserve all of the launcher's environment scrubbing ... and
    change only the run command.\""""
    assert fragment in generated


def test_the_default_bind_is_loopback(generated):
    assert 'VEDA_BIND="${VEDA_BIND:-127.0.0.1}"' in generated


def test_a_wider_bind_still_warns_on_stderr(generated):
    """§27.2: "keep the stderr warning when --host 0.0.0.0 is used; that
    behaviour already exists and is relied on.\""""
    warning = next((line for line in generated.splitlines()
                    if "reachable from the network" in line), "")
    assert warning, "no warning for a non-loopback bind"
    # On stderr, which is the point: a warning on stdout is a warning the
    # terminal mixes into the server's own log and nobody reads.
    lines = generated.splitlines()
    where = lines.index(warning)
    # The printf is wrapped over two lines; the redirection is on the second.
    assert ">&2" in "".join(lines[where:where + 2])


def test_the_run_command_is_the_only_thing_that_changed(generated):
    """Comments still name Streamlit -- they say what was replaced -- so
    this reads the code, not the file."""
    code = "\n".join(line for line in generated.splitlines()
                      if not line.lstrip().startswith("#"))
    assert "streamlit" not in code.lower()
    assert "uvicorn --factory veda.api.app:create_app" in code


def test_the_launcher_tells_the_server_where_the_bundle_is(generated):
    """veda/config.py guesses <package>/../web/dist, which is right for a
    checkout. The launcher knows, so it says -- and says so only when the
    bundle is actually there."""
    assert 'export VEDA_WEB_DIST="$VEDA_APP_DIR/web/dist"' in generated


# --- the paths file ---------------------------------------------------------

def test_a_side_by_side_install_reads_its_own_paths_file(tmp_path):
    """VEDA_HOME is how the installer supports a trial install. In a
    subprocess, because the candidate list is built at import time and this
    is a question about what happens on a fresh interpreter -- which is the
    only kind the launcher ever starts.
    """
    home = tmp_path / ".veda-test"
    home.mkdir()
    (home / "veda_paths.json").write_text(json.dumps({
        "schema": 1, "veda_home": str(home),
        "python": {"ui": sys.executable}, "bin": {}}))
    env = dict(os.environ, VEDA_HOME=str(home))
    env.pop("VEDA_PATHS", None)
    done = subprocess.run(
        [sys.executable, "-c",
         "from veda import config; print(config.VEDA_PATHS_SOURCE)"],
        cwd=ROOT, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == str(home / "veda_paths.json")


# --- the built client -------------------------------------------------------

@pytest.mark.skipif(not (DIST / "index.html").is_file(),
                    reason="no built client; run npm run build in web/")
def test_the_bundle_is_complete():
    """Every file index.html names is on disk. This is the one failure that
    tracking a build product adds, and it is invisible from a terminal."""
    index = (DIST / "index.html").read_text()
    missing = []
    for ref in re.findall(r'(?:src|href)="([^"]+)"', index):
        if ref.startswith(("http", "//", "data:")):
            continue
        if not (DIST / ref.lstrip("/")).is_file():
            missing.append(ref)
    assert missing == []


@pytest.mark.skipif(not (DIST / "index.html").is_file(),
                    reason="no built client; run npm run build in web/")
def test_the_bundle_carries_its_own_plotly():
    """Two copies on purpose: one the app imports to draw, one inlined as
    text so an exported HTML figure opens with no network. Phase 4 checked
    the second by loading an export with the network switched off."""
    scripts = sorted(p.name for p in (DIST / "assets").glob("*.js"))
    assert sum("plotly" in name for name in scripts) >= 2, scripts
