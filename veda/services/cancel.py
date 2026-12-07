"""Running a tool so that it can actually be stopped.

Every step's Stop button writes a `STOP` file into the step's working
directory, and the worker is supposed to notice. Most of them never did:
a worker's whole job was one blocking `subprocess.run()` of the tool, so
the earliest the file could be seen was after the tool had finished of its
own accord. The button appeared to do nothing, the status flipped to
"stopped" minutes later when the run ended anyway, and -- because nothing
ever signalled the child -- the tool went on using the machine either way.

`run()` here is `subprocess.run()` that watches for that file while it
waits. Two details matter:

* The child is started in its own session, so the signal goes to the whole
  process group. The NetMHC tools are tcsh wrappers that exec the real
  binary, and Vaxign-ML is a shell script that runs `docker`; killing only
  the process we spawned would leave the actual work running.
* SIGTERM first, SIGKILL after a grace period. A tool that is midway
  through writing its output gets the chance to stop cleanly, and one that
  ignores SIGTERM still goes away.

`stopped()` is the same check for the places that have their own loop to
put it in (the batched MHC runner, the DeepTMHMM poller).
"""

import os
import signal
import subprocess
import time
from pathlib import Path

#: How often to look for the stop file while a tool runs. The cost is one
#: `stat` per interval against a local directory, so this can be short
#: enough that Stop feels immediate.
POLL_SECONDS = 0.25

#: How long a signalled tool is given to exit before it is killed outright.
GRACE_SECONDS = 5.0


class Cancelled(Exception):
    """Raised by `check()` when the stop file has appeared."""


def stopped(stop_file):
    """Has the user asked for this run to stop?"""
    if not stop_file:
        return False
    try:
        return Path(stop_file).exists()
    except OSError:
        return False


def check(stop_file):
    """Raise `Cancelled` if the user has asked for this run to stop."""
    if stopped(stop_file):
        raise Cancelled("stopped by user")


def _signal_group(proc, sig):
    """Signal the child's whole process group, falling back to the child.

    `start_new_session` makes the child a group leader, so its pid is the
    group id. If it has already exited the group is gone, which is not an
    error here.
    """
    try:
        os.killpg(os.getpgid(proc.pid), sig)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.send_signal(sig)
        except (ProcessLookupError, OSError):
            pass


def terminate(proc, grace=GRACE_SECONDS):
    """Stop a running child: SIGTERM, then SIGKILL if it hangs on."""
    if proc.poll() is not None:
        return
    _signal_group(proc, signal.SIGTERM)
    try:
        proc.wait(timeout=grace)
        return
    except subprocess.TimeoutExpired:
        pass
    _signal_group(proc, signal.SIGKILL)
    try:
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        pass


def run(cmd, stop_file=None, capture_output=False, text=False,
        poll=POLL_SECONDS, grace=GRACE_SECONDS, **popen_kwargs):
    """`subprocess.run()`, abandoned if `stop_file` appears while it waits.

    Returns a `CompletedProcess` with an extra `cancelled` attribute. On
    cancellation the return code is whatever the signal left behind, so
    callers must look at `cancelled` and not at the code to tell a stopped
    run from a failed one.

    With no `stop_file` this is a plain blocking run, so it is safe to use
    everywhere a worker currently calls `subprocess.run()`.
    """
    if capture_output:
        popen_kwargs.setdefault("stdout", subprocess.PIPE)
        popen_kwargs.setdefault("stderr", subprocess.PIPE)
    # Its own process group, so terminate() reaches the tool and not just
    # the wrapper script we asked for.
    popen_kwargs.setdefault("start_new_session", True)

    proc = subprocess.Popen(cmd, text=text, **popen_kwargs)
    out = err = None
    cancelled = False

    # communicate() with a timeout is documented as safe to retry, which is
    # what makes this loop possible: the pipes keep being drained between
    # polls, so a chatty tool cannot deadlock on a full buffer. There is no
    # `input` argument for the same reason -- a write interrupted by the
    # timeout could not be resumed. A worker that must feed the child's
    # stdin drives its own Popen and calls wait() below.
    while True:
        try:
            out, err = proc.communicate(timeout=poll)
            break
        except subprocess.TimeoutExpired:
            if stopped(stop_file):
                cancelled = True
                terminate(proc, grace=grace)
                try:
                    out, err = proc.communicate(timeout=grace)
                except (subprocess.TimeoutExpired, ValueError):
                    pass
                break

    result = subprocess.CompletedProcess(cmd, proc.returncode, out, err)
    # CompletedProcess is a plain class, so this just sticks.
    result.cancelled = cancelled
    return result


def stream(cmd, on_line, stop_file=None, **popen_kwargs):
    """Run `cmd`, passing each output line to `on_line` as it arrives.

    For the workers that show a live log rather than collecting output at
    the end. Returns `(returncode, cancelled)`.

    The stop file is checked between lines *and* while waiting for one, so
    a tool that goes quiet for an hour is still stoppable: the read runs on
    the child and the poll runs here, both ending at the same `terminate`.
    """
    popen_kwargs.setdefault("stdout", subprocess.PIPE)
    popen_kwargs.setdefault("stderr", subprocess.STDOUT)
    popen_kwargs.setdefault("start_new_session", True)
    popen_kwargs.setdefault("text", True)

    proc = subprocess.Popen(cmd, **popen_kwargs)
    cancelled = False
    try:
        for line in proc.stdout:
            if stopped(stop_file):
                cancelled = True
                break
            on_line(line.rstrip("\n"))
    finally:
        if cancelled or stopped(stop_file):
            cancelled = True
            terminate(proc)
        proc.wait()
        if proc.stdout:
            proc.stdout.close()
    return proc.returncode, cancelled


def wait(proc, stop_file=None, poll=POLL_SECONDS, grace=GRACE_SECONDS):
    """Wait for an already-started child, stopping it if asked.

    Returns True if the run was cancelled. For workers that need the
    `Popen` object themselves (to write to its stdin, say) and only want
    the waiting part from here.
    """
    while True:
        try:
            proc.wait(timeout=poll)
            return False
        except subprocess.TimeoutExpired:
            if stopped(stop_file):
                terminate(proc, grace=grace)
                return True


def clear(stop_file):
    """Remove the stop file, so the next run does not start cancelled."""
    if not stop_file:
        return
    try:
        Path(stop_file).unlink()
    except OSError:
        pass


def sleep(seconds, stop_file=None, poll=POLL_SECONDS):
    """Sleep, but wake early if the run is stopped. True if it was.

    For the pauses workers take between units of work -- a `time.sleep(60)`
    between polls of a remote job used to mean Stop took up to a minute to
    be noticed.
    """
    deadline = time.monotonic() + seconds
    while True:
        if stopped(stop_file):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(poll, remaining))
