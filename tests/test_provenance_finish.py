"""The second half of the provenance record: what the run left behind.

`record_run_start` has always been called at launch. `record_run_finish` was
written, documented and tested by nobody -- it had no call site at all, so
every entry in project_data.json said `state: "running"` for ever, with an
empty `outputs`, however long ago the run had finished. A record that cannot
say a run ended is worse than no record: it does not merely omit the
outcome, it asserts the wrong one.

These pin the behaviour down at the one place that knows a run is over.
"""

import json
import threading
import time
from pathlib import Path

import pytest

from veda import config
from veda.services import runstatus
from veda.services.jobs import JobManager


def wait_until(predicate, timeout=5.0, poll=0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(poll)
    return False


def job_finished(handle, timeout=5.0):
    """Wait for the worker thread itself, not just for `handle.status`.

    The handle flips in the middle of `_run`'s `finally` block, on purpose:
    the status file is settled first so no client can read a finished job
    that still claims to be running. Everything else the block does -- the
    end log line, the provenance record, the cache invalidation -- happens
    after that flip. A test that waits on the handle and then asserts on one
    of those is racing a few lines of I/O, and will pass or fail with the
    machine's mood. The thread dying is the only point after which nothing
    more will be written.
    """
    return wait_until(
        lambda: not any(t.name.endswith(handle.job_id)
                        for t in threading.enumerate()),
        timeout=timeout)


@pytest.fixture
def project(tmp_path):
    d = tmp_path / "project"
    d.mkdir()
    return d


@pytest.fixture
def paths(tmp_path):
    d = tmp_path / "step"
    d.mkdir()
    return {"log_path": d / "step.log",
            "status_path": d / "status.txt",
            "stop_file": d / "STOP"}


def record(project_dir):
    path = Path(project_dir) / config.PROJECT_METADATA_FILENAME
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def run_to_completion(mgr, project, paths, outcome=None, result=True,
                      step="algpred"):
    def work(progress_callback, stop_file):
        return result

    handle = mgr.start("p1", step, work, project_dir=project,
                       record_as=step, record_inputs={"input_file": "in.fasta"},
                       record_outcome=outcome, **paths)
    assert job_finished(handle)
    assert handle.status in ("completed", "failed")
    return handle


def test_a_finished_run_is_recorded_as_finished(project, paths):
    mgr = JobManager()
    run_to_completion(mgr, project, paths)

    entry = record(project)["algpred"]
    assert entry["state"] == "completed"
    assert entry["finished"]
    # The launch half survives: this is the whole reason record_run_finish
    # refuses to touch `inputs`.
    assert entry["inputs"] == {"input_file": "in.fasta"}


def test_the_elapsed_time_is_recorded(project, paths):
    mgr = JobManager()
    run_to_completion(mgr, project, paths)

    entry = record(project)["algpred"]
    assert "elapsed_seconds" in entry["parameters"]
    assert entry["parameters"]["elapsed_seconds"] >= 0


def test_the_outcome_thunk_supplies_outputs_and_extras(project, paths):
    mgr = JobManager()
    run_to_completion(
        mgr, project, paths,
        outcome=lambda: ({"result_file": "/tmp/out.csv"}, {"safe_count": 7}))

    entry = record(project)["algpred"]
    assert entry["outputs"] == {"result_file": "/tmp/out.csv"}
    assert entry["parameters"]["safe_count"] == 7


def test_a_failed_run_does_not_overwrite_the_launch_record(project, paths):
    """A failure has no outputs to name, and the inputs must survive it."""
    mgr = JobManager()
    run_to_completion(mgr, project, paths, result=False)

    entry = record(project)["algpred"]
    assert entry["state"] == "running"       # never marked completed
    assert "finished" not in entry
    assert entry["inputs"] == {"input_file": "in.fasta"}


def test_a_thunk_that_raises_does_not_fail_the_run(project, paths):
    """Provenance is a record of the run, not a part of it."""
    def explode():
        raise RuntimeError("the result file is gibberish")

    mgr = JobManager()
    handle = run_to_completion(mgr, project, paths, outcome=explode)

    assert handle.status == "completed"
    assert runstatus.read(paths["status_path"])["phase"] == "completed"
    # Still recorded, minus the part that could not be computed.
    entry = record(project)["algpred"]
    assert entry["state"] == "completed"
    assert entry["outputs"] == {}
    assert "elapsed_seconds" in entry["parameters"]


def test_nothing_is_recorded_when_the_caller_asks_for_nothing(project, paths):
    """`record_as=None` is a real case: a dry run, or a retry of a merge."""
    mgr = JobManager()

    def work(progress_callback, stop_file):
        return True

    handle = mgr.start("p1", "algpred", work, project_dir=project,
                       record_as=None, **paths)
    assert job_finished(handle)
    assert handle.status == "completed"
    assert record(project) == {}


def test_a_redraw_cannot_move_a_finished_record(project, paths):
    """The guard inside record_run_finish, exercised through a real run.

    Two runs of the same step must move it; anything else must not. This is
    what made the Streamlit version safe to call from render code, and it
    has to keep holding now that the caller has changed.
    """
    mgr = JobManager()
    run_to_completion(mgr, project, paths,
                      outcome=lambda: ({"result_file": "first.csv"}, {}))
    first = record(project)["algpred"]["finished"]

    config.record_run_finish(project, "algpred",
                             outputs={"result_file": "second.csv"})

    entry = record(project)["algpred"]
    assert entry["finished"] == first
    assert entry["outputs"] == {"result_file": "first.csv"}


def test_every_concurrent_step_records_its_own_finish(project, tmp_path):
    """The real trigger, end to end, through JobManager rather than through
    config directly.

    One project, twelve steps started together and finishing together, each
    writing the same project_data.json from its own thread. This is the shape
    that found the lost update: before the writers were serialised, entries
    here went missing in roughly a third of runs.
    """
    mgr = JobManager()
    steps = [f"step{i:02d}" for i in range(12)]
    handles = []
    for s in steps:
        d = tmp_path / s
        d.mkdir()
        handles.append(mgr.start(
            "p1", s, lambda progress_callback, stop_file: True,
            project_dir=project, record_as=s,
            record_inputs={"input_file": f"{s}.fasta"},
            record_outcome=lambda s=s: ({"result_file": f"{s}.csv"},
                                        {"hits": 3}),
            log_path=d / "step.log", status_path=d / "status.txt",
            stop_file=d / "STOP"))

    for h in handles:
        assert job_finished(h, timeout=30), f"{h.step_key} never finished"

    data = record(project)
    assert sorted(data) == sorted(steps), (
        f"missing: {sorted(set(steps) - set(data))}")
    for s in steps:
        assert data[s]["state"] == "completed"
        assert data[s]["outputs"] == {"result_file": f"{s}.csv"}
        assert data[s]["inputs"] == {"input_file": f"{s}.fasta"}
        assert data[s]["parameters"]["hits"] == 3
