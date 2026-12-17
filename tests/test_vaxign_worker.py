"""What the Vaxign-ML worker actually asks Docker to do.

The command this worker builds is the whole of its behaviour, and none of
it was covered: the virus branch invoked a `virus_predict.py` that is not
in the image and is not in the upstream repository's history either, and
nothing noticed, because nothing here ever looked at the command.

So these tests run the worker with `subprocess.Popen` replaced by a stub
that records the argument list and plays back a canned stream. No Docker,
no container, no model -- just the question of whether the right thing
would have been asked for.

The fixtures build a fake install directory rather than pointing at the
real one, so a machine with no Vaxign-ML installed still runs these.
"""

import subprocess

import pytest

from veda import config
from veda.workers import vaxign_worker


FASTA = ">sp|P0DQD2|INLB_LISMN Internalin B\nMKKQAAAWLLASGVLLSGCNSQ\n"


class _FakeProcess:
    """Enough of Popen for the worker's read-the-stream-then-wait loop."""

    def __init__(self, lines=(), returncode=0):
        self.stdout = iter(lines)
        self.returncode = returncode
        self.stdin = None
        self.pid = 4242

    def wait(self, timeout=None):
        return self.returncode

    def poll(self):
        return self.returncode


@pytest.fixture
def install(tmp_path, monkeypatch):
    """A Vaxign-ML install directory with both local models present."""
    root = tmp_path / "Vaxign-ML-docker"
    (root / "model" / "parasite").mkdir(parents=True)
    (root / "model" / "fungus").mkdir(parents=True)
    for kind in ("parasite", "fungus"):
        for name in ("Scaler.sav", "VaxignML.sav", "VaxignML.scores"):
            (root / "model" / kind / name).write_bytes(b"not really a model")
    (root / "VaxignML.sh").write_text("#!/bin/bash\n")
    monkeypatch.setattr(config, "VAXIGN_DIR", root)
    monkeypatch.setattr(config, "VAXIGN_MODEL_DIR", root / "model")
    monkeypatch.setattr(config, "VAXIGN_SCRIPT", root / "VaxignML.sh")
    return root


@pytest.fixture
def run(tmp_path, install, monkeypatch):
    """Run the worker against a recorded Popen; hand back (ok, argv)."""
    seen = {}

    def go(organism_type="g+", lines=(), returncode=0, write_result=True,
           **kw):
        fasta = tmp_path / "proteins.fasta"
        fasta.write_text(FASTA)
        out = tmp_path / "out"
        out.mkdir(exist_ok=True)

        def fake_popen(cmd, **kwargs):
            seen["cmd"] = list(cmd)
            if write_result and returncode == 0:
                # The real tool names its output after its input, and the
                # worker sanitises the FASTA into the output directory
                # first, so the stem is the one it ends up reading.
                (out / "proteins.result.tsv").write_text(
                    "sample\tprediction\tprotegenicity\nP0DQD2\t1.0\t91.0\n")
            return _FakeProcess(lines, returncode)

        monkeypatch.setattr(subprocess, "Popen", fake_popen)
        ok = vaxign_worker.run(fasta, out, organism_type=organism_type, **kw)
        return ok, seen.get("cmd")

    return go


# --- the two models trained here ---------------------------------------------

@pytest.mark.parametrize("kind", ["parasite", "fungus"])
def test_a_local_model_is_selected_by_path(run, install, kind):
    ok, cmd = run(kind)
    assert ok, "a run with the model present should succeed"
    joined = " ".join(cmd)
    # -t virus, because that is the name of the feature set these were
    # trained on; the tool has no -t parasite and rejects one.
    assert "-t" in cmd and cmd[cmd.index("-t") + 1] == "virus", joined
    assert cmd[cmd.index("-s") + 1] == str(install / "model" / kind), joined


@pytest.mark.parametrize("kind", ["parasite", "fungus"])
def test_the_model_directory_is_reachable_from_inside_the_container(run, install, kind):
    """-s names a host path, so it has to be mounted to mean anything.

    The install directory's own wrapper script takes a fourth argument and
    passes it to -s while mounting only the first two, so -s there names a
    path that does not exist inside the container. This path mounts it.
    """
    _, cmd = run(kind)
    model = str(install / "model" / kind)
    mounts = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-v"]
    assert any(model.startswith(m.split(":")[0]) for m in mounts), \
        f"{model} is not under any of {mounts}"


def test_a_missing_model_is_reported_before_docker_is_started(run, install):
    import shutil
    shutil.rmtree(install / "model" / "parasite")
    ok, cmd = run("parasite")
    assert ok is False
    assert cmd is None, "nothing should have been run"


def test_a_model_directory_without_a_model_in_it_is_not_good_enough(run, install):
    (install / "model" / "fungus" / "VaxignML.sav").unlink()
    ok, cmd = run("fungus")
    assert ok is False
    assert cmd is None


# --- the virus branch, which never worked ------------------------------------

