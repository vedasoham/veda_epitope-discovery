"""project_data.json under concurrent writers.

Until the run-finish half of provenance was wired up, this file had exactly
one writer: `record_run_start`, on the request thread that launched a step.
Completion is recorded from the job's own thread, so there are now at least
two, and two steps of one project can finish at the same moment. Both
`record_run_start` and `record_run_finish` read the whole file, change one
key and write the whole file back, which is only safe if the read and the
write cannot be separated by another writer.

Two distinct failures live here, and they need separate tests:

  * a **lost update** -- two read-modify-writes interleave, and the one
    that writes second has a stale copy, so the other step's entry is gone;
  * a **torn read** -- `open(path, "w")` truncates before it writes, so a
    reader in that window gets an empty file. `_read_metadata` treats empty
    as corrupt and returns `{}`, so the next write starts from nothing and
    the whole history goes with it.

The second is the worse one: a torn read does not raise, it quietly erases.
"""

import json
import os
import pathlib
import subprocess
import sys
import threading
import time

import pytest

from veda import config


@pytest.fixture
def project(tmp_path):
    d = tmp_path / "project"
    d.mkdir()
    return d


def meta_path(project):
    return project / config.PROJECT_METADATA_FILENAME


def run_together(functions):
    """Start every callable at once and collect anything they raise."""
    errors = []
    start = threading.Barrier(len(functions))

    def wrapped(fn):
        def go():
            start.wait()
            try:
                fn()
            except Exception as exc:      # pragma: no cover - a failure path
                errors.append(exc)
        return go

    threads = [threading.Thread(target=wrapped(f)) for f in functions]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert not any(t.is_alive() for t in threads), "a writer never finished"
    assert errors == []


def test_concurrent_launches_do_not_lose_each_other(project):
    """Twenty steps of one project, recorded at once, are all still there."""
    steps = [f"step{i:02d}" for i in range(20)]
    run_together([
        (lambda s=s: config.record_run_start(project, s, {"input_file": s}))
        for s in steps
    ])

    data = json.loads(meta_path(project).read_text())
    assert sorted(data) == sorted(steps)


def test_a_finish_and_a_launch_do_not_lose_each_other(project):
    """The real pairing: one step completes as the next one is launched."""
    config.record_run_start(project, "algpred", {"input_file": "in.fasta"})

    run_together([
        lambda: config.record_run_finish(project, "algpred",
                                         outputs={"result_file": "out.csv"}),
        lambda: config.record_run_start(project, "toxinpred",
                                        {"input_file": "in.fasta"}),
    ])

    data = json.loads(meta_path(project).read_text())
    assert set(data) == {"algpred", "toxinpred"}
    assert data["algpred"]["state"] == "completed"
    assert data["algpred"]["outputs"] == {"result_file": "out.csv"}
    # The launch half has to survive the finish that ran beside it.
    assert data["algpred"]["inputs"] == {"input_file": "in.fasta"}


def test_update_project_metadata_shares_the_lock(project):
    """The services (step1, mhcfilter, vaxign) write through this one, so it
    has to take part in the same exclusion or it loses the others' work."""
    run_together(
        [lambda: config.update_project_metadata(
            project, "fragpipe", {"in": "x"}, {"out": "y"})]
        + [(lambda s=f"step{i}": config.record_run_start(project, s, {}))
           for i in range(10)]
    )

    data = json.loads(meta_path(project).read_text())
    assert "fragpipe" in data
    assert len([k for k in data if k.startswith("step")]) == 10


def test_a_reader_never_sees_a_half_written_file(project):
    """The torn read, which is what actually bit: a step's record read back
    as an empty file while another step was being written."""
    config.record_run_start(project, "seed", {"input_file": "in.fasta"})
    path = meta_path(project)

    stop = threading.Event()
    seen_bad = []

    def write_forever():
        i = 0
        while not stop.is_set():
            config.record_run_start(project, f"step{i % 5}",
                                    {"input_file": "in.fasta"})
            i += 1

    def read_forever():
        while not stop.is_set():
            text = path.read_text()
            try:
                json.loads(text)
            except ValueError:
                seen_bad.append(text[:80])
                return

    writer = threading.Thread(target=write_forever)
    reader = threading.Thread(target=read_forever)
    writer.start()
    reader.start()
    reader.join(3)
    stop.set()
    writer.join(5)
    reader.join(5)

    assert seen_bad == [], f"reader saw a partial file: {seen_bad[:3]}"


