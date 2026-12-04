"""FASTA walking, batching, length filtering, and the upload path guard."""

from pathlib import Path

import pytest

from backend.services import fasta, uploads


SAMPLE = (
    ">SYNTH001 first protein\n"
    "MKTAYIAKQR\n"
    "QISFVKSHFS\n"
    ">SYNTH002 second protein\n"
    "QLVEAGGGLV\n"
    ">SYNTH003 third protein\n"
    "MA*\n"
)


@pytest.fixture
def sample(tmp_path):
    p = tmp_path / "in.fasta"
    p.write_text(SAMPLE)
    return p


# --- iter_records -----------------------------------------------------------

def test_sequence_lines_are_joined(sample):
    records = list(fasta.iter_records(sample))
    assert records[0] == ("SYNTH001 first protein", "MKTAYIAKQRQISFVKSHFS")
    assert len(records) == 3


def test_header_keeps_its_description_and_loses_its_marker(sample):
    headers = [h for h, _ in fasta.iter_records(sample)]
    assert headers[1] == "SYNTH002 second protein"
    assert not any(h.startswith(">") for h in headers)


def test_blank_lines_are_ignored(tmp_path):
    p = tmp_path / "gappy.fasta"
    p.write_text(">A\n\nMKT\n\n\nAYI\n\n>B\nQLV\n")
    assert list(fasta.iter_records(p)) == [("A", "MKTAYI"), ("B", "QLV")]


def test_leading_junk_before_the_first_header_is_dropped(tmp_path):
    p = tmp_path / "junk.fasta"
    p.write_text("some preamble\nmore preamble\n>A\nMKT\n")
    assert list(fasta.iter_records(p)) == [("A", "MKT")]


def test_bytes_and_streams_work_too(sample):
    from io import StringIO
    as_bytes = list(fasta.iter_records(SAMPLE.encode("utf-8")))
    as_stream = list(fasta.iter_records(StringIO(SAMPLE)))
    as_path = list(fasta.iter_records(sample))
    assert as_bytes == as_stream == as_path


def test_count_records(sample):
    assert fasta.count_records(sample) == 3


# --- parse_content ----------------------------------------------------------

def test_parse_content_takes_the_accession_from_the_header(sample):
    frame = fasta.parse_content(SAMPLE.encode("utf-8"))
    assert list(frame.columns) == ["UniProtID", "Sequence"]
    assert list(frame["UniProtID"]) == ["SYNTH001", "SYNTH002", "SYNTH003"]
    assert frame["Sequence"][0] == "MKTAYIAKQRQISFVKSHFS"


def test_parse_content_of_nothing_is_an_empty_frame_with_columns():
    frame = fasta.parse_content(b"")
    assert frame.empty
    assert list(frame.columns) == ["UniProtID", "Sequence"]


# --- batching ---------------------------------------------------------------

def test_split_batches_sizes_and_order(tmp_path):
    src = tmp_path / "many.fasta"
    src.write_text("".join(f">P{i:03d}\nMKTAYIAKQR\n" for i in range(25)))

    batches = fasta.split_batches(src, tmp_path / "batches", batch_size=10)
    assert [p.name for p in batches] == ["batch_1.fasta", "batch_2.fasta",
                                         "batch_3.fasta"]
    assert fasta.count_records(batches[0]) == 10
    assert fasta.count_records(batches[2]) == 5


def test_split_batches_loses_nothing(tmp_path):
    src = tmp_path / "many.fasta"
    src.write_text("".join(f">P{i:03d}\nMKTAYIAKQR\n" for i in range(25)))
    batches = fasta.split_batches(src, tmp_path / "b", batch_size=7)

    seen = [r for b in batches for r in fasta.iter_records(b)]
    assert seen == list(fasta.iter_records(src))


def test_exact_multiple_leaves_no_empty_trailing_batch(tmp_path):
    src = tmp_path / "ten.fasta"
    src.write_text("".join(f">P{i}\nMKT\n" for i in range(10)))
    batches = fasta.split_batches(src, tmp_path / "b", batch_size=5)
    assert len(batches) == 2
    assert all(fasta.count_records(b) == 5 for b in batches)


def test_empty_input_produces_no_batches(tmp_path):
    src = tmp_path / "empty.fasta"
    src.write_text("")
    assert fasta.split_batches(src, tmp_path / "b") == []


# --- length filtering -------------------------------------------------------

def test_filter_by_length_keeps_the_range(tmp_path):
    src = tmp_path / "peps.fasta"
    src.write_text(">short\nMKT\n>ok\nMKTAYIAKQ\n>long\n" + "M" * 40 + "\n")

    out, kept, total = fasta.filter_by_length(src, tmp_path / "f",
                                              min_len=9, max_len=22)
    assert (kept, total) == (1, 3)
    assert [h for h, _ in fasta.iter_records(out)] == ["ok"]


def test_stop_codons_do_not_count_towards_length(tmp_path):
    """A translated sequence ends in *; counting it pushes a 22-mer to 23."""
    src = tmp_path / "stop.fasta"
    src.write_text(">p\n" + "M" * 22 + "*\n")

    out, kept, _ = fasta.filter_by_length(src, tmp_path / "f",
                                          min_len=9, max_len=22)
    assert kept == 1
    assert [s for _, s in fasta.iter_records(out)] == ["M" * 22]


def test_sequences_are_upper_cased(tmp_path):
    src = tmp_path / "lower.fasta"
    src.write_text(">p\nmktayiakq\n")
    out, _, _ = fasta.filter_by_length(src, tmp_path / "f", min_len=1)
    assert [s for _, s in fasta.iter_records(out)] == ["MKTAYIAKQ"]