def test_no_run_reaches_for_a_file_that_does_not_exist(run):
    """`virus_predict.py` is in neither the image nor upstream's history.

    It is what this branch used to invoke, so a run that mentions it again
    is a regression to a step that could never have worked.
    """
    for kind in vaxign_worker.NON_BACTERIAL:
        ok, cmd = run(kind)
        assert ok
        assert "virus_predict.py" not in " ".join(cmd), kind


def test_the_stock_virus_model_is_not_reachable(run):
    """Virus was withdrawn: unvalidated here, and it missed HBsAg.

    Withdrawing it means two things, and a test that only checked the
    first would pass while the second rotted. It must not be offered --
    and it must not quietly become a bacterial run either, which is what
    an unknown organism did before the guard went in, because the wrapper
    script takes the organism as a string and asks no questions.
    """
    assert "virus" not in vaxign_worker.NON_BACTERIAL
    ok, cmd = run("virus")
    assert not ok, cmd
    assert cmd is None or "VaxignML.sh" not in " ".join(cmd)


def test_the_eukaryote_path_is_still_entered_by_the_name_the_tool_uses(run):
    """-t virus names Vaxign-ML's feature set, not the organism.

    This is the one place the word survives, and it has to: it is how the
    tool spells "no Gram column, no PSORTb, no SignalP". The model comes
    from -s. Changing this to the organism's own name is the obvious
    tidy-up and it would route every eukaryote run into a model that does
    not exist.
    """
    for kind in vaxign_worker.NON_BACTERIAL:
        _, cmd = run(kind)
        assert cmd[cmd.index("-t") + 1] == "virus", kind


# --- the bacterial path is left alone ----------------------------------------

@pytest.mark.parametrize("kind", ["g+", "g-"])
def test_a_bacterium_still_goes_through_the_wrapper_script(run, install, kind):
    ok, cmd = run(kind)
    assert ok
    assert cmd[0] == "bash"
    assert cmd[1] == str(install / "VaxignML.sh")
    assert cmd[-1] == kind


def test_a_bacterium_does_not_pick_up_a_eukaryote_model(run, kind="g+"):
    _, cmd = run(kind)
    assert "-s" not in cmd


# --- the threads slider ------------------------------------------------------

def test_the_thread_count_reaches_the_container(run):
    """It was read into a log line and otherwise dropped.

    Docker does not pass the host environment through, so a thread count
    that is not given to `docker run` has no effect on anything.
    """
    _, cmd = run("parasite", threads=7)
    env = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-e"]
    assert "OMP_NUM_THREADS=7" in env, env


# --- exit 0 is not the same as a result --------------------------------------

def test_a_zero_exit_with_no_output_is_a_failure(run):
    """VaxignML.py catches everything and returns normally.

    A bad argument, a missing model or a crash all come back as exit 0
    with nothing written. Reported as success, the run went green here and
    failed several steps later with nothing to say about why.
    """
    ok, cmd = run("parasite", write_result=False)
    assert cmd is not None, "docker should have been started"
    assert ok is False


def test_a_real_result_is_still_a_success(run):
    ok, _ = run("parasite", write_result=True)
    assert ok is True


def test_a_nonzero_exit_is_still_a_failure(run):
    ok, _ = run("parasite", returncode=1, write_result=False)
    assert ok is False


# --- the image name ----------------------------------------------------------

def test_the_image_is_the_one_config_records(run, monkeypatch):
    """The worker used to carry its own copy of the tag.

    Changing the image in config moved the bacterial path, which reads it
    through the wrapper script, and left this one behind on the old tag.
    """
    monkeypatch.setattr(config, "VAXIGN_IMAGE", "example/vaxign:testing")
    _, cmd = run("parasite")
    assert "example/vaxign:testing" in cmd


def test_a_path_is_not_mounted_twice(run, tmp_path):
    """The input is sanitised into the output directory before the run.

    So `fasta_path.parent` and `output_dir` are the same folder by the time
    the command is built, and listing both produced a `docker run` with the
    same -v twice. Docker accepts it; a person reading the log to work out
    why a mount is missing does not need the distraction.
    """
    _, cmd = run("parasite")
    mounts = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-v"]
    assert len(mounts) == len(set(mounts)), mounts


def test_every_path_the_run_needs_is_still_mounted(run, install, tmp_path):
    """Deduplicating must not drop one of the three.

    The FASTA that gets mounted is the sanitised copy in the output
    directory, not the file the step was pointed at: the worker rewrites
    non-standard residues before handing anything to the tool, and it is
    the rewritten copy the container reads.
    """
    _, cmd = run("parasite")
    mounted = {cmd[i + 1].split(":")[0] for i, a in enumerate(cmd) if a == "-v"}
    out = tmp_path / "out"
    for needed in (str(install), str(out), str(out / "proteins.fasta")):
        assert any(needed == m or needed.startswith(m + "/") for m in mounted), \
            f"{needed} not covered by {mounted}"