def test_the_file_is_replaced_not_truncated(project):
    """What makes the above true. A reader holding the old file open keeps
    reading the old contents, rather than watching them vanish underneath."""
    config.record_run_start(project, "algpred", {"input_file": "in.fasta"})
    path = meta_path(project)

    with open(path) as held:
        before = json.load(held)
        config.record_run_start(project, "toxinpred", {"input_file": "b.fasta"})
        held.seek(0)
        # Same inode as when it was opened: still only the first step.
        assert set(json.load(held)) == set(before) == {"algpred"}

    assert set(json.loads(path.read_text())) == {"algpred", "toxinpred"}


# --- across processes, and after a crash ------------------------------------
#
# The cutover plan (§19) is for the Streamlit app and the new server to run
# against the same projects, which puts two *processes* on one
# project_data.json. A lock held in one interpreter says nothing about the
# other, so the read-modify-write takes an advisory file lock as well. These
# drive real subprocesses, because a stub that records "flock was called"
# would prove nothing about whether the sequence is actually exclusive.

#: Substituted by plain replace, not .format() or an f-string: the bodies
#: below are full of dict literals and every brace would have to be doubled.
_IMPORT_ROOT = "# __ROOT__"

WRITER_CHILD = '''
import pathlib, sys
# __ROOT__
from veda import config
project = pathlib.Path(sys.argv[1])
tag, count = sys.argv[2], int(sys.argv[3])
for i in range(count):
    config.record_run_start(project, "p%ss%d" % (tag, i),
                            {"input_file": "x.fasta"})
'''

SPINNER_CHILD = '''
import pathlib, sys
# __ROOT__
from veda import config
project = pathlib.Path(sys.argv[1])
i = 0
while True:
    config.record_run_start(project, "spin%d" % (i % 6),
                            {"input_file": "x.fasta"})
    i += 1
'''


def _write_child(tmp_path, name, body):
    """Drop a child script that can import the package under test."""
    import veda
    root = str(pathlib.Path(veda.__file__).resolve().parent.parent)
    path = tmp_path / name
    path.write_text(body.replace(_IMPORT_ROOT,
                                 "sys.path.insert(0, %r)" % root))
    return path


def test_separate_processes_do_not_lose_each_other(project, tmp_path):
    """Three interpreters, thirty steps each, one file."""
    script = _write_child(tmp_path, "writer_child.py", WRITER_CHILD)
    kids = [subprocess.Popen([sys.executable, "-I", str(script),
                              str(project), str(k), "30"])
            for k in range(3)]
    for k in kids:
        assert k.wait(120) == 0

    data = json.loads(meta_path(project).read_text())
    want = {f"p{k}s{i}" for k in range(3) for i in range(30)}
    assert want <= set(data), f"{len(want - set(data))} of {len(want)} lost"


def test_a_kill_mid_write_cannot_destroy_what_was_committed(project, tmp_path):
    """SIGKILL between the truncate and the write is what made this urgent.
    With a rename there is no such window: the old file is intact until the
    new one is complete."""
    script = _write_child(tmp_path, "spin.py", SPINNER_CHILD)

    for i in range(8):
        config.record_run_start(project, f"pre{i}", {"input_file": "x.fasta"})
    committed = set(json.loads(meta_path(project).read_text()))

    for _ in range(6):
        child = subprocess.Popen([sys.executable, "-I", str(script),
                                  str(project)])
        time.sleep(0.08)
        child.kill()
        child.wait(10)
        data = json.loads(meta_path(project).read_text())   # must parse
        assert committed <= set(data), "a kill lost committed history"


def test_temps_orphaned_by_a_crash_are_reclaimed(project):
    """A process killed between mkstemp and os.replace leaves its temp file
    behind. Twenty-five kills left twenty-two of them, so a long-lived
    project folder would silently fill with droppings."""
    config.record_run_start(project, "algpred", {"input_file": "x.fasta"})
    orphans = []
    for i in range(5):
        f = project / f".project_data_orphan{i}"
        f.write_text("{}")
        os.utime(f, (time.time() - 600, time.time() - 600))
        orphans.append(f)

    config.record_run_start(project, "toxinpred", {"input_file": "x.fasta"})

    assert not [f for f in orphans if f.exists()]
    # and the real record is untouched by the sweep
    assert set(json.loads(meta_path(project).read_text())) == {"algpred",
                                                               "toxinpred"}


