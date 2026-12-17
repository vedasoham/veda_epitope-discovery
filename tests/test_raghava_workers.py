"""The five Raghava tools: what counts as a finished run.

All five are the same shape -- hand a FASTA to somebody else's script, read
a CSV back -- and all five decided success by asking whether the CSV was
there. That is the wrong question when the folder already holds one. The
step folder is cleared only when a run asks to Start Fresh, and the panel
never asks (StepRunner.tsx sends `params` and `input`, nothing else), so
the CSV from Tuesday outlives Wednesday's crash. Four of the five then
reported Wednesday as complete and the page showed Tuesday's numbers.

The fix is in two halves and both are load-bearing. Deleting the CSV before
the run makes its presence afterwards mean "this run wrote it". Checking
the return code catches the crash directly and puts the exit status in the
log. Either alone leaves a hole: without the delete, a tool that fails and
exits 0 still passes; without the code, a tool that writes a partial file
before dying still passes.

IL4Pred already checked its return code -- these tests cover it too, so the
one that was right does not quietly regress to match the others.
"""

import subprocess
from pathlib import Path

import pytest

from veda.services import cancel
from veda.workers import (algpred_worker, ifnepitope_worker, il2pred_worker,
                          il4pred_worker, toxinpred_worker)

#: module, the name it writes, and the config attributes that point into
#: the tool's own install directory -- redirected so a test never writes an
#: envfile or a patch script into the real one.
TOOLS = [
    pytest.param(algpred_worker, "algpred_results.csv",
                 ("ALGPRED_DIR", "ALGPRED_SCRIPT"), id="algpred"),
    pytest.param(toxinpred_worker, "toxinpred_results.csv",
                 ("TOXINPRED_DIR",), id="toxinpred"),
    pytest.param(il2pred_worker, "il2pred_results.csv",
                 ("IL2PRED_DIR", "IL2PRED_SCRIPT"), id="il2pred"),
    pytest.param(il4pred_worker, "il4pred_results.csv",
                 ("IL4PRED_DIR", "IL4PRED_SCRIPT"), id="il4pred"),
    pytest.param(ifnepitope_worker, "ifnepitope_results.csv",
                 ("IFNEPITOPE_DIR", "IFNEPITOPE_SCRIPT"), id="ifnepitope"),
]

STALE = "ID,Prediction\np1,Non-Allergen\n"


@pytest.fixture
def harness(tmp_path, monkeypatch):
    """Runs a worker against a fake tool, and says what the tool saw."""
    def build(module, csv_name, config_attrs):
        sandbox = tmp_path / "install"
        sandbox.mkdir(exist_ok=True)
        for attr in config_attrs:
            if not hasattr(module.config, attr):
                continue
            target = sandbox / attr.lower()
            # IL4Pred refuses to start when its script is missing, which the
            # other four do not check for at all. The sandbox has to look
            # like a real install or that check fires instead of the one
            # under test.
            if attr.endswith("_SCRIPT"):
                target.write_text("# stand-in for the real tool\n")
            else:
                target.mkdir(exist_ok=True)
            monkeypatch.setattr(module.config, attr, target, raising=False)

        fasta = tmp_path / "in.fasta"
        fasta.write_text(">p1\nAAAAAAAAA\n")
        out = tmp_path / "out"
        out.mkdir(exist_ok=True)
        csv = out / csv_name
        seen = {}

        def go(*, returncode=0, writes=None, cancelled=False, stale=False):
            if stale:
                csv.write_text(STALE)

            def fake(cmd, **kw):
                # What the tool would find in the folder when it starts.
                seen["csv_present_at_start"] = csv.exists()
                if writes is not None:
                    csv.write_text(writes)
                result = subprocess.CompletedProcess(cmd, returncode, "out", "err")
                result.cancelled = cancelled
                return result

            monkeypatch.setattr(cancel, "run", fake)
            ok = module.run(fasta_path=fasta, output_dir=out,
                            log_file=tmp_path / "log.txt")
            return ok, csv, seen
        return go
    return build


#: Each tool's interpreter. Four of the five never checked it was there.
INTERPRETERS = [
    pytest.param(algpred_worker, "TOOL_PYTHON", id="algpred"),
    pytest.param(toxinpred_worker, "TOOL_PYTHON", id="toxinpred"),
    pytest.param(il2pred_worker, "IL2PRED_PYTHON", id="il2pred"),
    pytest.param(il4pred_worker, "IL4PRED_PYTHON", id="il4pred"),
    pytest.param(ifnepitope_worker, "IFNEPITOPE_PYTHON", id="ifnepitope"),
]


