"""The SQLite index over a NetMHC result file.

Every fixture here is synthetic. The real files this was developed against
are unpublished research data and stay where they are; what the tests pin is
the *shape* -- a flat list of peptide-allele pairs where a non-binder has an
empty level string -- which is the only part the index depends on.
"""

import json
import sqlite3
import time
from pathlib import Path

import pytest

from veda.services import resultsdb


def hits(*rows):
    """A result file's records, from terse tuples."""
    return [{"protein_id": p, "peptide": q, "allele": a,
             "affinity": aff, "rank": rank, "level": lvl}
            for p, q, a, aff, rank, lvl in rows]


SAMPLE = hits(
    ("P1", "AAAAAAAAA", "HLA-A01:01", 12.5, 0.10, "SB"),
    ("P1", "AAAAAAAAA", "HLA-B07:02", 980.0, 3.40, ""),
    ("P1", "CCCCCCCCC", "HLA-A01:01", 140.0, 1.20, "WB"),
    ("P2", "DDDDDDDDD", "HLA-A01:01", 44.0, 0.40, "SB"),
    ("P2", "DDDDDDDDD", "HLA-B07:02", 2200.0, 9.90, ""),
    ("P2", "EEEEEEEEE", "HLA-B07:02", 300.0, 1.90, "WB"),
)


@pytest.fixture
def results(tmp_path):
    path = tmp_path / "netmhc_results.json"
    path.write_text(json.dumps(SAMPLE))
    return path


# --- building -----------------------------------------------------------------

def test_the_index_lands_beside_the_file_it_describes(results):
    db = resultsdb.ensure(results)
    assert db == results.with_suffix(".sqlite")
    assert db.is_file()


def test_an_empty_level_is_stored_as_nb(results):
    db = resultsdb.ensure(results)
    counts = dict(sqlite3.connect(db).execute(
        "SELECT level, COUNT(*) FROM hits GROUP BY level"))
    assert counts == {"SB": 2, "WB": 2, "NB": 2}


def test_the_result_file_is_never_rewritten(results):
    before = results.read_bytes()
    resultsdb.ensure(results)
    assert results.read_bytes() == before


def test_a_half_written_index_is_not_left_where_a_reader_would_find_it(
        results, monkeypatch):
    """A build that dies leaves no `.sqlite` for the next request to trust.

    The build writes `.sqlite.building` and renames it, so an interrupted
    build is a stray temp file rather than an index that looks current and
    is missing most of its rows.
    """
    real = resultsdb._as_float

    def explode(value):
        raise KeyboardInterrupt("pulled the plug mid-insert")

    monkeypatch.setattr(resultsdb, "_as_float", explode)
    with pytest.raises(KeyboardInterrupt):
        resultsdb.ensure(results)
    monkeypatch.setattr(resultsdb, "_as_float", real)
    assert not results.with_suffix(".sqlite").exists()


# --- staleness ----------------------------------------------------------------

def test_an_index_of_the_current_file_is_reused(results):
    first = resultsdb.ensure(results)
    stamp = first.stat().st_mtime_ns
    assert resultsdb.ensure(results).stat().st_mtime_ns == stamp


def test_a_rerun_that_changes_the_results_invalidates_the_index(results):
    resultsdb.ensure(results)
    assert resultsdb.is_current(results)
    time.sleep(0.01)
    results.write_text(json.dumps(SAMPLE + hits(
        ("P3", "FFFFFFFFF", "HLA-A01:01", 9.0, 0.05, "SB"))))
    assert not resultsdb.is_current(results)
    db = resultsdb.ensure(results)
    assert resultsdb.page(db)["total"] == 7


def test_current_path_reports_nothing_rather_than_building(results):
    assert resultsdb.current_path(results) is None
    resultsdb.ensure(results)
    assert resultsdb.current_path(results) is not None


# --- a read-only project folder ----------------------------------------------

