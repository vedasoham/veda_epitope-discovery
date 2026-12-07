"""Running NetMHC in batches: resume, stop, chunking, and the numbers.

The real tool is not installed on a test machine and takes hours where it
is, so `run_mhc` is injected. That is not a weakening of the test: nothing
here is about what NetMHCpan computes. What is under test is the batching
loop around it -- which is where the bugs have actually been, and where a
regression costs a user a run that was three hours in.

Every peptide below is invented. The JSON shape is copied from real tool
output; the data in it is not, and that is a rule rather than an accident.
"""

import json

import pytest

from backend.services import mhc_runner


# --- a stand-in for the tool ------------------------------------------------

def fasta_with(n_records, path):
    """`n_records` synthetic peptides, so batching has something to split."""
    lines = []
    for i in range(n_records):
        lines.append(f">SYNTH{i:04d}|invented peptide {i}")
        lines.append("MKTAYIAKQR")
    path.write_text("\n".join(lines) + "\n")
    return path


def fake_tool(records_per_call=2, calls=None, fail=False):
    """A `run_mhc` that writes plausible output instead of predicting.

    Records what it was asked for in `calls`, so a test can assert on the
    allele chunking without reading the tool's mind.
    """
    def run(fasta_file, tool, species, alleles, max_jobs, log_file, length,
            stop_file=None):
        if calls is not None:
            calls.append({"fasta": fasta_file.name, "alleles": list(alleles),
                          "tool": tool, "length": length})
        if fail:
            return False
        out = fasta_file.parent / f"{fasta_file.stem}.json"
        rows = []
        for i in range(records_per_call):
            allele = alleles[0] if alleles else "HLA-SYNTH"
            rows.append({"peptide": f"PEP{fasta_file.stem}{i}",
                         "allele": allele,
                         "level": "SB" if i == 0 else "WB"})
        out.write_text(json.dumps(rows))
        out.with_suffix(".txt").write_text(f"# {fasta_file.stem}\n")
        return True
    return run


@pytest.fixture
def run_dir(tmp_path):
    d = tmp_path / "netmhcpan"
    d.mkdir()
    return d


# --- allele chunking --------------------------------------------------------
# ALLELE_LIMIT is a command-line length limit, not a tuning knob: past it the
# invocation is too long for the shell and the run fails looking like a tool
# error. These pin the boundary.

def test_chunking_splits_at_twenty():
    chunks = mhc_runner.chunk_alleles([f"A{i}" for i in range(45)])
    assert [len(c) for c in chunks] == [20, 20, 5]


def test_exactly_twenty_is_one_chunk():
    chunks = mhc_runner.chunk_alleles([f"A{i}" for i in range(20)])
    assert len(chunks) == 1


def test_twenty_one_is_two_chunks():
    chunks = mhc_runner.chunk_alleles([f"A{i}" for i in range(21)])
    assert [len(c) for c in chunks] == [20, 1]


def test_no_alleles_still_runs_once():
    """One empty chunk, not zero chunks.

    Zero would mean the loop body never executes and the run "succeeds"
    having done nothing, which is the most confusing possible outcome.
    """
    assert mhc_runner.chunk_alleles([]) == [[]]


def test_the_tool_is_called_once_per_chunk_per_batch(run_dir, tmp_path):
    calls = []
    fasta_path = fasta_with(4, tmp_path / "in.fasta")
    mhc_runner.run_batched(
        "NetMHCpan", fasta_path, run_dir, [f"A{i}" for i in range(25)],
        batch_size=2, settle_seconds=0, run_mhc=fake_tool(calls=calls))
    # 2 batches x 2 allele chunks
    assert len(calls) == 4
    assert [len(c["alleles"]) for c in calls] == [20, 5, 20, 5]


def test_class_two_reaches_the_class_two_tool(run_dir, tmp_path):
    """The "ii" test is on the lowercased name; it used not to be."""
    calls = []
    fasta_path = fasta_with(2, tmp_path / "in.fasta")
    mhc_runner.run_batched("NetMHCIIpan", fasta_path, run_dir, ["DRB1"],
                           batch_size=2, settle_seconds=0, run_mhc=fake_tool(calls=calls))
    assert {c["tool"] for c in calls} == {"netmhciipan"}


# --- resume -----------------------------------------------------------------

def test_resume_skips_a_part_that_already_has_output(run_dir, tmp_path):
    """The reason a run that died three hours in does not start from zero."""
    calls = []
    fasta_path = fasta_with(4, tmp_path / "in.fasta")
    tool = fake_tool(calls=calls)

    # Pre-place the result for batch 1, part 0, as an interrupted run would.
    mhc_runner.fasta.split_batches(fasta_path, run_dir, batch_size=2)
    (run_dir / "batch_1_part0.json").write_text(
        json.dumps([{"peptide": "PREEXISTING", "allele": "A1", "level": "SB"}]))

    mhc_runner.run_batched("NetMHCpan", fasta_path, run_dir,
                           [f"A{i}" for i in range(25)],
                           batch_size=2, settle_seconds=0, run_mhc=tool)

    ran = {(c["fasta"]) for c in calls}
    assert "batch_1_part0.fasta" not in ran, "re-ran work that was already done"
    assert "batch_1_part1.fasta" in ran
    assert "batch_2_part0.fasta" in ran


