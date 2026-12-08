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
import threading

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
