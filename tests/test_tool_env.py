"""The environment a tool subprocess is started with.

This file exists because of a wrong diagnosis. Step 12 was reported as
"IFNEpitope's model will not load on this machine" after a real run failed
with

    ValueError: node array from the pickle has an incompatible dtype

and the obvious reading -- the bundled forests predate scikit-learn 1.3 and
need regenerating -- was wrong. The environment that runs IFNEpitope is
pinned to scikit-learn 1.2.* precisely so those forests load, and it has
1.2.2 installed. What the run actually did was import 1.7.2 out of
``~/.local/lib/python3.10/site-packages``, which comes before an
environment's own site-packages on sys.path and holds 659 packages on this
machine.

The launcher sets PYTHONNOUSERSITE=1 for the whole process tree, so an
installed VEDA never had the fault. A development server started by hand
did, and that is where the run was made.

The lesson generalises past one variable: a tool subprocess must be given a
built environment, not an inherited one, and "did we remember" is exactly
the kind of thing that rots. Hence a test per spawn site.
"""

import ast
import os
from pathlib import Path

import pytest

from veda import config

PACKAGE = Path(config.__file__).resolve().parent


def test_the_guard_is_set():
    assert config.tool_env()["PYTHONNOUSERSITE"] == "1"


def test_every_scrubbed_variable_is_removed(monkeypatch):
    for name in config.SCRUB_VARS:
        monkeypatch.setenv(name, "/somewhere/hostile")
    env = config.tool_env()
    assert [n for n in config.SCRUB_VARS if n in env] == []


def test_the_scrub_list_covers_what_the_launcher_unsets():
    """The launcher's VEDA_SCRUB_VARS, named here so a divergence is a
    failing test rather than a quiet difference between the two.

    The installer is a separate deliverable and this package may not reach
    into it, so the list is duplicated on purpose. This test is the seam.
    """
    assert set(config.SCRUB_VARS) >= {
        "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE",
        "PYTHONWARNINGS",
        "CONDA_PREFIX", "CONDA_DEFAULT_ENV", "CONDA_SHLVL",
        "CONDA_PROMPT_MODIFIER", "CONDA_PYTHON_EXE", "CONDA_EXE",
        "_CE_CONDA", "_CE_M",
        "PERL5LIB", "PERL_MM_OPT", "PERL_MB_OPT",
        "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        "PIP_USER", "PIP_TARGET", "PIP_PREFIX", "PIP_REQUIRE_VIRTUALENV",
    }


def test_ld_library_path_is_left_alone(monkeypatch):
    """Filtered by the launcher, which knows the install's prefixes; not
    unset, because a user may legitimately need entries in it. A server
    that dropped it here would break a tool the launcher had just fixed."""
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/cuda/lib64")
    assert config.tool_env()["LD_LIBRARY_PATH"] == "/opt/cuda/lib64"


