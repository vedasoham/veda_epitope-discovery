"""Starting, stopping and recovering a job.

The gate this has to pass is "a job started through jobs.py can be stopped
and the tool actually dies", so the stop tests drive a real subprocess. A
mock that records that terminate() was called proves nothing: the bug being
guarded against was that the signal reached the wrong process.
"""

import asyncio
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from veda.services import cancel, runstatus
from veda.services.jobs import JobConflict, JobManager


@pytest.fixture
def workdir(tmp_path):
    d = tmp_path / "step"
    d.mkdir()
    return d


@pytest.fixture
def paths(workdir):
    return {"log_path": workdir / "step.log",
            "status_path": workdir / "status.txt",
            "stop_file": workdir / "STOP"}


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


# --- the status protocol ----------------------------------------------------

def test_a_running_line_carries_the_pid():
    parsed = runstatus.parse(runstatus.running_line(4321))
    assert parsed["phase"] == "running"
    assert parsed["pid"] == 4321


def test_the_richer_mhc_line_round_trips():
    """running:<pid>:<done>:<total>:<parts> -- the two MHC steps' form."""
    line = runstatus.running_line(7, 3, 10, 2)
    assert line == "running:7:3:10:2"
    parsed = runstatus.parse(line)
    assert (parsed["done"], parsed["total"], parsed["parts"]) == (3, 10, 2)
    assert runstatus.percent(parsed) == 30.0


def test_completed_carries_the_elapsed_time():
    parsed = runstatus.parse(runstatus.completed_line(12.3456))
    assert parsed["phase"] == "completed"
    assert parsed["elapsed"] == 12.35


def test_an_unknown_line_is_reported_not_invented():
    parsed = runstatus.parse("something nobody wrote on purpose")
    assert parsed["phase"] == "something nobody wrote on purpose"
    assert parsed["pid"] is None


def test_a_missing_status_file_is_idle(tmp_path):
    assert runstatus.read(tmp_path / "nope.txt")["phase"] == "idle"


def test_percent_is_none_when_the_total_is_unknown():
    """None and 0 are different: indeterminate bar vs a bar at the left."""
    assert runstatus.percent(runstatus.parse("running:1")) is None
    assert runstatus.percent(runstatus.parse("running:1:0:10")) == 0.0


# --- healing an orphan -------------------------------------------------------

def test_a_dead_pid_is_foreign():
    assert runstatus.is_foreign(runstatus.parse("running:999999")) is True


def test_our_own_pid_is_not_foreign():
    assert runstatus.is_foreign(runstatus.parse(runstatus.running_line())) is False


def test_a_pre_pid_status_file_cannot_be_trusted():
    """A bare `running` cannot be attributed, so it cannot be believed."""
    assert runstatus.is_foreign(runstatus.parse("running")) is True


def test_a_finished_run_is_never_foreign():
    assert runstatus.is_foreign(runstatus.parse("completed:1.0")) is False


def test_healing_rewrites_an_orphan_to_stopped(tmp_path):
    """Otherwise the step renders in-progress forever with no Run button."""
    status = tmp_path / "status.txt"
    status.write_text("running:999999:2:10:1")
    assert runstatus.heal(status) is True
    assert status.read_text() == "stopped"


def test_healing_leaves_a_live_run_alone(tmp_path):
    status = tmp_path / "status.txt"
    line = runstatus.running_line()
    status.write_text(line)
    assert runstatus.heal(status) is False
    assert status.read_text() == line


# --- starting ----------------------------------------------------------------

def test_a_job_runs_and_reports_completed(paths):
    mgr = JobManager()
    seen = []

    def work(progress_callback, stop_file):
        progress_callback("running", 1, 2, 1)
        progress_callback("running", 2, 2, 1)
        return True

    handle = mgr.start("p1", "netmhcpan", work, **paths)
    assert wait_until(lambda: handle.status == "completed")
    assert runstatus.read(paths["status_path"])["phase"] == "completed"