def test_an_unwritable_project_folder_gets_its_index_elsewhere(
        results, tmp_path, monkeypatch):
    """A results table that cannot be viewed because its *cache* cannot be
    written would be a poor trade. Project folders are routinely read-only
    mounts."""
    spare = tmp_path / "cache"
    real_connect = sqlite3.connect

    def refuse(target, *args, **kwargs):
        # Only the project folder itself: the spare cache is a sibling
        # under tmp_path, and refusing both would test nothing.
        if Path(str(target)).parent == results.parent:
            raise OSError(30, "Read-only file system")
        return real_connect(target, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", refuse)
    db = resultsdb.ensure(results, fallback_dir=spare)
    monkeypatch.undo()
    assert spare in db.parents
    assert resultsdb.page(db)["total"] == 6


def test_without_a_fallback_the_error_is_raised_not_swallowed(
        results, monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr(sqlite3, "connect", refuse)
    with pytest.raises(OSError):
        resultsdb.ensure(results)


# --- paging -------------------------------------------------------------------

def test_a_page_reports_what_its_numbers_are_of(results):
    db = resultsdb.ensure(results)
    page = resultsdb.page(db, limit=2, level="SB")
    assert page["total"] == 6       # the whole table
    assert page["matched"] == 2     # the filter
    assert len(page["rows"]) == 2


def test_paging_through_the_whole_table_repeats_nothing(results):
    """The sort has a tie-break, so rows cannot shuffle between pages.

    Without one, SQLite is free to return equal-ranked rows in any order and
    a row can appear on two pages or on none -- which is invisible until a
    user says a peptide went missing.
    """
    db = resultsdb.ensure(results)
    seen = []
    for offset in range(0, 6, 2):
        seen += [(r["peptide"], r["allele"])
                 for r in resultsdb.page(db, offset=offset, limit=2)["rows"]]
    assert len(seen) == 6
    assert len(set(seen)) == 6


def test_sorting_descending_reverses_the_order(results):
    db = resultsdb.ensure(results)
    up = [r["rank"] for r in resultsdb.page(db, sort="rank")["rows"]]
    down = [r["rank"] for r in resultsdb.page(db, sort="rank",
                                              descending=True)["rows"]]
    assert up == sorted(up)
    assert down == sorted(down, reverse=True)


@pytest.mark.parametrize("column", sorted(resultsdb.SORTABLE))
def test_every_column_the_api_offers_can_actually_be_sorted_by(results, column):
    db = resultsdb.ensure(results)
    assert len(resultsdb.page(db, sort=column)["rows"]) == 6


def test_a_sort_column_that_is_not_offered_is_refused(results):
    db = resultsdb.ensure(results)
    with pytest.raises(ValueError):
        resultsdb.page(db, sort="rank; DROP TABLE hits")


def test_filters_are_bound_values_not_pasted_sql(results):
    db = resultsdb.ensure(results)
    page = resultsdb.page(db, peptide="' OR 1=1 --")
    assert page["matched"] == 0
    assert resultsdb.page(db)["total"] == 6


def test_filtering_by_peptide_is_a_substring_search(results):
    db = resultsdb.ensure(results)
    assert resultsdb.page(db, peptide="DDD")["matched"] == 2


def test_filters_combine(results):
    db = resultsdb.ensure(results)
    page = resultsdb.page(db, level="SB", allele="HLA-A01:01")
    assert page["matched"] == 2
    assert {r["protein_id"] for r in page["rows"]} == {"P1", "P2"}


# --- facets -------------------------------------------------------------------

def test_the_facets_are_what_the_filter_controls_should_offer(results):
    db = resultsdb.ensure(results)
    facets = resultsdb.facets(db)
    assert {f["name"]: f["count"] for f in facets["levels"]} == {
        "SB": 2, "WB": 2, "NB": 2}
    assert [f["name"] for f in facets["alleles"]] == [
        "HLA-A01:01", "HLA-B07:02"]
    assert facets["n_proteins"] == 2
    assert facets["n_peptides"] == 4


def test_the_facet_counts_agree_with_a_plain_python_count(results):
    """Two code paths over the same file, compared.

    This is the check that caught nothing and was worth writing anyway: the
    index is the only thing the viewer reads, so if it disagrees with the
    file there is no second opinion anywhere in the app.
    """
    db = resultsdb.ensure(results)
    records = json.loads(results.read_text())
    by_hand = {"SB": 0, "WB": 0, "NB": 0}
    for record in records:
        by_hand[record["level"] or "NB"] += 1
    assert {f["name"]: f["count"]
            for f in resultsdb.facets(db)["levels"]} == by_hand


def test_a_run_that_predicted_nothing_indexes_to_an_empty_table(tmp_path):
    path = tmp_path / "netmhc_results.json"
    path.write_text("[]")
    db = resultsdb.ensure(path)
    assert resultsdb.page(db)["total"] == 0
    assert resultsdb.facets(db)["n_peptides"] == 0


def test_a_record_with_an_unparseable_number_does_not_lose_the_row(tmp_path):
    """NetMHC writes `NA` and `-` in numeric columns often enough to matter.

    Dropping the row would quietly shrink the table; storing NULL keeps the
    peptide visible with its number missing, which is the truth.
    """
    path = tmp_path / "netmhc_results.json"
    path.write_text(json.dumps(hits(
        ("P1", "AAAAAAAAA", "HLA-A01:01", "NA", "-", "SB"))))
    db = resultsdb.ensure(path)
    row = resultsdb.page(db)["rows"][0]
    assert row["peptide"] == "AAAAAAAAA"
    assert row["affinity"] is None and row["rank"] is None