@pytest.mark.parametrize("module,attr", INTERPRETERS)
def test_a_missing_install_is_named_before_anything_is_started(
        tmp_path, monkeypatch, module, attr):
    """Say which part of the install is absent, rather than running anyway.

    Without this the run reached the interpreter, which said something
    about a path it could not open -- or died before writing anything and
    said nothing at all. Either reads as a broken tool rather than a step
    of the install that did not happen.
    """
    monkeypatch.setattr(module.config, attr, tmp_path / "not-installed")
    fasta = tmp_path / "in.fasta"
    fasta.write_text(">p1\nAAAAAAAAA\n")
    out = tmp_path / "out"
    log = tmp_path / "log.txt"

    started = []
    monkeypatch.setattr(cancel, "run",
                        lambda cmd, **kw: started.append(cmd))

    ok = module.run(fasta_path=fasta, output_dir=out, log_file=log)
    assert ok is False
    assert not started, "the tool was started with a missing install"
    assert "not-installed" in log.read_text()


@pytest.mark.parametrize("module,csv_name,attrs", TOOLS)
def test_a_crash_is_not_rescued_by_the_previous_run(harness, module, csv_name, attrs):
    """The bug: last run's CSV made this run look complete.

    Four of the five returned True here, and the step page then showed the
    earlier numbers under the newer parameters -- the worst kind of wrong,
    because nothing on screen says anything is stale.
    """
    ok, csv, _ = harness(module, csv_name, attrs)(returncode=1, stale=True)
    assert ok is False
    assert not csv.exists(), "the old answer is still on disk"


@pytest.mark.parametrize("module,csv_name,attrs", TOOLS)
def test_the_old_answer_is_gone_before_the_tool_starts(harness, module, csv_name, attrs):
    """Deleted up front, not after the fact.

    This is what makes the CSV's presence afterwards mean anything, and it
    also keeps a tool that appends rather than truncates from growing the
    previous run's file.
    """
    _, _, seen = harness(module, csv_name, attrs)(
        returncode=0, writes="ID,Prediction\np1,x\n", stale=True)
    assert seen["csv_present_at_start"] is False


@pytest.mark.parametrize("module,csv_name,attrs", TOOLS)
def test_exiting_zero_without_writing_is_a_failure(harness, module, csv_name, attrs):
    """The half the return code does not cover."""
    ok, _, _ = harness(module, csv_name, attrs)(returncode=0, writes=None)
    assert ok is False


@pytest.mark.parametrize("module,csv_name,attrs", TOOLS)
def test_a_partial_file_from_a_crash_is_not_a_result(harness, module, csv_name, attrs):
    """The half the pre-run delete does not cover.

    A tool that writes its header, scores half the peptides and then dies
    leaves a CSV this run really did produce, so deleting beforehand says
    nothing about it. Only the exit status does. Without this case the
    return-code check is unreachable and could be deleted with every test
    still green -- which is exactly what happened when it was tried.
    """
    ok, _, _ = harness(module, csv_name, attrs)(
        returncode=1, writes="ID,Prediction\np1,Non-Allergen\n")
    assert ok is False


@pytest.mark.parametrize("module,csv_name,attrs", TOOLS)
def test_a_real_run_still_succeeds(harness, module, csv_name, attrs):
    ok, csv, _ = harness(module, csv_name, attrs)(
        returncode=0, writes="ID,Prediction\np1,Non-Allergen\n")
    assert ok is True
    assert csv.exists()


@pytest.mark.parametrize("module,csv_name,attrs", TOOLS)
def test_an_empty_result_is_still_a_result(harness, module, csv_name, attrs):
    """A header and no rows is a legitimate answer: nothing scored.

    Worth pinning separately, because the obvious way to tighten the check
    above -- insisting the file is non-trivial -- would turn this into a
    failure and send somebody hunting for a bug that is not there.
    """
    ok, _, _ = harness(module, csv_name, attrs)(
        returncode=0, writes="ID,Prediction\n")
    assert ok is True


@pytest.mark.parametrize("module,csv_name,attrs", TOOLS)
def test_a_stopped_run_is_not_a_success(harness, module, csv_name, attrs):
    """Stop is not failure, but it is certainly not completion.

    A killed tool leaves a signal return code and whatever it had written,
    so this has to be decided before either is looked at.
    """
    ok, _, _ = harness(module, csv_name, attrs)(
        returncode=-15, cancelled=True, writes="ID,Prediction\np1,x\n")
    assert ok is False


# --- IFNEpitope's working directory ------------------------------------------
# ifnepitope2.py resolves everything against its own cwd: 'envfile',
# 'model/human_et.pkl', './model.zip', the uuid-named query FASTA it writes
# -- and 'RES_1_6_6.out', the BLAST hit table, which is a FIXED name. The
# worker ran it with cwd set to the shared install directory, so two
# projects running step 12 at the same moment both wrote that one file:
#
#     A: blastp writes RES_1_6_6.out        (A's hits)
#     B: blastp writes RES_1_6_6.out        (B's hits, over A's)
#     A: reads it                           -> scores A's peptides on B's hits
#     A: os.remove('RES_1_6_6.out')
#     B: reads it                           -> gone
#
# So one run is silently scored against another project's BLAST hits and
# the other crashes. The job manager cannot prevent it: its lock is keyed
# on (project_id, step_key), so the same step in a *different* project is
# allowed to start. The only fix is to stop sharing the directory.