def test_the_skipped_part_still_counts_as_progress(run_dir, tmp_path):
    """A skipped batch must advance the bar, or a resumed run looks stuck."""
    seen = []
    fasta_path = fasta_with(2, tmp_path / "in.fasta")
    mhc_runner.fasta.split_batches(fasta_path, run_dir, batch_size=2)
    (run_dir / "batch_1.json").write_text(json.dumps([]))

    mhc_runner.run_batched(
        "NetMHCpan", fasta_path, run_dir, ["A1"], batch_size=2, settle_seconds=0,
        run_mhc=fake_tool(),
        progress_callback=lambda *a: seen.append(a))

    assert ("running", 1, 1, 1) in seen


# --- stopping ---------------------------------------------------------------

def test_a_stop_before_the_first_batch_returns_false(run_dir, tmp_path):
    fasta_path = fasta_with(4, tmp_path / "in.fasta")
    (run_dir / "STOP").write_text("stop")
    seen = []
    ok = mhc_runner.run_batched(
        "NetMHCpan", fasta_path, run_dir, ["A1"], batch_size=2, settle_seconds=0,
        run_mhc=fake_tool(), progress_callback=lambda *a: seen.append(a))
    assert ok is False
    assert ("stopped", None, None, None) in seen


def test_a_stop_mid_chunk_returns_false_and_reports_stopped(run_dir, tmp_path):
    """Stop is noticed between allele chunks, not only between batches.

    One batch is a whole pass over every selected allele. Checking only at
    the batch boundary is the difference between Stop taking a second and
    taking several minutes.
    """
    fasta_path = fasta_with(4, tmp_path / "in.fasta")
    seen, calls = [], []
    inner = fake_tool(calls=calls)

    def stop_after_first_chunk(**kwargs):
        result = inner(**kwargs)
        (run_dir / "STOP").write_text("stop")
        return result

    ok = mhc_runner.run_batched(
        "NetMHCpan", fasta_path, run_dir, [f"A{i}" for i in range(25)],
        batch_size=2, settle_seconds=0, run_mhc=stop_after_first_chunk,
        progress_callback=lambda *a: seen.append(a))

    assert ok is False
    assert ("stopped", None, None, None) in seen
    assert len(calls) == 1, "kept working after Stop"
    assert not (run_dir / "netmhc_results.json").exists()


def test_stopping_clears_the_flag(run_dir, tmp_path):
    """Otherwise the next run stops instantly and looks broken."""
    fasta_path = fasta_with(2, tmp_path / "in.fasta")
    (run_dir / "STOP").write_text("stop")
    mhc_runner.run_batched("NetMHCpan", fasta_path, run_dir, ["A1"],
                           batch_size=2, settle_seconds=0, run_mhc=fake_tool())
    assert not (run_dir / "STOP").exists()


# --- the numbers ------------------------------------------------------------

def test_stats_for_a_two_batch_two_chunk_run(run_dir, tmp_path):
    """Four tool calls, two records each: eight rows, four SB and four WB.

    Every peptide name is distinct per part file, so the counts are known
    exactly rather than depending on set collapse.
    """
    fasta_path = fasta_with(4, tmp_path / "in.fasta")
    ok = mhc_runner.run_batched(
        "NetMHCpan", fasta_path, run_dir, [f"A{i}" for i in range(25)],
        batch_size=2, settle_seconds=0, run_mhc=fake_tool(records_per_call=2))
    assert ok is True

    stats = json.loads((run_dir / "netmhc_stats.json").read_text())
    assert stats["n_batches"] == 2
    assert stats["n_parts"] == 2
    assert stats["n_peptides"] == 8
    assert stats["n_sb"] == 4
    assert stats["n_wb"] == 4
    assert stats["n_nb"] == 0
    assert stats["n_sb_events"] == 4
    assert stats["n_wb_events"] == 4
    assert stats["n_alleles"] == 2        # chunk heads A0 and A20


def test_weak_binders_exclude_the_strong_ones(run_dir, tmp_path):
    """The three counts partition the peptide set; they must add up."""
    fasta_path = fasta_with(2, tmp_path / "in.fasta")
    run_dir.mkdir(exist_ok=True)

    def both_levels(fasta_file, **kwargs):
        out = fasta_file.parent / f"{fasta_file.stem}.json"
        out.write_text(json.dumps([
            {"peptide": "PEPA", "allele": "A1", "level": "SB"},
            {"peptide": "PEPA", "allele": "A2", "level": "WB"},
            {"peptide": "PEPB", "allele": "A1", "level": "WB"},
            {"peptide": "PEPC", "allele": "A1", "level": "NB"},
        ]))
        return True

    mhc_runner.run_batched("NetMHCpan", fasta_path, run_dir, ["A1"],
                           batch_size=2, settle_seconds=0, run_mhc=both_levels)
    stats = json.loads((run_dir / "netmhc_stats.json").read_text())
    assert (stats["n_sb"], stats["n_wb"], stats["n_nb"]) == (1, 1, 1)
    assert stats["n_sb"] + stats["n_wb"] + stats["n_nb"] == stats["n_peptides"]


