"""Step 13: finding each tool's real output file and collecting it.

`backend/results.py` is the module that knows where eleven tools put their
output under eleven different conventions. Step 13's API endpoint is planned
to call `summary()` directly, so what it returns is a contract, not an
implementation detail.
"""

import json

import pytest

from backend import results


def test_summary_covers_every_tool(project_tree):
    df = results.summary(project_tree)
    assert len(df) == len(results.TOOL_RESULTS)
    assert list(df["Step"]) == sorted(df["Step"])      # ordered by pipeline step
    assert set(df.columns) >= {"Step", "Key", "Tool", "Found", "Rows",
                               "Source", "Size_KB", "Note", "Error"}


def test_summary_finds_deeploc_and_counts_its_rows(project_tree):
    df = results.summary(project_tree)
    row = df[df["Key"] == "deeploc"].iloc[0]
    assert bool(row["Found"])
    assert row["Rows"] == 2
    assert row["Source"] == "deeploc2/results.csv"
    assert row["Error"] == ""


def test_absent_tools_are_reported_not_guessed(project_tree):
    df = results.summary(project_tree)
    missing = df[df["Key"] == "netmhcpan"].iloc[0]
    assert not missing["Found"]
    assert missing["Source"] == ""
    assert missing["Error"] == ""


def test_unparseable_output_reports_the_error_rather_than_raising(project_tree):
    """One tool's broken file must not take the whole Results page down."""
    bad = project_tree / "deeptmhmm"
    bad.mkdir(parents=True, exist_ok=True)
    # The locator's first pattern is deeptmhmm/result.json, so this is found
    # and then fails to load -- which is the case being tested.
    (bad / "result.json").write_text("{ truncated, not valid json")

    df = results.summary(project_tree)          # must not raise
    row = df[df["Key"] == "deeptmhmm"].iloc[0]
    assert bool(row["Found"])                   # the file is there
    # Either it parsed to something, or the failure is reported in the row.
    # What it must not do is propagate out of summary() and blank the page.
    assert (row["Rows"] is not None) or row["Error"] != ""

    # And the other tools' rows survive their neighbour's bad file.
    assert bool(df[df["Key"] == "deeploc"].iloc[0]["Found"])


def test_write_canonical_names_files_by_step(project_tree):
    written = results.write_canonical(project_tree)
    assert len(written) == 1

    out = project_tree / "results"
    assert [p.name for p in sorted(out.iterdir())] == ["05_deeploc.csv"]

    # Step number padded to two digits, so the directory sorts in run order
    # rather than 10, 11, 12, 2, 3.
    _, path, rows = written[0]
    assert path.name.startswith("05_")
    assert rows == 2


def test_collect_is_a_copy_not_a_move(project_tree):
    results.write_canonical(project_tree)
    assert (project_tree / "deeploc2" / "results.csv").exists()


def test_write_canonical_is_repeatable(project_tree):
    first = results.write_canonical(project_tree)
    second = results.write_canonical(project_tree)
    assert len(first) == len(second)
    assert [p.name for p in (project_tree / "results").iterdir()] \
        == ["05_deeploc.csv"]