def test_progress_reaches_both_halves(paths):
    """The file and the live bus. Neither replaces the other."""
    mgr = JobManager()
    gate = {"go": False}

    def work(progress_callback, stop_file):
        progress_callback("running", 3, 10, 2)
        while not gate["go"]:
            time.sleep(0.01)
        return True

    handle = mgr.start("p1", "netmhcpan", work, **paths)
    assert wait_until(
        lambda: runstatus.read(paths["status_path"])["done"] == 3)
    assert handle.progress["pct"] == 30.0
    gate["go"] = True
    assert wait_until(lambda: handle.status == "completed")


def test_a_second_launch_of_the_same_step_is_a_conflict(paths):
    """Two runs writing into one folder corrupt each other's batch files."""
    mgr = JobManager()
    gate = {"go": False}

    def work(progress_callback, stop_file):
        while not gate["go"]:
            time.sleep(0.01)
        return True

    mgr.start("p1", "netmhcpan", work, **paths)
    with pytest.raises(JobConflict):
        mgr.start("p1", "netmhcpan", work, **paths)
    gate["go"] = True


def test_a_different_step_in_the_same_project_runs_concurrently(
        paths, workdir):
    """Safe now that the os.environ race in the MHC runner is gone."""
    mgr = JobManager()
    gate = {"go": False}

    def work(progress_callback, stop_file):
        while not gate["go"]:
            time.sleep(0.01)
        return True

    mgr.start("p1", "netmhcpan", work, **paths)
    other = {"log_path": workdir / "b.log",
             "status_path": workdir / "b_status.txt",
             "stop_file": workdir / "B_STOP"}
    handle = mgr.start("p1", "netmhciipan", work, **other)
    assert handle is not None
    gate["go"] = True


def test_a_failing_job_reports_failed_not_completed(paths):
    mgr = JobManager()

    def work(progress_callback, stop_file):
        return False

    handle = mgr.start("p1", "step", work, **paths)
    assert wait_until(lambda: handle.status == "failed")
    assert runstatus.read(paths["status_path"])["phase"] == "failed"


def test_an_exception_lands_on_the_handle_not_in_the_void(paths):
    mgr = JobManager()

    def work(progress_callback, stop_file):
        raise ValueError("the tool was not where it said it would be")

    handle = mgr.start("p1", "step", work, **paths)
    assert wait_until(lambda: handle.status == "failed")
    assert "the tool was not where it said it would be" in handle.error


def test_the_status_file_is_settled_before_anything_is_logged(paths,
                                                              monkeypatch):
    """The file outlives the process and the handle does not, so the file
    is written first. This used to be the other way round: the handle went
    to `failed`, the log took a traceback and an end line, and only then
    did the file stop saying `running`. A client polling the file inside
    that window saw a finished job still claiming to run."""
    from veda.services import jobs as jobs_module

    seen = []
    real = jobs_module.veda_log.step_end

    def spy(*args, **kwargs):
        # What the file says at the moment the first log line is emitted,
        # tagged with the job that emitted it. The tag is not decoration:
        # `veda_log.step_end` is module state shared with every job thread
        # in the process, and several earlier tests deliberately start work
        # they never wait for (the conflict and concurrency ones), so a
        # thread outliving its own test can call this spy. Keying by job is
        # what keeps this assertion about this job.
        seen.append((kwargs.get("job_id"),
                     runstatus.read(paths["status_path"])["phase"]))
        return real(*args, **kwargs)

    monkeypatch.setattr(jobs_module.veda_log, "step_end", spy)
    mgr = JobManager()

    def work(progress_callback, stop_file):
        return False

    handle = mgr.start("p1", "step", work, **paths)
    assert job_finished(handle)
    assert [phase for job, phase in seen if job == handle.job_id] == ["failed"]


