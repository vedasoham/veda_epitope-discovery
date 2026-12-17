"""Reading what DeepTMHMM wrote, which is where its results were lost.

DeepTMHMM labels each prediction by appending " | <class>" to the header it
was given. A UniProt FASTA header already has pipes in it:

    >sp|SYN0001|OMPA_SYNTH | GLOB

Splitting that on the first pipe gives "sp" as the protein id and "SYN0001"
as the topology class -- for every protein in the file. The parsed records
go into a dict keyed by that id, so twenty-five proteins collapsed into one
and the worker then deleted the .3line and .gff3 files it had just read.
A thirty-eight-minute run came out as a single row.

The fixtures here are the two files' real formats, with synthetic sequences.
"""

import pytest

from veda.workers import tmhmm_worker
from veda.workers import tmhmm_local_worker

WORKERS = [tmhmm_worker, tmhmm_local_worker]

THREE_LINE = """>sp|SYN0001|OMPA_SYNTH | GLOB
MKAAAAAAAAAGG
IIIIIIIIIIIII
>sp|SYN0002|FLIC_SYNTH | TM
MKBBBBBBBBBGG
IIIIIMMMMOOOO
>sp|SYN0003|HTPB_SYNTH | SP+TM
MKCCCCCCCCCGG
SSSSSMMMMOOOO
"""

GFF = """# sp|SYN0001|OMPA_SYNTH Length: 13
# sp|SYN0001|OMPA_SYNTH Number of predicted TMRs: 0
sp|SYN0001|OMPA_SYNTH\tinside\t1\t13
//
# sp|SYN0002|FLIC_SYNTH Length: 13
# sp|SYN0002|FLIC_SYNTH Number of predicted TMRs: 1
sp|SYN0002|FLIC_SYNTH\tinside\t1\t5
sp|SYN0002|FLIC_SYNTH\tTMhelix\t6\t9
sp|SYN0002|FLIC_SYNTH\toutside\t10\t13
//
"""


@pytest.mark.parametrize("worker", WORKERS, ids=lambda w: w.__name__)
def test_every_protein_survives_a_header_with_pipes_in_it(worker):
    """Three proteins in, three out. It used to be one."""
    parsed = worker.parse_3line(THREE_LINE)
    assert set(parsed) == {"sp|SYN0001|OMPA_SYNTH",
                           "sp|SYN0002|FLIC_SYNTH",
                           "sp|SYN0003|HTPB_SYNTH"}


@pytest.mark.parametrize("worker", WORKERS, ids=lambda w: w.__name__)
def test_the_class_is_the_topology_class_not_the_accession(worker):
    """`class` held "SYN0001" -- the accession, read as a topology."""
    parsed = worker.parse_3line(THREE_LINE)
    assert parsed["sp|SYN0001|OMPA_SYNTH"]["class"] == "GLOB"
    assert parsed["sp|SYN0002|FLIC_SYNTH"]["class"] == "TM"
    assert parsed["sp|SYN0003|HTPB_SYNTH"]["class"] == "SP+TM"


@pytest.mark.parametrize("worker", WORKERS, ids=lambda w: w.__name__)
def test_the_sequence_and_its_topology_stay_together(worker):
    parsed = worker.parse_3line(THREE_LINE)
    record = parsed["sp|SYN0002|FLIC_SYNTH"]
    assert record["sequence"] == "MKBBBBBBBBBGG"
    assert record["topology"] == "IIIIIMMMMOOOO"
    assert len(record["sequence"]) == len(record["topology"])


@pytest.mark.parametrize("worker", WORKERS, ids=lambda w: w.__name__)
def test_a_header_with_no_class_is_not_cut_at_one_of_its_own_pipes(worker):
    """Only DeepTMHMM's own " | " separates the class. A header without
    one is a whole id, not an id and a class."""
    parsed = worker.parse_3line(">sp|SYN0009|TUFA_SYNTH\nMKA\nIII\n")
    assert list(parsed) == ["sp|SYN0009|TUFA_SYNTH"]
    assert parsed["sp|SYN0009|TUFA_SYNTH"]["class"] == "UNKNOWN"


@pytest.mark.parametrize("worker", WORKERS, ids=lambda w: w.__name__)
def test_the_gff_is_keyed_the_same_way_as_the_three_line(worker):
    """Or nothing merges. `\\w+` stops at the first pipe, so the comment
    lines were keyed on the last pipe-free run of the header -- a third
    name, matching neither the FASTA nor the .3line."""
    parsed = worker.parse_gff(GFF)
    assert set(parsed) == {"sp|SYN0001|OMPA_SYNTH", "sp|SYN0002|FLIC_SYNTH"}
    assert parsed["sp|SYN0002|FLIC_SYNTH"]["length"] == 13
    assert parsed["sp|SYN0002|FLIC_SYNTH"]["num_tmrs"] == 1
    assert len(parsed["sp|SYN0002|FLIC_SYNTH"]["gff_entries"]) == 3


@pytest.mark.parametrize("worker", WORKERS, ids=lambda w: w.__name__)
def test_the_two_files_join_up(worker):
    """The point of keying them the same way."""
    three = worker.parse_3line(THREE_LINE)
    gff = worker.parse_gff(GFF)
    joined = [pid for pid in three if pid in gff]
    assert joined == ["sp|SYN0001|OMPA_SYNTH", "sp|SYN0002|FLIC_SYNTH"]
