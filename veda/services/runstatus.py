"""The `status.txt` protocol: six lines that make a crashed run recoverable.

Every long step writes one line to a file in its own output folder, and every
page reads it back. It looks trivial and it is not; it is the only thing that
survives the server process, and almost every rule in it was learned from a
run that got stuck.

    running:<pid>                              started, no progress yet
    running:<pid>:<done>:<total>:<parts>       the two MHC steps' richer line
    finalizing:<pid>:<done>:<total>            merging results, cannot be stopped
    completed:<elapsed>                        finished, seconds to 2 dp
    failed                                     the tool reported an error
    stopped                                    the user cancelled it

WHY THE PID IS IN THERE
-----------------------
Without it, a server that died mid-run leaves a file saying `running`, and
every future page load believes a run is in progress that no process is
performing. The step renders its in-progress view, which can never complete,
and there is no Run button and no way out but deleting the file by hand.

With it, a reader can ask whether that PID is this process. If it is not, the
run belonged to a server that is gone: the file is healed by rewriting it to
`stopped`, and the step falls through to its normal idle view.

WHY IT IS A FILE AND NOT MEMORY
-------------------------------
The same reason the STOP marker is a file. A job may outlive the process that
started it, may be performed by a detached tool or a container, and must be
recoverable by a different process entirely. An in-memory registry answers
none of those; this is the durable half, and `jobs.py` keeps the live half in
step with it.
"""

import os
import re
from pathlib import Path

RUNNING = "running"
FINALIZING = "finalizing"
COMPLETED = "completed"
FAILED = "failed"
STOPPED = "stopped"
IDLE = "idle"
STALE = "stale"

#: Phases a worker is still working in.
ACTIVE_PHASES = (RUNNING, FINALIZING)

#: Terminal phases. A file in one of these is the final word on that run.
TERMINAL_PHASES = (COMPLETED, FAILED, STOPPED)

_NUM = re.compile(r"^-?\d+$")


def running_line(pid=None, done=None, total=None, parts=None):
    """`running:<pid>` or the richer five-field form the MHC steps use."""
    pid = os.getpid() if pid is None else pid
    if done is None or total is None:
        return f"{RUNNING}:{pid}"
    if parts is None:
        return f"{RUNNING}:{pid}:{done}:{total}"
    return f"{RUNNING}:{pid}:{done}:{total}:{parts}"


def finalizing_line(pid=None, done=None, total=None):
    pid = os.getpid() if pid is None else pid
    if done is None or total is None:
        return f"{FINALIZING}:{pid}"
    return f"{FINALIZING}:{pid}:{done}:{total}"


def completed_line(elapsed=None):
    """`completed:<elapsed>`, two decimal places.

    The elapsed time is part of the line rather than a separate file because
    the step header shows "Finished in 12.34 s" and that was the only place
    the number existed.
    """
    if elapsed is None:
        return COMPLETED
    return f"{COMPLETED}:{elapsed:.2f}"


def parse(text):
    """One status line -> a dict. Never raises.

    Returns `{phase, pid, done, total, parts, elapsed, raw}`. An
    unrecognised line is reported as its own phase with everything else
    None, because inventing a phase for it would hide the fact that
    something wrote a line nobody understands.
    """
    raw = (text or "").strip()
    out = {"phase": IDLE, "pid": None, "done": None, "total": None,
           "parts": None, "elapsed": None, "raw": raw}
    if not raw:
        return out

    fields = raw.split(":")
    head = fields[0]
    out["phase"] = head

    def num(i):
        return int(fields[i]) if i < len(fields) and _NUM.match(fields[i]) else None

    if head in (RUNNING, FINALIZING):
        out["pid"] = num(1)
        out["done"] = num(2)
        out["total"] = num(3)
        if head == RUNNING:
            out["parts"] = num(4)
    elif head == COMPLETED and len(fields) > 1:
        try:
            out["elapsed"] = float(fields[1])
        except ValueError:
            pass
    return out


def percent(parsed):
    """0-100, or None when the worker has not said how much there is to do.

    None and 0 are different answers and the caller has to keep them apart:
    one draws an indeterminate bar, the other a bar at the left edge.
    """
    done, total = parsed.get("done"), parsed.get("total")
    if not total or done is None:
        return None
    return max(0.0, min(100.0, 100.0 * done / total))


def read(status_path):
    """Parse the file at `status_path`. A missing file is `idle`.

    One read rather than an `exists()` followed by a read: on a project held
    on a mounted share that is two network round trips to answer one
    question.
    """
    try:
        return parse(Path(status_path).read_text())
    except OSError:
        return parse("")


def write(status_path, line):
    """Write a status line, surviving a project folder that has gone away.

    A status file that cannot be written must not kill the run. On a mount
    that has dropped, finishing the work is better than abandoning it, and
    the page falls back to its idle view either way.
    """
    try:
        Path(status_path).write_text(line)
        return True
    except OSError:
        return False


def is_foreign(parsed, live_pids=None):
    """Did this run belong to a process that is no longer around?

    `live_pids` is for tests and for a server that tracks its own children;
    by default the question is answered against the operating system, which
    is what makes recovery work after a restart.
    """
    if parsed.get("phase") not in ACTIVE_PHASES:
        return False
    pid = parsed.get("pid")
    if pid is None:
        # A pre-PID status file. It cannot be attributed to anything, so it
        # cannot be trusted to be live.
        return True
    if live_pids is not None:
        return pid not in live_pids
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        # It exists and belongs to somebody else. Not ours, but not dead.
        return False
    except OSError:
        return True
    return False


def heal(status_path, live_pids=None):
    """Rewrite an orphaned `running` file to `stopped`. True if it healed one.

    This is what turns "a step that can never finish and has no Run button"
    into "a step offering to start again". It is deliberately destructive of
    the old line: there is no information in `running:<dead pid>` worth
    keeping, and leaving it is the bug.
    """
    parsed = read(status_path)
    if not is_foreign(parsed, live_pids=live_pids):
        return False
    write(status_path, STOPPED)
    return True