def test_open_ended_bounds(tmp_path):
    src = tmp_path / "peps.fasta"
    src.write_text(">a\nMKT\n>b\nMKTAYIAKQ\n")
    _, kept_min, _ = fasta.filter_by_length(src, tmp_path / "f1", min_len=9)
    _, kept_max, _ = fasta.filter_by_length(src, tmp_path / "f2", max_len=5)
    _, kept_all, _ = fasta.filter_by_length(src, tmp_path / "f3")
    assert (kept_min, kept_max, kept_all) == (1, 1, 2)


def test_length_report_matches_the_filter(tmp_path):
    src = tmp_path / "peps.fasta"
    src.write_text(">short\nMKT\n>ok\nMKTAYIAKQ\n>long\n" + "M" * 40 + "\n")

    report = fasta.length_report(src, min_len=9, max_len=22)
    _, kept, total = fasta.filter_by_length(src, tmp_path / "f",
                                            min_len=9, max_len=22)
    assert report == {"total": 3, "kept": 1, "too_short": 1, "too_long": 1}
    assert (report["kept"], report["total"]) == (kept, total)


def test_length_report_writes_nothing(tmp_path):
    src = tmp_path / "peps.fasta"
    src.write_text(">a\nMKT\n")
    before = set(tmp_path.iterdir())
    fasta.length_report(src, min_len=9)
    assert set(tmp_path.iterdir()) == before


# --- upload paths -----------------------------------------------------------

@pytest.mark.parametrize("name", [
    "../../../../tmp/evil.fasta",
    "..\\..\\windows\\evil.fasta",
    "/etc/cron.d/evil.fasta",
    "subdir/../../escape.fasta",
])
def test_traversal_is_reduced_to_a_basename(tmp_path, name):
    resolved = uploads.safe_path(tmp_path, name)
    assert resolved is not None
    assert resolved.parent == tmp_path
    assert resolved.resolve().is_relative_to(tmp_path.resolve())


@pytest.mark.parametrize("name", ["", ".", "..", "/", None])
def test_names_with_no_usable_basename_are_refused(tmp_path, name):
    assert uploads.safe_path(tmp_path, name) is None


def test_a_whitespace_name_is_contained_rather_than_refused(tmp_path):
    """Documenting what it does, which is not quite what you would design.

    A name of spaces is not rejected; it becomes a file called "   " inside
    the upload directory. That is ugly but not dangerous, and the property
    this function exists for -- the write cannot leave upload_dir -- holds.
    Left as it is because Phase 0 moves this code without changing it.
    """
    resolved = uploads.safe_path(tmp_path, "   ")
    assert resolved.parent == tmp_path


def test_an_ordinary_name_is_left_alone(tmp_path):
    assert uploads.safe_path(tmp_path, "TA_tau.xlsx") == tmp_path / "TA_tau.xlsx"


def test_write_stream_chunks_without_loading_everything(tmp_path):
    from io import BytesIO
    payload = b"x" * (3 * uploads.CHUNK_BYTES + 17)
    seen = []
    total = uploads.write_stream(BytesIO(payload), tmp_path / "big.bin",
                                 progress=seen.append)

    assert total == len(payload)
    assert (tmp_path / "big.bin").stat().st_size == len(payload)
    assert len(seen) == 4                      # three full chunks and the tail
    assert seen[-1] == len(payload)


def test_write_stream_creates_the_directory(tmp_path):
    from io import BytesIO
    uploads.write_stream(BytesIO(b"hello"), tmp_path / "new" / "f.txt")
    assert (tmp_path / "new" / "f.txt").read_bytes() == b"hello"


# --- a file chosen from the project folder ----------------------------------

def test_local_file_looks_like_an_uploaded_file(tmp_path):
    """Step 1 reads .name, .size, .getvalue() and .getbuffer() off it."""
    src = tmp_path / "TA_tau.xlsx"
    src.write_bytes(b"spreadsheet bytes")

    chosen = uploads.LocalFile(src)
    assert chosen.name == "TA_tau.xlsx"
    assert chosen.size == len(b"spreadsheet bytes")
    assert chosen.getvalue() == b"spreadsheet bytes"
    assert bytes(chosen.getbuffer()) == b"spreadsheet bytes"


def test_the_contents_are_read_once(tmp_path):
    """Each read of a file on a network mount is a trip across the link."""
    src = tmp_path / "big.fasta"
    src.write_bytes(b">A\nMKT\n")

    chosen = uploads.LocalFile(src)
    first = chosen.getvalue()
    src.write_bytes(b"CHANGED ON DISK")
    assert chosen.getvalue() is first


def test_a_file_already_in_place_is_recognised(tmp_path):
    src = tmp_path / "input.fasta"
    src.write_bytes(b">A\nMKT\n")
    chosen = uploads.LocalFile(src)

    assert chosen.is_same_file(src)
    assert chosen.is_same_file(tmp_path / "." / "input.fasta")
    assert not chosen.is_same_file(tmp_path / "elsewhere.fasta")


def test_is_same_file_survives_a_path_that_cannot_be_resolved(tmp_path):
    chosen = uploads.LocalFile(tmp_path / "gone.fasta")
    assert chosen.is_same_file("\0not-a-path") is False


def test_size_of_a_missing_file_is_none_not_an_exception(tmp_path):
    """A network mount can drop between choosing a file and reading it."""
    assert uploads.LocalFile(tmp_path / "vanished").size is None