@pytest.mark.filterwarnings(
    # The worker thread does die of it -- that is the premise, not a
    # surprise. This test is about what the file says afterwards.
    "ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_baseexception_leaves_a_true_line_not_running(paths):
    """`except Exception` does not catch KeyboardInterrupt or SystemExit.
    The thread dies either way; what matters is that the file does not keep
    saying `running` with a pid behind it that is gone."""
    mgr = JobManager()

    def work(progress_callback, stop_file):
        raise KeyboardInterrupt

    mgr.start("p1", "step", work, **paths)
    assert wait_until(
        lambda: runstatus.read(paths["status_path"])["phase"] == "failed")
    # The file settles before the thread finishes unwinding, so wait for the
    # thread too: the warning this test filters is reported against whatever
    # test is running when the thread actually dies.
    for thread in threading.enumerate():
        if thread.name.startswith("veda-job-step-"):
            thread.join(5)


def test_a_stale_stop_marker_does_not_kill_the_next_run(paths):
    """Otherwise Run appears to do nothing at all."""
    paths["stop_file"].write_text("stop")
    mgr = JobManager()
    handle = mgr.start("p1", "step", lambda **kw: True, **paths)
    assert wait_until(lambda: handle.status == "completed")


# --- stopping, with a real process ------------------------------------------

def process_state(pid):
    """'running', 'zombie' or 'gone'.

    `os.kill(pid, 0)` is not enough and the difference bit once already: a
    killed child that nobody has waited on is a zombie, and a zombie answers
    signal 0 exactly like a live process. A test that used os.kill would
    report "the tool survived" for a tool that was already dead.
    """
    try:
        with open(f"/proc/{pid}/stat") as handle:
            fields = handle.read().rsplit(") ", 1)[1].split()
        return "zombie" if fields[0] == "Z" else "running"
    except (OSError, IndexError):
        return "gone"


def test_stopping_kills_the_process_group(paths):
    """The gate: the tool actually dies, and so does what it spawned.

    The worker deliberately does not kill anything. It registers its process
    and waits. Killing is the manager's job, delegated to cancel.py -- that
    is the division the whole module is built on, and a test where the
    worker tidies up after itself would pass with the manager doing nothing.

    A grandchild is used because that is the real shape: NetMHCpan is a tcsh
    wrapper, Vaxign-ML a shell script running Docker, GibbsCluster a perl
    script that forks. Signalling the direct child leaves the real work
    running, which is why every tool subprocess is started detached and the
    whole group is signalled.
    """
    mgr = JobManager()
    seen = {}

    spawn_grandchild = (
        "import subprocess, sys, time;"
        "p = subprocess.Popen([sys.executable, '-c',"
        " 'import time; time.sleep(120)']);"
        "print(p.pid, flush=True);"
        "time.sleep(120)")

    def work(progress_callback, stop_file):
        proc = subprocess.Popen(
            [sys.executable, "-c", spawn_grandchild],
            stdout=subprocess.PIPE, text=True,
            start_new_session=True)
        seen["child"] = proc.pid
        seen["grandchild"] = int(proc.stdout.readline().strip())
        seen["proc"] = proc
        handle.active_procs.add(proc)
        # Wait for the marker and return. Nothing is signalled from here.
        while not cancel.stopped(stop_file):
            time.sleep(0.02)
        return False

    handle = mgr.start("p1", "step", work, **paths)
    assert wait_until(lambda: "grandchild" in seen, timeout=10)
    assert process_state(seen["grandchild"]) == "running"

    assert mgr.stop("p1", "step") is True
    assert wait_until(lambda: handle.status == "stopped", timeout=15)

    assert wait_until(
        lambda: process_state(seen["child"]) in ("gone", "zombie"),
        timeout=15), "the tool itself outlived the stop"
    assert wait_until(
        lambda: process_state(seen["grandchild"]) in ("gone", "zombie"),
        timeout=15), "the real work outlived the stop -- only the wrapper died"
    assert runstatus.read(paths["status_path"])["phase"] == "stopped"


def test_the_whole_group_is_gone_within_five_seconds(paths):
    """Phase 3's exit gate names a number, so the number is measured.

    Not a duplicate of the test above: that one proves the grandchild dies
    at all and allows generous timeouts for a slow machine. This one is
    about latency, because the thing being protected is a person who has
    just realised they started a four-hour run on the wrong input. A Stop
    that works in thirty seconds is a Stop they will press three times.
    """
    mgr = JobManager()
    seen = {}

    spawn_grandchild = (
        "import subprocess, sys, time;"
        "p = subprocess.Popen([sys.executable, '-c',"
        " 'import time; time.sleep(120)']);"
        "print(p.pid, flush=True);"
        "time.sleep(120)")

    def work(progress_callback, stop_file):
        proc = subprocess.Popen(
            [sys.executable, "-c", spawn_grandchild],
            stdout=subprocess.PIPE, text=True, start_new_session=True)
        seen["child"] = proc.pid
        seen["grandchild"] = int(proc.stdout.readline().strip())
        handle.active_procs.add(proc)
        while not cancel.stopped(stop_file):
            time.sleep(0.02)
        return False

    handle = mgr.start("p1", "step", work, **paths)
    assert wait_until(lambda: "grandchild" in seen, timeout=10)

    started = time.monotonic()
    assert mgr.stop("p1", "step") is True
    assert wait_until(
        lambda: process_state(seen["child"]) in ("gone", "zombie")
        and process_state(seen["grandchild"]) in ("gone", "zombie"),
        timeout=5.0), "the process group outlived a five-second stop"
    elapsed = time.monotonic() - started
    assert elapsed < 5.0, f"stop took {elapsed:.2f}s"

    # And the status file says so, so a client that reconnects is not told
    # the run is still going.
    assert wait_until(lambda: handle.status == "stopped", timeout=5)
    assert runstatus.read(paths["status_path"])["phase"] == "stopped"


def test_stop_marks_stopping_before_the_worker_notices(paths):
    """A Run button that re-enables while the tool is dying invites a second
    run into the same folder."""
    mgr = JobManager()
    seen_stopping = {}

    def work(progress_callback, stop_file):
        while not cancel.stopped(stop_file):
            time.sleep(0.02)
        seen_stopping["at_exit"] = handle.stopping
        return False

    handle = mgr.start("p1", "step", work, **paths)
    time.sleep(0.05)
    mgr.stop("p1", "step")
    assert handle.stopping is True
    assert wait_until(lambda: handle.status == "stopped")
    assert seen_stopping["at_exit"] is True


def test_stopping_nothing_is_false_not_an_error():
    assert JobManager().stop("p1", "never-started") is False


def test_stop_all_stops_everything(paths, workdir):
    mgr = JobManager()

    def work(progress_callback, stop_file):
        while not cancel.stopped(stop_file):
            time.sleep(0.02)
        return False

    mgr.start("p1", "a", work, **paths)
    mgr.start("p1", "b", work, log_path=workdir / "b.log",
              status_path=workdir / "b.txt", stop_file=workdir / "B")
    assert len(mgr.stop_all()) == 2
    assert wait_until(lambda: not mgr.active_jobs())


# --- what a page is told -----------------------------------------------------

def test_state_of_a_never_run_step_is_idle(paths):
    state = JobManager().state_of("p1", "step", paths["status_path"])
    assert state["status"] == "idle"
    assert state["source"] == "file"


def test_state_of_a_finished_run_comes_from_the_file(paths):
    paths["status_path"].write_text(runstatus.completed_line(9.5))
    state = JobManager().state_of("p1", "step", paths["status_path"])
    assert state["status"] == "completed"
    assert state["elapsed"] == 9.5


def test_state_heals_an_orphan_and_says_so(paths):
    paths["status_path"].write_text("running:999999:1:4:1")
    state = JobManager().state_of("p1", "step", paths["status_path"])
    assert state["status"] == "stopped"
    assert state["source"] == "healed"


def test_recover_heals_every_orphan_it_is_given(tmp_path):
    files = []
    for i in range(3):
        d = tmp_path / f"step{i}"
        d.mkdir()
        f = d / "status.txt"
        f.write_text("running:999999")
        files.append(f)
    live = tmp_path / "live.txt"
    live.write_text(runstatus.running_line())

    healed = JobManager().recover(files + [live])
    assert len(healed) == 3
    assert all(f.read_text() == "stopped" for f in files)
    assert live.read_text() != "stopped"


# --- subscribers --------------------------------------------------------------

async def test_a_subscriber_receives_progress(paths):
    mgr = JobManager()
    mgr.bind_loop(asyncio.get_running_loop())
    gate = {"go": False}

    def work(progress_callback, stop_file):
        while not gate["go"]:
            time.sleep(0.01)
        progress_callback("running", 1, 4, 1)
        while gate["go"]:
            time.sleep(0.01)
        return True

    mgr.start("p1", "step", work, **paths)
    queue, unsubscribe = mgr.subscribe("p1", "step")
    assert queue is not None
    gate["go"] = True
    payload = await asyncio.wait_for(queue.get(), timeout=5)
    assert payload["project_id"] == "p1"
    gate["go"] = False
    unsubscribe()


async def test_a_slow_subscriber_cannot_stall_a_run(paths):
    """A suspended browser tab must not be able to stall a NetMHC run."""
    mgr = JobManager()
    mgr.bind_loop(asyncio.get_running_loop())
    done = {"ok": False}

    def work(progress_callback, stop_file):
        for i in range(500):
            progress_callback("running", i, 500, 1)
        done["ok"] = True
        return True

    mgr.start("p1", "step", work, **paths)
    queue, _ = mgr.subscribe("p1", "step", maxsize=2)
    assert wait_until(lambda: done["ok"], timeout=10), \
        "the worker blocked on a subscriber that stopped reading"


def test_subscribing_to_nothing_is_none_not_an_error():
    queue, unsubscribe = JobManager().subscribe("p1", "nothing")
    assert queue is None
    unsubscribe()


# --- the detail channel, which is what makes step 1's fetch legible ----------
#
# Step 1 fetches sequences from UniProt one accession at a time, and a bar
# that says "431 of 1,815" while a network stall is happening is
# indistinguishable from a bar that is about to move. `progress_callback`
# therefore takes a `detail` dict -- the accession in flight and the speed --
# which rides on the SSE event and deliberately does *not* go into
# `status.txt`.
#
# That last part is the contract worth pinning. `status.txt` is read by the
# Streamlit app and by `runstatus.parse`, both of which expect
# `running:<pid>:<done>:<total>:<parts>` and nothing else. Adding a field
# would be a wire-format change to a file this tree does not own.

def test_a_detail_dict_reaches_the_live_progress(paths, workdir):
    mgr = JobManager()

    def work(progress_callback=None, stop_file=None, **kw):
        progress_callback("running", 3, 10, 1,
                          {"uniprot_id": "P0DQD2", "speed_kbs": 12.5})
        return True

    handle = mgr.start("p1", "upload", work, project_dir=workdir, **paths)
    assert wait_until(lambda: handle.progress.get("detail"))
    assert handle.progress["detail"] == {"uniprot_id": "P0DQD2",
                                         "speed_kbs": 12.5}
    assert handle.progress["completed"] == 3
    assert handle.progress["total"] == 10


def test_the_detail_never_reaches_the_status_file(paths, workdir):
    """`status.txt` is a contract with every project folder Streamlit wrote.

    `runstatus.parse` and the Streamlit app both read
    `running:<pid>:<done>:<total>:<parts>`. A sixth field would be a
    wire-format change to a file this tree does not own.
    """
    mgr = JobManager()
    status = paths["status_path"]
    released = threading.Event()

    def work(progress_callback=None, stop_file=None, **kw):
        progress_callback("running", 3, 10, 1,
                          {"uniprot_id": "P0DQD2", "speed_kbs": 12.5})
        released.wait(5)
        return True

    handle = mgr.start("p1", "upload", work, project_dir=workdir, **paths)
    assert wait_until(lambda: status.exists()
                      and "running" in status.read_text())
    line = status.read_text().strip()
    released.set()
    assert wait_until(lambda: handle.status != "running")

    assert "P0DQD2" not in line and "speed" not in line
    parsed = runstatus.parse(line)
    assert parsed["phase"] == runstatus.RUNNING
    assert parsed["done"] == 3 and parsed["total"] == 10


# --- DeepTMHMM's progress, read back out of its own log ----------------------

from veda import pipeline


def test_the_newest_count_is_the_one_reported(tmp_path):
    """DeepTMHMM rewrites one line with a carriage return, so the log
    holds every version of it. The last is the current one."""
    log = tmp_path / "deeptmhmm.log"
    log.write_text(
        "Step 3/4 | Predicting topologies for sequences in batches of 1...\n"
        "Topology prediction:   0% 0/25 [00:00<?, ?seq/s]"
        "\rTopology prediction:   4% 1/25 [01:50<44:02, 110.12s/seq]"
        "\rTopology prediction:   8% 2/25 [03:46<43:42, 114.01s/seq]")
    assert pipeline._deeptmhmm_progress(log) == (
        "predicting topologies", 2, 25)


def test_the_phase_is_reported_before_the_count_exists(tmp_path):
    """The first minutes are set-up, with no per-sequence line yet. A
    phase is still better than the word "running" on its own."""
    log = tmp_path / "deeptmhmm.log"
    log.write_text("Step 1/4 | Loading model...\n"
                   "Step 2/4 | Reading the FASTA...\n")
    assert pipeline._deeptmhmm_progress(log) == ("Reading the FASTA", None, None)


def test_a_log_with_nothing_to_report_reports_nothing(tmp_path):
    log = tmp_path / "deeptmhmm.log"
    log.write_text("Executing: /some/python -u worker.py\n")
    assert pipeline._deeptmhmm_progress(log) is None


def test_a_log_that_is_not_there_is_not_a_crash(tmp_path):
    """Progress is a courtesy. It must never be the thing that fails a
    run that is otherwise going fine."""
    assert pipeline._deeptmhmm_progress(tmp_path / "never.log") is None


def test_only_the_tail_is_read(tmp_path):
    """A local run's log is large. Reading all of it every two seconds,
    for an hour, to find one line is not a courtesy."""
    log = tmp_path / "deeptmhmm.log"
    log.write_text("x" * 2_000_000
                   + "\rTopology prediction:  40% 10/25 [18:00<27:00, 110s/seq]")
    assert pipeline._deeptmhmm_progress(log, tail_bytes=256) == (
        "predicting topologies", 10, 25)


def test_a_runner_calling_the_old_progress_protocol_is_named(tmp_path):
    """Streamlit's callback was (percent, message); this one is
    (phase, completed, total, parts, detail).

    Swapped, a float lands where the phase goes and reaches the status
    file, which surfaced as `data must be str, not float` -- a message
    naming neither the step nor the protocol, raised from a run whose tool
    had already succeeded. Refused here instead, with the step's name in
    it, so the next one takes minutes to find rather than an afternoon.
    """
    from veda.services import jobs

    class Handle:
        step_key = "vaxign_ml"
        status = "running"
        progress = None

    manager = jobs.JobManager.__new__(jobs.JobManager)
    with pytest.raises(TypeError) as caught:
        manager._progress(Handle(), 0.33, "Vaxign-ML: moving files")

    assert "vaxign_ml" in str(caught.value)
    assert "percent" in str(caught.value)


def test_a_phase_that_is_a_string_still_goes_through(tmp_path):
    from veda.services import jobs

    class Handle:
        step_key = "deeptmhmm"
        status = "running"
        progress = None
        stop_file = tmp_path / "STOP"
        status_path = tmp_path / "status.txt"
        job_id = "abc123"
        subscribers = ()

    manager = jobs.JobManager.__new__(jobs.JobManager)
    manager._publish = lambda *a, **k: None
    handle = Handle()
    manager._progress(handle, "predicting topologies", 3, 25, 1)
    assert handle.progress["phase"] == "predicting topologies"
    assert handle.progress["completed"] == 3
    assert handle.progress["pct"] == 12.0