def test_the_sweep_leaves_a_write_in_flight_alone(project):
    """The sweep runs inside the guard, so on a filesystem that can lock it
    could delete anything it likes. On one that cannot -- a FUSE mount, where
    flock may fail -- another process really could be mid-write, so only
    temps older than the staleness window are touched."""
    config.record_run_start(project, "algpred", {"input_file": "x.fasta"})
    fresh = project / ".project_data_inflight"
    fresh.write_text("{}")                      # mtime = now

    config.record_run_start(project, "toxinpred", {"input_file": "x.fasta"})

    assert fresh.exists(), "a temp written seconds ago was swept"


# --- the guard's own failure modes ------------------------------------------

def test_the_guard_does_not_deadlock_on_itself(project):
    """flock is per open file description, so a nested acquisition on a new
    descriptor would block on a lock this thread already holds -- a deadlock,
    not a reentry. The depth counter is what prevents it."""
    done = []

    def nested():
        with config._metadata_guard(meta_path(project)):
            with config._metadata_guard(meta_path(project)):
                config.record_run_start(project, "inner",
                                        {"input_file": "x.fasta"})
            done.append(True)

    t = threading.Thread(target=nested, daemon=True)
    t.start()
    t.join(10)
    assert done == [True], "nested guard did not return within 10s"
    assert "inner" in json.loads(meta_path(project).read_text())


def test_a_filesystem_that_cannot_lock_still_records(monkeypatch, project):
    """Project folders can be bind mounts or FUSE mounts, and advisory locks
    are not guaranteed on either. Failing to lock must degrade to the thread
    lock, not refuse to record the run."""
    class _NoFlock:
        LOCK_EX = 2
        LOCK_UN = 8

        @staticmethod
        def flock(fd, how):
            raise OSError(95, "Operation not supported")

    monkeypatch.setattr(config, "fcntl", _NoFlock)
    monkeypatch.setattr(config, "_guard_warned", False)

    config.record_run_start(project, "algpred", {"input_file": "x.fasta"})
    config.record_run_finish(project, "algpred", outputs={"result_file": "o"})

    entry = json.loads(meta_path(project).read_text())["algpred"]
    assert entry["state"] == "completed"
    assert entry["outputs"] == {"result_file": "o"}


def test_the_two_modules_spell_the_lock_the_same_way():
    """projects.py repeats the name instead of importing it, because it keeps
    clear of config. That is only safe while they agree."""
    from veda import projects
    assert projects.METADATA_LOCK_FILENAME == config.METADATA_LOCK_FILENAME


def test_the_lock_is_not_exported_or_copied_into_a_duplicate():
    """It is machine-local state about who is writing, like the session lock
    beside it, so it has no business in an export or a copied project."""
    from veda import projects
    assert projects.METADATA_LOCK_FILENAME in projects.EXPORT_SKIP


# --- the mode on the file ---------------------------------------------------

def test_a_new_file_gets_the_mode_a_plain_open_would_have_given_it(project):
    """Writing through a temp file is what makes the write atomic, but
    mkstemp creates at 0600 and os.replace carries that onto the target. The
    writer this replaced used open(), so a project_data.json was as readable
    as the umask allowed; tightening that silently is not an improvement
    anyone asked for."""
    config.record_run_start(project, "algpred", {"input_file": "x.fasta"})

    mode = meta_path(project).stat().st_mode & 0o777
    umask = os.umask(0)
    os.umask(umask)
    assert mode == 0o666 & ~umask, oct(mode)


def test_an_existing_file_keeps_the_mode_it_had(project):
    """And a mode somebody set deliberately survives. On a shared drive --
    the case the session lock exists for -- a project_data.json chmod'ed to
    group-readable must not go back to 0600 on the next step launch."""
    config.record_run_start(project, "algpred", {"input_file": "x.fasta"})
    os.chmod(meta_path(project), 0o664)

    config.record_run_finish(project, "algpred", outputs={"result_file": "o"})
    config.record_run_start(project, "toxinpred", {"input_file": "x.fasta"})
    config.update_project_metadata(project, "fragpipe", {"i": 1}, {"o": 2})

    assert meta_path(project).stat().st_mode & 0o777 == 0o664
