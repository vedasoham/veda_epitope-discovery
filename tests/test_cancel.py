"""Stopping a tool mid-run.

The behaviour under test is the one the Stop buttons were missing: a child
process that is already running has to go away promptly when the stop file
appears, and the caller has to be able to tell that it was stopped rather
than that it failed.

Everything here drives real processes, because the bug being guarded
against was that the signal never reached the real process.
"""

import os
import signal
import subprocess
import sys
import time

import pytest

from backend.services import cancel


def flag(tmp_path):
    return tmp_path / "STOP"


def sleeper(seconds):
    """A child that just waits, so the test controls when it would end."""
    return [sys.executable, "-c", f"import time; time.sleep({seconds})"]


# --- noticing the file ------------------------------------------------------

def test_stopped_is_false_without_a_file(tmp_path):
    assert cancel.stopped(flag(tmp_path)) is False


def test_stopped_is_false_when_no_file_was_given():
    assert cancel.stopped(None) is False


def test_stopped_sees_the_file(tmp_path):
    path = flag(tmp_path)
    path.write_text("stop")
    assert cancel.stopped(path) is True


def test_check_raises_once_the_file_is_there(tmp_path):
    path = flag(tmp_path)
    cancel.check(path)                      # nothing to raise yet
    path.write_text("stop")
    with pytest.raises(cancel.Cancelled):
        cancel.check(path)


# --- run() ------------------------------------------------------------------

def test_run_without_a_stop_file_behaves_like_subprocess_run():
    res = cancel.run([sys.executable, "-c", "print('hi')"],
                     capture_output=True, text=True)
    assert res.returncode == 0
    assert res.stdout.strip() == "hi"
    assert res.cancelled is False


def test_run_reports_a_failing_command_as_failed_not_cancelled(tmp_path):
    res = cancel.run([sys.executable, "-c", "import sys; sys.exit(3)"],
                     stop_file=flag(tmp_path), capture_output=True)
    assert res.returncode == 3
    assert res.cancelled is False


def test_run_returns_promptly_when_the_file_appears(tmp_path):
    """The point of the whole module: a 60 s tool stops in well under one."""
    path = flag(tmp_path)
    path.write_text("stop")                 # already asked for, worst case
    started = time.monotonic()
    res = cancel.run(sleeper(60), stop_file=path, poll=0.05)
    elapsed = time.monotonic() - started
    assert res.cancelled is True
    assert elapsed < 10, f"took {elapsed:.1f}s to abandon a stopped run"


def test_run_is_cancelled_by_a_file_written_after_it_starts(tmp_path):
    path = flag(tmp_path)
    import threading
    threading.Timer(0.3, lambda: path.write_text("stop")).start()
    started = time.monotonic()
    res = cancel.run(sleeper(60), stop_file=path, poll=0.05)
    elapsed = time.monotonic() - started
    assert res.cancelled is True
    assert elapsed < 10


def test_run_collects_output_from_a_run_it_let_finish(tmp_path):
    res = cancel.run(
        [sys.executable, "-c", "import sys; sys.stderr.write('bad')"],
        stop_file=flag(tmp_path), capture_output=True, text=True)
    assert res.stderr == "bad"
    assert res.cancelled is False


# --- reaching the whole process group ---------------------------------------

def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def test_cancelling_kills_a_grandchild_too(tmp_path):
    """Why `start_new_session` is set.

    NetMHCpan is a tcsh wrapper that execs the real binary and Vaxign-ML is
    a shell script that runs `docker`, so signalling only the process we
    spawned would leave the actual work running. The child here prints the
    grandchild's pid and then waits; after cancelling, that pid must be
    gone.
    """
    script = (
        "import subprocess, sys, time\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time;"
        " time.sleep(60)'])\n"
        "print(p.pid, flush=True)\n"
        "time.sleep(60)\n"
    )
    path = flag(tmp_path)
    proc = subprocess.Popen([sys.executable, "-c", script],
                            stdout=subprocess.PIPE, text=True,
                            start_new_session=True)
    grandchild = int(proc.stdout.readline().strip())
    assert _alive(grandchild)

    path.write_text("stop")
    assert cancel.wait(proc, stop_file=path, poll=0.05) is True

    # The group signal is delivered to both; give the kernel a moment to
    # reap before asking.
    for _ in range(100):
        if not _alive(grandchild):
            break
        time.sleep(0.05)
    assert not _alive(grandchild), "the grandchild outlived the cancellation"
    proc.stdout.close()


# --- terminate / wait -------------------------------------------------------

def test_terminate_kills_a_child_that_ignores_sigterm(tmp_path):
    script = ("import signal, time\n"
              "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
              "print('ready', flush=True)\n"
              "time.sleep(60)\n")
    proc = subprocess.Popen([sys.executable, "-c", script],
                            stdout=subprocess.PIPE, text=True,
                            start_new_session=True)
    proc.stdout.readline()
    cancel.terminate(proc, grace=0.5)
    assert proc.poll() is not None
    assert proc.returncode in (-signal.SIGKILL, signal.SIGKILL, 137)
    proc.stdout.close()


def test_terminate_on_an_already_finished_child_is_harmless():
    proc = subprocess.Popen([sys.executable, "-c", "pass"],
                            start_new_session=True)
    proc.wait()
    cancel.terminate(proc)                  # must not raise


def test_wait_returns_false_when_the_run_completes_on_its_own(tmp_path):
    proc = subprocess.Popen(sleeper(0.1), start_new_session=True)
    assert cancel.wait(proc, stop_file=flag(tmp_path), poll=0.05) is False
    assert proc.returncode == 0


# --- stream -----------------------------------------------------------------

def test_stream_passes_every_line_to_the_callback():
    lines = []
    code, cancelled = cancel.stream(
        [sys.executable, "-c", "print('a'); print('b')"], lines.append)
    assert lines == ["a", "b"]
    assert code == 0
    assert cancelled is False


def test_stream_stops_reading_once_the_file_appears(tmp_path):
    """A chatty long-running tool, stopped partway through its output."""
    path = flag(tmp_path)
    script = ("import time\n"
              "for i in range(600):\n"
              "    print(i, flush=True)\n"
              "    time.sleep(0.05)\n")
    lines = []

    def on_line(line):
        lines.append(line)
        if len(lines) == 3:
            path.write_text("stop")

    started = time.monotonic()
    code, cancelled = cancel.stream([sys.executable, "-c", script], on_line,
                                    stop_file=path)
    assert cancelled is True
    assert len(lines) < 600
    assert time.monotonic() - started < 10


# --- sleep / clear ----------------------------------------------------------

def test_sleep_runs_its_full_course_when_nothing_stops_it(tmp_path):
    started = time.monotonic()
    assert cancel.sleep(0.3, stop_file=flag(tmp_path), poll=0.05) is False
    assert time.monotonic() - started >= 0.3


def test_sleep_wakes_early_when_the_file_appears(tmp_path):
    path = flag(tmp_path)
    path.write_text("stop")
    started = time.monotonic()
    assert cancel.sleep(60, stop_file=path, poll=0.05) is True
    assert time.monotonic() - started < 5


def test_clear_removes_the_file_and_tolerates_its_absence(tmp_path):
    path = flag(tmp_path)
    path.write_text("stop")
    cancel.clear(path)
    assert not path.exists()
    cancel.clear(path)                      # must not raise
    cancel.clear(None)
