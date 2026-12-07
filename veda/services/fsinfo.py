"""The filesystem questions the UI asks on every single redraw.

Streamlit re-runs the whole script for every click, keystroke and poll, and
each run asks the same small set of questions: which steps have output,
does this file exist, how big is it. Against a local disk those are free.
Against a mounted share they are network round trips, and VEDA is built to
be pointed at one -- the folder browser offers them by name.

Measured on an SFTP mount of a machine on the same LAN:

    one Path.exists()                        0.12 s
    projects.done_steps()  (12 tools)        1.50 s
    the same, twelve threads                 1.06 s

Threads barely help, because a GVFS mount funnels every request through one
daemon per connection. So the answers are remembered instead. A step page
asks `done_steps` once for the sidebar and `exists`/`stat` five or six
times for its file listing, which was two to three seconds of lag on every
interaction -- the whole of the reported delay.

Nothing here is a source of truth. A stale answer costs one redraw, and the
things that change the filesystem on purpose -- starting a run, a run
finishing -- call `invalidate()` and get a fresh page immediately. The step
pages deliberately do *not* read `status.txt` through this cache: that file
is how a page learns a run has ended, and it is one cheap read.
"""

import stat as stat_mod
import threading
import time
from pathlib import Path

#: How long an answer is reused. Short enough that a file appearing outside
#: the app (a tool run from a terminal, a share updated elsewhere) is
#: noticed while the user is still looking at the page; long enough that a
#: burst of redraws asks once.
TTL_SECONDS = 10.0

_lock = threading.Lock()
_entries = {}


def invalidate(prefix=None):
    """Forget cached answers, so the next question goes to disk.

    With `prefix`, only the keys that start with it. Called whenever this
    app changes the filesystem itself; a caller that is unsure should pass
    nothing and clear the lot, which costs one slow redraw.
    """
    with _lock:
        if prefix is None:
            _entries.clear()
            return
        for key in [k for k in _entries if str(k[0]).startswith(prefix)]:
            del _entries[key]


def cached(key, producer, ttl=TTL_SECONDS):
    """`producer()`, remembered under `key` for `ttl` seconds.

    `key` is a tuple whose first element names the kind of question, so
    `invalidate(prefix=...)` can clear one kind.

    The producer runs outside the lock. Two redraws asking at once may both
    compute it, which wastes a round trip and is still correct -- holding
    the lock across a slow network call would serialise the whole UI.
    """
    now = time.monotonic()
    with _lock:
        hit = _entries.get(key)
        if hit is not None and hit[0] > now:
            return hit[1]
    value = producer()
    with _lock:
        _entries[key] = (time.monotonic() + ttl, value)
    return value


def info(path, ttl=TTL_SECONDS):
    """`(exists, size, is_dir)` for a path, or `(False, 0, False)`.

    One `stat` where the callers used to do an `exists()` and then a
    `stat()` -- two round trips to answer one question about one file.
    """
    def ask():
        try:
            st = Path(path).stat()
        except (OSError, ValueError):
            return (False, 0, False)
        return (True, st.st_size, stat_mod.S_ISDIR(st.st_mode))

    return cached(("info", str(path)), ask, ttl=ttl)


def exists(path, ttl=TTL_SECONDS):
    """Does this path exist? Shares its answer with `info`."""
    return info(path, ttl=ttl)[0]
