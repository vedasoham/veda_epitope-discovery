"""What left this machine, and when.

`veda_log.data_event` exists so that question is answerable from one file,
and its own docstring says "the DeepTMHMM cloud submission goes here". It
did not: the only caller was the upload route, so a cloud run -- the single
path in the whole pipeline that sends sequence data off this machine --
left no trace in the data log at all.

The local branch is logged too, deliberately. Without it, the absence of a
`cloud_submit` could mean "ran locally" or "the logging is broken", and an
audit record that cannot tell those apart is not one.
"""

from pathlib import Path

import pytest

from veda import pipeline


@pytest.fixture
def events(monkeypatch):
    """Capture data_event calls instead of writing them to the log."""
    seen = []
    monkeypatch.setattr(pipeline.veda_log, "data_event",
                        lambda action, **fields: seen.append((action, fields)))
    return seen


@pytest.fixture
def fasta(tmp_path):
    path = tmp_path / "surface.fasta"
    path.write_text(">A\nMKKLLLSLVLSAALLAGC\n>B\nMSRIAKFLLASTLALSFG\n")
    return path


def stub_the_run(monkeypatch, tmp_path):
    """Stop before the subprocess. The event is logged before the launch."""
    monkeypatch.setattr(pipeline.config, "TMHMM_WORKER_SCRIPT",
                        _touch(tmp_path / "worker.py"))
    monkeypatch.setattr(pipeline.config, "TMHMM_PYTHON",
                        _touch(tmp_path / "python"))
    monkeypatch.setattr(pipeline.subprocess, "Popen", _Boom)


def _touch(path: Path) -> Path:
    path.write_text("")
    return path


class _Boom(Exception):
    """Raised in place of spawning, so the test never starts a real tool."""

    def __init__(self, *args, **kwargs):
        raise RuntimeError("the worker must not be launched in this test")


def test_a_cloud_run_is_recorded_as_data_leaving(events, fasta, tmp_path,
                                                 monkeypatch):
    stub_the_run(monkeypatch, tmp_path)
    pipeline.run_deeptmhmm(fasta, machine="cloud")

    assert [action for action, _ in events] == ["cloud_submit"]
    _, fields = events[0]
    assert fields["destination"] == "BioLib DTU/DeepTMHMM"
    assert fields["sequences"] == 2
    assert fields["source_file"] == "surface.fasta"


def test_a_local_run_is_recorded_as_staying_here(events, fasta, tmp_path,
                                                 monkeypatch):
    stub_the_run(monkeypatch, tmp_path)
    pipeline.run_deeptmhmm(fasta, machine="local")

    assert [action for action, _ in events] == ["local_run"]
    _, fields = events[0]
    assert fields["tool"] == "DeepTMHMM"
    assert fields["sequences"] == 2
    # Nothing left the machine, so there is no destination to name.
    assert "destination" not in fields


def test_an_empty_input_is_refused_before_anything_is_logged(events, tmp_path,
                                                             monkeypatch):
    """No sequences means no submission, so the data log must stay silent."""
    stub_the_run(monkeypatch, tmp_path)
    empty = tmp_path / "empty.fasta"
    empty.write_text("")

    assert pipeline.run_deeptmhmm(empty, machine="cloud") is False
    assert events == []


def test_the_count_logged_is_the_count_submitted(events, tmp_path,
                                                 monkeypatch):
    """The number in the audit record has to be the number of sequences."""
    stub_the_run(monkeypatch, tmp_path)
    many = tmp_path / "many.fasta"
    many.write_text("".join(f">P{i}\nMKKLLL\n" for i in range(17)))

    pipeline.run_deeptmhmm(many, machine="cloud")
    assert events[0][1]["sequences"] == 17
