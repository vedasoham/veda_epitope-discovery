"""`pipeline.process_netmhc_results` in both of the shapes it is called in.

Steps 2 and 3 call it with no `txt_file` when they parse an existing
`netmhc_out.txt`; the batched runner calls it with an explicit path. The
second form was the only one that worked: `stats_out` was assigned inside
the branch that handles an explicit path and written in both, so the
no-argument form raised UnboundLocalError as soon as there was anything to
parse. Both forms are exercised here.
"""

import json

from backend import pipeline


def _seed(out_dir, fixture, name):
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / name
    target.write_text(fixture.read_text())
    return target


def test_default_filename_form(tmp_path, fixtures):
    """No txt_file argument: reads netmhc_out.txt, writes netmhc_results.json."""
    out = tmp_path / "netmhcpan"
    _seed(out, fixtures / "netmhcpan_out.txt", "netmhc_out.txt")

    assert pipeline.process_netmhc_results(out) is True

    results = json.loads((out / "netmhc_results.json").read_text())
    assert len(results) == 8
    assert (out / "netmhc_stats.json").exists()


def test_explicit_path_form(tmp_path, fixtures):
    """With a txt_file: the JSON is named after it."""
    out = tmp_path / "netmhcpan"
    txt = _seed(out, fixtures / "netmhcpan_out.txt", "SB_peptides.txt")

    assert pipeline.process_netmhc_results(out, txt) is True
    assert (out / "SB_peptides.json").exists()
    assert (out / "netmhc_stats.json").exists()


def test_stats_counts(tmp_path, fixtures):
    """The stats file is what Steps 2 and 3 show without reloading the JSON.

    Four peptides across two alleles. SYNPEPTID is SB for both, MKWVTFISL is
    WB for one, AQYKLDEFG is WB for one, GGVLKSLEE is SB for one by rank.
    A peptide that is ever a strong binder counts as SB and not also as WB,
    hence `n_wb` being weak-binders-minus-strong.
    """
    out = tmp_path / "netmhcpan"
    _seed(out, fixtures / "netmhcpan_out.txt", "netmhc_out.txt")
    pipeline.process_netmhc_results(out)

    stats = json.loads((out / "netmhc_stats.json").read_text())
    assert stats["n_peptides"] == 4
    assert stats["n_alleles"] == 2
    assert stats["n_sb"] == 2                  # SYNPEPTID, GGVLKSLEE
    assert stats["n_wb"] == 2                  # AQYKLDEFG, MKWVTFISL
    assert stats["n_nb"] == 0
    assert stats["n_sb_events"] == 3           # SYNPEPTID twice, GGVLKSLEE once
    assert stats["n_wb_events"] == 2


def test_no_output_file_is_false_not_a_crash(tmp_path):
    out = tmp_path / "netmhcpan"
    out.mkdir()
    assert pipeline.process_netmhc_results(out) is False