def test_the_interpreter_leads_the_path(monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    env = config.tool_env("/envs/veda-ifn/bin/python")
    assert env["PATH"] == f"/envs/veda-ifn/bin{os.pathsep}/usr/bin:/bin"


def test_without_an_interpreter_the_path_is_untouched(monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert config.tool_env()["PATH"] == "/usr/bin:/bin"


def test_extras_are_applied_last(monkeypatch):
    """A caller has to be able to put something back: netmhc_worker forces
    TMPDIR, gibbscluster_worker sets GIBBS, and a future caller may need to
    keep a variable this function removes."""
    monkeypatch.setenv("PERL5LIB", "/anaconda3/lib/perl5")
    env = config.tool_env(GIBBS="/tools/gibbscluster-2.0",
                          PERL5LIB="/tools/gibbscluster-2.0/lib")
    assert env["GIBBS"] == "/tools/gibbscluster-2.0"
    assert env["PERL5LIB"] == "/tools/gibbscluster-2.0/lib"


#: Every module that starts a tool, and the call it starts it with. A spawn
#: that reaches a third-party tool must pass `env=`; `os.environ.copy()` in
#: one of these files is the regression this list is here to catch.
SPAWNING = [
    "workers/algpred_worker.py",
    "workers/toxinpred_worker.py",
    "workers/il2pred_worker.py",
    "workers/il4pred_worker.py",
    "workers/ifnepitope_worker.py",
    "workers/deeploc_worker.py",
    "workers/netmhc_worker.py",
    "workers/gibbscluster_worker.py",
    "pipeline.py",
    "seq2logo_runner.py",
]


@pytest.mark.parametrize("relative", SPAWNING, ids=lambda s: Path(s).stem)
def test_the_spawn_builds_its_environment(relative):
    text = (PACKAGE / relative).read_text()
    assert "os.environ.copy()" not in text, (
        f"{relative} copies the inherited environment; use config.tool_env()")
    assert "config.tool_env(" in text


@pytest.mark.parametrize("relative", SPAWNING, ids=lambda s: Path(s).stem)
def test_the_module_can_actually_see_config(relative):
    """`config.tool_env()` in a module that does not import config is a
    NameError at run time and nothing at all at import time -- the module
    compiles, the tests that read its text pass, and the first real run of
    that tool dies. netmhc_worker.py was exactly this for one commit."""
    module = __import__(
        "veda." + relative[:-3].replace("/", "."), fromlist=["x"])
    assert getattr(module, "config", None) is not None, (
        f"{relative} calls config.tool_env() without importing config")


@pytest.mark.parametrize("relative", SPAWNING, ids=lambda s: Path(s).stem)
def test_the_spawn_passes_the_environment_it_built(relative):
    """Building it and forgetting to pass it is the easy mistake, and it
    looks right in a diff. Checked on the syntax tree: every call that can
    start a process in these modules names `env`."""
    tree = ast.parse((PACKAGE / relative).read_text())
    #: Only the two modules that start a process. `worker.run(...)` inside
    #: pipeline.py is a function call, not a spawn, and matching on the
    #: method name alone swept all eight of them up.
    starters = {("subprocess", "run"), ("subprocess", "Popen"),
                ("cancel", "run"), ("cancel", "stream")}
    missing = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue
        if not isinstance(func.value, ast.Name):
            continue
        if (func.value.id, func.attr) not in starters:
            continue
        # subprocess.run("docker", ...) is the host's docker client, not a
        # tool interpreter: the container's environment is its own.
        flat = ast.dump(node)
        if '"docker"' in flat or "'docker'" in flat:
            continue
        if not any(kw.arg == "env" for kw in node.keywords):
            missing.append(f"line {node.lineno}: {func.attr}()")
    assert missing == [], f"{relative}: {missing}"


# --- what the diagnostic reports ---------------------------------------------

def test_the_diagnostic_does_not_warn_about_a_folder_nothing_uses(capsys):
    """`check_paths` warned about APP_DIR on every run, for ever.

    `BASE_DIR / "app"` was the Streamlit layout's package of pages. The
    React client builds to web/dist/, so the folder has never existed in
    this tree -- the line printed it and then warned it was missing, which
    teaches a reader to skip the warnings underneath it, and those ones
    are about tools that really are absent.
    """
    from veda import config

    assert not hasattr(config, "APP_DIR")
    config.check_paths()
    printed = capsys.readouterr().out
    assert "APP_DIR" not in printed
    # The app root it does name is the checkout, which is where the
    # launcher, veda-doctor and veda_paths.json all mean by "app dir".
    assert str(config.PROJECT_ROOT) in printed


def test_the_diagnostic_checks_the_thing_that_is_actually_served(capsys):
    """WEB_DIST is read at run time to serve the client, and an unbuilt
    bundle is a real fault with a one-line fix. That is worth a warning;
    a folder from a layout three rewrites ago is not."""
    from veda import config

    source = (Path(config.__file__)).read_text()
    assert "the built client is not at" in source
    assert "npm run build" in source
