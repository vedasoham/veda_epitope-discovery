"""Counting verdicts in a tool's result CSV.

The property that matters is the one the old inline copies got wrong: an
unreadable file must be distinguishable from a file that says "none".
"""

import pytest

from backend.services.tabular import count_rows_where


def write(tmp_path, text):
    path = tmp_path / "results.csv"
    path.write_text(text, encoding="utf-8")
    return path


def test_counts_the_rows_with_that_verdict(tmp_path):
    path = write(tmp_path, "ID,Prediction\np1,Non-Toxin\np2,Toxin\n"
                           "p3,Non-Toxin\n")
    assert count_rows_where(path, "Prediction", "Non-Toxin") == (2, 3)


def test_none_matching_is_not_the_same_as_unreadable(tmp_path):
    path = write(tmp_path, "ID,Prediction\np1,Toxin\n")
    assert count_rows_where(path, "Prediction", "Non-Toxin") == (0, 1)


def test_a_missing_file_reports_that_it_could_not_be_read(tmp_path):
    assert count_rows_where(tmp_path / "nothing.csv", "Prediction", "x") == \
        (None, None)


def test_an_empty_file_is_not_a_table(tmp_path):
    assert count_rows_where(write(tmp_path, ""), "Prediction", "x") == \
        (None, None)


def test_a_header_with_no_rows_is_a_table_with_nothing_in_it(tmp_path):
    path = write(tmp_path, "ID,Prediction\n")
    assert count_rows_where(path, "Prediction", "Non-Toxin") == (0, 0)


def test_an_absent_column_matches_nothing_rather_than_raising(tmp_path):
    path = write(tmp_path, "ID,Verdict\np1,Non-Toxin\n")
    assert count_rows_where(path, "Prediction", "Non-Toxin") == (0, 1)


def test_the_match_is_exact(tmp_path):
    """"IL4-inducing" and "IL4 non-inducing" differ by one substring."""
    path = write(tmp_path, "ID,Prediction\np1,IL4-inducing\n"
                           "p2,IL4 non-inducing\n")
    assert count_rows_where(path, "Prediction", "IL4-inducing") == (1, 2)


def test_a_directory_is_not_readable_as_a_table(tmp_path):
    assert count_rows_where(tmp_path, "Prediction", "x") == (None, None)


def test_undecodable_bytes_do_not_stop_the_count(tmp_path):
    """A result file truncated mid-write should still be summarised."""
    path = tmp_path / "results.csv"
    path.write_bytes(b"ID,Prediction\np1,Non-Toxin\np2,\xff\xfe\n")
    matching, total = count_rows_where(path, "Prediction", "Non-Toxin")
    assert (matching, total) == (1, 2)
