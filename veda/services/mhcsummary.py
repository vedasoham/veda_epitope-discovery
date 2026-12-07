"""The numbers at the top of an MHC step, and where each one came from.

THREE SOURCES, IN THE ORDER STREAMLIT USED THEM
-----------------------------------------------
1. `netmhc_stats.json`, written by `mhc_runner._finalize` at the end of a
   run. Exact, and free to read.
2. A scan of `netmhc_results.json` via `mhc_runner.cached_stats`. Exact and
   expensive, for a run whose stats file is missing or truncated -- an older
   run, or one whose finalize step was interrupted.
3. Nothing. Reported as such.

Why the third matters: a run that scored every peptide as a non-binder and a
run whose results cannot be read both produce `n_sb = 0`, and those need
different things said about them. `source` is in the response so the client
never has to guess which zero it has.

THE CUTOFFS ARE PART OF THE ANSWER
----------------------------------
`level` is assigned by the parser from the tool's %rank against thresholds
that differ by class: NetMHCpan calls a strong binder <= 0.5 and a weak one
<= 2.0, NetMHCIIpan <= 1.0 and <= 5.0. Applying class I's numbers to class
II silently demotes real binders to weak and weak ones to nothing. They are
returned with the counts so that a reader of the numbers can see which
thresholds produced them.
"""

import json
import re
from pathlib import Path

from .mhc_runner import cached_stats

#: %rank thresholds, per tool. Same values as services/figures.py's
#: MHC_CUTOFFS; the two must not disagree, which is why both say where they
#: come from rather than quietly holding a number.
CUTOFFS = {
    "netmhcpan": {"strong": 0.5, "weak": 2.0},
    "netmhciipan": {"strong": 1.0, "weak": 5.0},
}

#: In the log, for a run too old to have put them in the stats file.
_BATCHES = re.compile(r"Total batches:\s*(\d+)")
_CHUNKS = re.compile(r"Allele chunks:\s*(\d+)")
_ELAPSED = re.compile(r"Elapsed(?: time)?:\s*([0-9.]+)")


def cutoffs_for(step_key):
    return dict(CUTOFFS.get(step_key, CUTOFFS["netmhcpan"]))


def summarise(step_key, results_json, stats_json=None, log_file=None,
              status_file=None):
    """Everything the header shows. Never raises: an unreadable run is a
    result too, and the step page has to render for it."""
    results_json = Path(results_json)
    folder = results_json.parent
    stats_json = Path(stats_json or folder / "netmhc_stats.json")

    # Every key, always. A caller that has to write `out.get("n_sb") or 0`
    # will sooner or later write `out["n_sb"]` instead, and a summary that
    # is a different shape depending on whether the run happened is a
    # KeyError waiting for the one project nobody tested with.
    out = {
        "source": "none", "cutoffs": cutoffs_for(step_key),
        "n_peptides": 0, "n_alleles": 0, "n_sb": 0, "n_wb": 0, "n_nb": 0,
        "n_sb_events": None, "n_wb_events": None,
        "n_batches": None, "n_parts": None, "elapsed_seconds": None,
    }
    stats = _from_stats_file(stats_json)
    if stats is not None:
        out.update(stats)
        out["source"] = "stats-file"
    else:
        scanned = _from_scan(results_json)
        if scanned is not None:
            out.update(scanned)
            out["source"] = "scan"

    # Batch counts and elapsed time are not in every stats file: runs from
    # before mhc_runner wrote them have to be read out of the log.
    if out.get("n_batches") is None or out.get("n_parts") is None:
        out.update({k: v for k, v in _from_log(log_file, folder).items()
                    if out.get(k) is None})
    if out.get("elapsed_seconds") is None:
        out["elapsed_seconds"] = _elapsed_from_status(status_file, folder)

    peptides = out.get("n_peptides") or 0
    for level in ("sb", "wb", "nb"):
        count = out.get(f"n_{level}") or 0
        out[f"pct_{level}"] = (100.0 * count / peptides) if peptides else 0.0
    return out


def _from_stats_file(path):
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or "n_peptides" not in data:
        return None
    return {
        "n_peptides": _int(data.get("n_peptides")),
        "n_alleles": _int(data.get("n_alleles")),
        "n_sb": _int(data.get("n_sb")),
        "n_wb": _int(data.get("n_wb")),
        "n_nb": _int(data.get("n_nb")),
        "n_sb_events": _int(data.get("n_sb_events"), None),
        "n_wb_events": _int(data.get("n_wb_events"), None),
        "n_batches": _int(data.get("n_batches"), None),
        "n_parts": _int(data.get("n_parts"), None),
        "elapsed_seconds": _float(data.get("elapsed_seconds")),
    }


def _from_scan(results_json):
    """`mhc_runner.cached_stats`, which returns the seven numbers as a tuple."""
    if not Path(results_json).exists():
        return None
    try:
        scanned = cached_stats(results_json)
    except Exception:                      # noqa: BLE001 - a result too
        return None
    if not scanned:
        return None
    peptides, alleles, sb, wb, nb, sb_events, wb_events = scanned
    return {"n_peptides": peptides, "n_alleles": alleles, "n_sb": sb,
            "n_wb": wb, "n_nb": nb, "n_sb_events": sb_events,
            "n_wb_events": wb_events}


def _from_log(log_file, folder):
    """Batch and chunk counts, out of whichever log is there.

    Last resort before counting `batch_*.fasta` files, which is what the
    Streamlit version fell back to. Kept because projects that old exist.
    """
    candidates = [Path(log_file)] if log_file else []
    candidates += [folder / "NetMHCpan.log", folder / "NetMHCIIpan.log"]
    for path in candidates:
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        found = {}
        batches = _BATCHES.search(text)
        chunks = _CHUNKS.search(text)
        if batches:
            found["n_batches"] = int(batches.group(1))
        if chunks:
            found["n_parts"] = int(chunks.group(1))
        if found:
            return found

    batch_files = [p for p in folder.glob("batch_*.fasta")
                   if re.fullmatch(r"batch_\d+\.fasta", p.name)]
    if batch_files:
        parts = (list(folder.glob("batch_1_part*.fasta"))
                 or list(folder.glob("batch_1_part*.json")))
        return {"n_batches": len(batch_files),
                "n_parts": len(parts) or None}
    return {}


def _elapsed_from_status(status_file, folder):
    """`completed:<seconds>` in status.txt is where the run's own clock is."""
    path = Path(status_file) if status_file else folder / "status.txt"
    try:
        text = path.read_text().strip()
    except OSError:
        return None
    if text.startswith("completed:"):
        return _float(text.split(":", 1)[1])
    return None


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _float(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