def _ifn_cwd(tmp_path, monkeypatch, install, out):
    """Run the worker against a fake tool and report what the tool saw.

    Everything is recorded from inside the fake, because the working
    directory is torn down when the run ends -- which is itself one of
    the things asserted.
    """
    seen = {}

    def fake(cmd, **kw):
        cwd = Path(kw.get("cwd"))
        seen["cwd"] = cwd
        seen["entries"] = sorted(p.name for p in cwd.iterdir())
        seen["model"] = (cwd / "model" / "human_et.pkl").exists()
        seen["database"] = (cwd / "Database").is_dir()
        seen["script"] = (cwd / "ifnepitope2.py").exists()
        envfile = cwd / "envfile"
        seen["envfile"] = envfile.read_text() if envfile.exists() else None
        (out / "ifnepitope_results.csv").write_text("Seq_ID,Prediction\np1,x\n")
        result = subprocess.CompletedProcess(cmd, 0, "out", "")
        result.cancelled = False
        return result

    monkeypatch.setattr(cancel, "run", fake)
    monkeypatch.setattr(ifnepitope_worker.config, "IFNEPITOPE_DIR", install)
    monkeypatch.setattr(ifnepitope_worker.config, "IFNEPITOPE_PYTHON",
                        str(install / "python"))
    fasta = tmp_path / "in.fasta"
    fasta.write_text(">p1\nAAAAAAAAA\n")
    ok = ifnepitope_worker.run(fasta_path=fasta, output_dir=out,
                               log_file=tmp_path / "log.txt")
    return ok, seen


@pytest.fixture
def ifn_install(tmp_path):
    """A stand-in install, shaped like the real one."""
    install = tmp_path / "ifnepitope2-main"
    (install / "model").mkdir(parents=True)
    (install / "Database").mkdir()
    (install / "model" / "human_et.pkl").write_text("pickle")
    (install / "ifnepitope2.py").write_text("# the tool\n")
    (install / "python").write_text("# interpreter\n")
    return install


def test_the_tool_does_not_run_inside_its_own_install_directory(
        tmp_path, monkeypatch, ifn_install):
    """Because the files it writes there are named the same for everyone."""
    out = tmp_path / "out"
    out.mkdir()
    ok, seen = _ifn_cwd(tmp_path, monkeypatch, ifn_install, out)
    assert ok is True
    assert seen["cwd"].resolve() != ifn_install.resolve()


def test_two_runs_never_share_a_working_directory(
        tmp_path, monkeypatch, ifn_install):
    """The collision, stated as the invariant that prevents it."""
    cwds = []
    for n in (1, 2):
        out = tmp_path / f"out{n}"
        out.mkdir()
        _, seen = _ifn_cwd(tmp_path, monkeypatch, ifn_install, out)
        cwds.append(seen["cwd"].resolve())
    assert cwds[0] != cwds[1]


def test_the_working_directory_still_reaches_the_tool_s_own_files(
        tmp_path, monkeypatch, ifn_install):
    """A private cwd is no use if the model and the database are not in it.

    Everything ifnepitope2.py opens is a relative path, so each of these
    has to be reachable from wherever it is run: the script itself, the
    pickled models, and the BLAST database.
    """
    out = tmp_path / "out"
    out.mkdir()
    _, seen = _ifn_cwd(tmp_path, monkeypatch, ifn_install, out)
    assert seen["script"], "the tool's own script is not reachable"
    assert seen["model"], "the pickled models are not reachable"
    assert seen["database"], "the BLAST database is not reachable"


def test_the_envfile_is_written_where_the_tool_will_look(
        tmp_path, monkeypatch, ifn_install):
    """`os.path.exists('envfile')` is relative to cwd, and the tool exits
    if it is not there. It must not be written into the shared install:
    that is the directory two runs were fighting over."""
    out = tmp_path / "out"
    out.mkdir()
    _, seen = _ifn_cwd(tmp_path, monkeypatch, ifn_install, out)
    assert seen["envfile"] is not None
    lines = [ln for ln in seen["envfile"].splitlines()
             if ln.strip() and "#" not in ln]
    # The tool refuses to start unless there are exactly two.
    assert len(lines) == 2
    assert lines[1].split(":", 1)[1].endswith("/Database")
    assert not (ifn_install / "envfile").exists()


def test_nothing_is_left_behind_in_the_step_folder(
        tmp_path, monkeypatch, ifn_install):
    """The result and the log are the step's output. A tree of symlinks is
    scaffolding, and the step page lists what is on disk."""
    out = tmp_path / "out"
    out.mkdir()
    _, seen = _ifn_cwd(tmp_path, monkeypatch, ifn_install, out)
    left = sorted(p.name for p in out.iterdir())
    assert left == ["ifnepitope_results.csv"], left
    # And the working directory itself is gone once the run has ended.
    assert not seen["cwd"].exists()