def test_results_are_concatenated_into_valid_json(run_dir, tmp_path):
    """The native string concatenation has to still produce parseable JSON."""
    fasta_path = fasta_with(4, tmp_path / "in.fasta")
    mhc_runner.run_batched("NetMHCpan", fasta_path, run_dir, ["A1"],
                           batch_size=2, settle_seconds=0, run_mhc=fake_tool(records_per_call=3))
    merged = json.loads((run_dir / "netmhc_results.json").read_text())
    assert isinstance(merged, list)
    assert len(merged) == 6
    assert {"peptide", "allele", "level"} <= set(merged[0])


def test_text_output_is_concatenated_too(run_dir, tmp_path):
    fasta_path = fasta_with(4, tmp_path / "in.fasta")
    mhc_runner.run_batched("NetMHCpan", fasta_path, run_dir, ["A1"],
                           batch_size=2, settle_seconds=0, run_mhc=fake_tool())
    assert (run_dir / "netmhc_out.txt").exists()


def test_cleanup_keeps_exactly_the_five_result_files(run_dir, tmp_path):
    """Intermediates go; a user opening the folder sees the answers."""
    fasta_path = fasta_with(4, tmp_path / "in.fasta")
    mhc_runner.run_batched("NetMHCpan", fasta_path, run_dir, ["A1"],
                           batch_size=2, settle_seconds=0, run_mhc=fake_tool())
    left = {p.name for p in run_dir.iterdir() if p.is_file()}
    assert left == {"NetMHCpan.log", "netmhc_results.json",
                    "netmhc_stats.json", "netmhc_out.txt"}


def test_a_run_where_every_batch_failed_reports_stopped(run_dir, tmp_path):
    seen = []
    fasta_path = fasta_with(2, tmp_path / "in.fasta")
    ok = mhc_runner.run_batched(
        "NetMHCpan", fasta_path, run_dir, ["A1"], batch_size=2, settle_seconds=0,
        run_mhc=fake_tool(fail=True),
        progress_callback=lambda *a: seen.append(a))
    assert ok is False
    assert ("stopped", None, None, None) in seen


# --- progress phases --------------------------------------------------------

def test_progress_reports_running_then_finalizing_then_completed(run_dir, tmp_path):
    seen = []
    fasta_path = fasta_with(4, tmp_path / "in.fasta")
    mhc_runner.run_batched(
        "NetMHCpan", fasta_path, run_dir, ["A1"], batch_size=2, settle_seconds=0,
        run_mhc=fake_tool(), progress_callback=lambda *a: seen.append(a))

    phases = [p[0] for p in seen]
    assert phases[0] == "running"
    assert phases[-1] == "completed"
    assert "finalizing" in phases
    assert seen[0] == ("running", 0, 2, 1), "must announce the total up front"


def test_a_run_with_no_callback_still_works(run_dir, tmp_path):
    """The callback is optional; a worker that does not care must not crash."""
    fasta_path = fasta_with(2, tmp_path / "in.fasta")
    assert mhc_runner.run_batched("NetMHCpan", fasta_path, run_dir, ["A1"],
                                  batch_size=2, settle_seconds=0, run_mhc=fake_tool()) is True


# --- reading stats back off disk -------------------------------------------

def test_read_stats_recovers_the_numbers_from_the_merged_file(run_dir, tmp_path):
    """The fallback for a run whose stats file is missing or corrupt."""
    fasta_path = fasta_with(4, tmp_path / "in.fasta")
    mhc_runner.run_batched("NetMHCpan", fasta_path, run_dir, ["A1"],
                           batch_size=2, settle_seconds=0, run_mhc=fake_tool(records_per_call=2))
    (run_dir / "netmhc_stats.json").unlink()

    got = mhc_runner.read_stats(run_dir / "netmhc_results.json")
    n_pep, n_all, n_sb, n_wb, n_nb, sb_ev, wb_ev = got
    assert (n_pep, n_sb, n_wb, n_nb) == (4, 2, 2, 0)
    assert (sb_ev, wb_ev) == (2, 2)


def test_read_stats_returns_none_for_a_missing_file(tmp_path):
    assert mhc_runner.read_stats(tmp_path / "nothing.json") is None


def test_cached_stats_notices_the_file_changing(run_dir, tmp_path):
    """Keyed on content, not just path.

    The Streamlit cache this replaces keyed on the path string alone, so a
    partial result read mid-run was served for the rest of the session.
    """
    target = run_dir / "netmhc_results.json"
    target.write_text(json.dumps(
        [{"peptide": "P1", "allele": "A1", "level": "SB"}]))
    first = mhc_runner.cached_stats(target)
    assert first[0] == 1

    target.write_text(json.dumps(
        [{"peptide": "P1", "allele": "A1", "level": "SB"},
         {"peptide": "P2", "allele": "A1", "level": "WB"}]))
    assert mhc_runner.cached_stats(target)[0] == 2
