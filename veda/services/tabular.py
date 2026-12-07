"""Reading a tool's result table.

Five of the seven tool pages report the same thing about their output: how
many rows carry one particular verdict. Each used to do it with its own copy
of a csv.DictReader loop wrapped in a bare `except: pass`, so a truncated or
unreadable result file produced no summary *and* no complaint -- the page
looked exactly as it does when a tool legitimately finds nothing.
"""

import csv


def count_rows_where(path, column, value):
    """(matching, total) rows of the CSV at `path`, or (None, None).

    None means the file could not be read as a table. That is different from
    a file with no matching rows, and the caller is expected to say so.
    """
    matching = total = 0
    try:
        with open(path, newline="", encoding="utf-8", errors="replace") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames:
                return None, None
            for row in reader:
                total += 1
                if row.get(column) == value:
                    matching += 1
    except (OSError, csv.Error):
        return None, None
    return matching, total
