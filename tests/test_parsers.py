"""What `parsers.parse_netmhc_output` makes of real NetMHC output shapes.

Class I and class II differ in more than their column names: the rank column
is `%Rank` in one and `%Rank_EL` in the other, the strong/weak thresholds are
0.5/2.0 against 1.0/5.0, and class II is recognised by the word `Inverted` in
its header. All three have been got wrong at some point, so all three are
pinned here.
"""

from backend import parsers


def _by_peptide(records):
    out = {}
    for r in records:
        out.setdefault(r["peptide"], []).append(r)
    return out


def test_class_i_fields(fixtures):
    recs = parsers.parse_netmhc_output(fixtures / "netmhcpan_out.txt")
    assert len(recs) == 8                      # 4 peptides x 2 alleles
    assert {r["allele"] for r in recs} == {"HLA-A*01:01", "HLA-B*07:02"}
    assert all(r["protein_id"] == "PEPLIST" for r in recs)

    first = _by_peptide(recs)["SYNPEPTID"][0]
    assert first["rank"] == 0.212
    assert first["level"] == "SB"


def test_class_i_binding_levels(fixtures):
    by_pep = _by_peptide(parsers.parse_netmhc_output(
        fixtures / "netmhcpan_out.txt"))

    # Tagged in the BindLevel column.
    assert [r["level"] for r in by_pep["SYNPEPTID"]] == ["SB", "SB"]
    assert [r["level"] for r in by_pep["AQYKLDEFG"]] == ["WB", ""]
    assert [r["level"] for r in by_pep["MKWVTFISL"]] == ["", "WB"]

    # No tag at all: the level comes from the class I thresholds instead,
    # which is the path taken whenever the tool is run without -BA.
    gg = by_pep["GGVLKSLEE"]
    assert gg[0]["rank"] == 0.400 and gg[0]["level"] == "SB"
    assert gg[1]["rank"] == 30.0 and gg[1]["level"] == ""


def test_class_ii_uses_its_own_thresholds(fixtures):
    by_pep = _by_peptide(parsers.parse_netmhc_output(
        fixtures / "netmhciipan_out.txt"))

    # 3.2 is a non-binder under the class I cut-off of 2.0 and a weak binder
    # under the class II cut-off of 5.0. Getting the class wrong here is
    # silent, so this is the assertion that catches it.
    assert by_pep["VKDTYFAELRM"][0]["rank"] == 3.2
    assert by_pep["VKDTYFAELRM"][0]["level"] == "WB"

    assert [r["level"] for r in by_pep["KLASSIIPEPTIDE"]] == ["SB", "SB"]
    assert [r["level"] for r in by_pep["AQYKLDEFG"]] == ["", ""]


def test_class_ii_identity_column(fixtures):
    recs = parsers.parse_netmhc_output(fixtures / "netmhciipan_out.txt")
    assert len(recs) == 6
    assert {r["protein_id"] for r in recs} == {"Sequence"}
    assert {r["allele"] for r in recs} == {"DRB1_0101", "DRB1_0102"}


def test_missing_file_is_empty_not_an_exception(tmp_path):
    assert parsers.parse_netmhc_output(tmp_path / "nope.txt") == []
