"""Step 1, as one job: take an input file and write the files step 2 reads.

WHAT CHANGED, AND WHY IT HAD TO
-------------------------------
In the Streamlit app this was not a job at all. It was a page that advanced
one batch of UniProt accessions per full rerun, keeping the partial results
in `st.session_state` between them. That had three consequences:

* **It was slow in a way that had nothing to do with the network.** Each
  batch cost a complete page re-render.
* **It could not be cancelled, only abandoned.** Pressing Stop set a flag
  that the next rerun read, and the in-flight batch finished regardless.
* **The partial state lived in a browser session.** Closing the tab lost
  everything fetched so far, with nothing on disk to resume from.

Here it is one call, in a thread, reporting progress through the same
callback every other step uses and watching the same stop file. `proteins.py`
needed no change for this: `fetch_sequences_batch` already took a
`progress_callback`, and already stopped when that callback returned the
string "cancel". That is the whole adapter.

WHAT DID NOT CHANGE
-------------------
The outputs, exactly: `master_proteins.fasta` and `peptide.fasta` in the
project folder, written in the same format, plus the same keys in
`project_config.json`. A project produced here opens in the Streamlit app
and vice versa. The retry policy on UniProt is `proteins.py`'s and is left
alone -- it exists because a bare loop over 635 accessions earned HTTP 429
on 489 of them and then quietly ran the pipeline on 22% of the input.
"""

import json
from pathlib import Path

import pandas as pd

from .. import config, proteins, veda_log
from . import cancel, fasta

MODES = ("fragpipe", "fasta")

#: What each mode accepts. FragPipe exports arrive as any of three things
#: depending on how the user saved them.
SUFFIXES = {
    "fragpipe": (".tsv", ".xlsx", ".csv"),
    "fasta": (".fasta", ".fa", ".faa"),
}

#: The file every later step reads.
PEPTIDE_FASTA = "peptide.fasta"
MASTER_FASTA = "master_proteins.fasta"


def _log(log_file, message):
    """One line to the step's log. Also the progress channel for a client."""
    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        with open(log_file, "a") as handle:
            handle.write(message.rstrip() + "\n")


def detect_mode(path):
    """Which mode a file is for, or None if it is neither."""
    suffix = Path(path).suffix.lower()
    for mode, allowed in SUFFIXES.items():
        if suffix in allowed:
            return mode
    return None


def accepted_suffixes():
    return tuple(s for group in SUFFIXES.values() for s in group)


def candidates(project_dir):
    """Files in the project folder step 1 could take as input.

    The second input route, and not a redundant one: the file is often
    already where the project lives, and a browser cannot choose where its
    own file dialog opens. That is the browser's rule, not something an app
    can set.
    """
    project_dir = Path(project_dir)
    if not project_dir.is_dir():
        return []
    allowed = accepted_suffixes()
    found = [p for p in sorted(project_dir.iterdir())
             if p.is_file() and p.suffix.lower() in allowed
             and p.name not in (PEPTIDE_FASTA, MASTER_FASTA)]
    return [p.name for p in found]


def column_rules():
    """What a FragPipe export has to contain, for a client to show.

    Straight through from `proteins`, which owns the rule. Here because
    this is the module the step 1 endpoints talk to, and a router reaching
    past its service into `proteins` for one call would be the start of
    two ways to ask the same question.
    """
    return proteins.fragpipe_column_rules()


def species_choices():
    """The species keywords step 1 offers, as (value, label)."""
    return [(code, label)
            for label, code in config.PipelineSettings.SPECIES_MAP.items()]


def probe(path, keywords=()):
    """Look at a file and say what it is. Writes nothing.

    This is what fills the panel before anything runs: how many rows, which
    species are actually in the file, and whether the columns a FragPipe
    export needs are there. Returning the validator's own messages rather
    than a boolean matters -- "no Protein ID column" and "no peptides above
    the cutoff" are both "invalid" and need different actions.
    """
    path = Path(path)
    mode = detect_mode(path)
    out = {"path": str(path), "name": path.name, "mode": mode,
           "ok": False, "messages": [], "species": [], "counts": {}}
    if mode is None:
        out["messages"] = [
            f"{path.name} is neither a FragPipe export "
            f"({', '.join(SUFFIXES['fragpipe'])}) nor a FASTA "
            f"({', '.join(SUFFIXES['fasta'])})."]
        return out
    if not path.exists():
        out["messages"] = [f"{path.name} is not there."]
        return out

    if mode == "fasta":
        frame = fasta.parse_content(path.read_bytes())
        out.update(ok=not frame.empty, counts={"sequences": len(frame)},
                   messages=[f"{len(frame)} sequences."] if len(frame)
                            else ["No sequences in this file."])
        return out

    try:
        raw = proteins.load_raw_dataframe(path)
    except Exception as exc:                     # noqa: BLE001 - reported
        out["messages"] = [f"Could not read {path.name}: {exc}"]
        return out

    ok, messages = proteins.validate_fragpipe_file(raw)
    out["ok"] = bool(ok)
    out["messages"] = [_plain(m) for m in messages]
    out["counts"] = {"rows": len(raw)}
    if not ok:
        return out

    # Asked for even with no keywords, because this is also where the
    # species tags come from. `found_species_tags` is every tag actually in
    # the file -- including ones VEDA does not offer, which is the useful
    # part: a user whose export is all TRYPA needs to be told that, not
    # shown an empty list of the five species VEDA knows.
    #
    # Calling the real filter rather than scanning the columns here is
    # deliberate. The scan is a regex over whichever columns look like
    # metadata, and a second copy of it would drift from the first.
    frame, logs, stats = proteins.load_and_filter_fragpipe(path, list(keywords))
    out["messages"] += [_plain(m) for m in logs]
    out["species"] = [{"code": tag, "label": _species_label(tag)}
                      for tag in stats.get("found_species_tags", [])]
    if frame is not None and not frame.empty:
        out["counts"] = {"rows": len(raw),
                         "proteins": int(stats.get("n_proteins") or len(frame)),
                         "peptides": int(stats.get("n_peptides") or 0)}
    elif keywords:
        # The filter emptied it. Still ok=True: the file is fine, the
        # keyword choice is what produced nothing, and those need different
        # things said about them.
        out["counts"] = {"rows": len(raw), "proteins": 0, "peptides": 0}
    return out


#: The five species with a friendly name. Everything else keeps its tag.
_LABELS = {code: label
           for label, code in config.PipelineSettings.SPECIES_MAP.items()}


def _species_label(tag):
    return _LABELS.get(tag, tag)


def _plain(message):
    """The validator's message without its emoji marker.

    `proteins.load_and_filter_fragpipe` marks a message with a tick or a
    cross to say which it is. A client gets the words and decides how to
    draw them; it should not have to look for a character.
    """
    text = str(message)
    for marker in ("❌", "✅", "⚠️", "\U0001f310", "⚠"):
        text = text.replace(marker, "")
    return text.strip()


def run(source_file, output_dir, *, mode=None, keywords=(),
        log_file=None, stop_file=None, progress_callback=None):
    """Produce this project's peptide.fasta and master_proteins.fasta.

    Returns True on success, False on a refusal or a cancellation -- the
    contract every other step's runner speaks, so the job manager needs no
    special case for this one.
    """
    source_file = Path(source_file)
    project_dir = Path(output_dir)
    mode = mode or detect_mode(source_file)
    if mode not in MODES:
        _log(log_file, f"ERROR: {source_file.name} is not a file step 1 takes.")
        return False
    if not source_file.exists():
        _log(log_file, f"ERROR: {source_file} is not there.")
        return False

    project_dir.mkdir(parents=True, exist_ok=True)
    _log(log_file, f"Step 1 starting on {source_file.name} ({mode} mode).")

    if mode == "fasta":
        return _run_fasta(source_file, project_dir, log_file)
    return _run_fragpipe(source_file, project_dir, list(keywords), log_file,
                         stop_file, progress_callback)


def _run_fasta(source_file, project_dir, log_file):
    """A protein FASTA needs no fetching: it already has the sequences."""
    raw = source_file.read_bytes()
    frame = fasta.parse_content(raw)
    if frame.empty:
        _log(log_file, "ERROR: no sequences in the input.")
        return False

    # A byte copy, as the Streamlit app wrote it. Re-serialising would
    # rewrap the lines and change the file for no reason.
    (project_dir / PEPTIDE_FASTA).write_bytes(raw)
    _write_master(frame, project_dir)
    _log(log_file, f"Wrote {len(frame)} sequences to {PEPTIDE_FASTA} "
                   f"and {MASTER_FASTA}.")

    _save_config(project_dir, {
        "uploaded_filename": source_file.name,
        "input_type": "fasta",
        "selected_organisms_keywords": [],
        "found_species_in_input": ["FASTA (Unknown)"],
        "validation_status": "success",
        "validation_logs": ["FASTA processed successfully."],
    })
    config.update_project_metadata(
        project_dir, "upload_and_filter",
        inputs={"filename": source_file.name},
        outputs={"n_sequences": len(frame)},
        parameters={"type": "fasta"})
    return True


def _run_fragpipe(source_file, project_dir, keywords, log_file, stop_file,
                  progress_callback):
    frame, logs, stats = proteins.load_and_filter_fragpipe(
        source_file, keywords, log_file_path=log_file)
    for message in logs:
        _log(log_file, _plain(message))
    if frame is None or frame.empty:
        _log(log_file, "ERROR: nothing survived the species filter.")
        return False
    if "UniProtID" not in frame.columns:
        _log(log_file, "ERROR: no UniProtID column after filtering.")
        return False

    total = frame["UniProtID"].nunique()
    _log(log_file, f"Fetching {total} sequences from UniProt.")

    # How far the fetch has got, so the throttling hook below can report
    # from inside a request, where the loop counter is not reachable.
    done = {"count": 0}

    def on_each(count, speed_kbs, uid):
        """proteins.py's callback. Returning "cancel" ends the fetch.

        This is the whole of the cancellation story: the loop checks this
        return value between accessions, so Stop takes effect within one
        request instead of at the end of a batch.
        """
        if cancel.stopped(stop_file):
            return "cancel"
        done["count"] = count
        if progress_callback:
            progress_callback("running", count, total, 1,
                              {"current_id": uid,
                               "speed_kbs": round(float(speed_kbs), 2)})
        return None

    def on_wait(uid, status, delay, attempt):
        """UniProt is throttling and urllib3 is about to sleep.

        The count does not move here, and that is the point: without this
        the bar freezes mid-fetch for as long as the backoff lasts, which
        is minutes at the top of the retry chain and reads as a hang. The
        count stays honest; the detail says why it is not moving.
        """
        if progress_callback:
            progress_callback("running", done["count"], total, 1,
                              {"current_id": uid,
                               "waiting_s": round(float(delay), 1),
                               "waiting_attempt": attempt,
                               "waiting_reason": (f"HTTP {status}" if status
                                                  else "no response")})

    fetched, fetch_logs, was_cancelled, failed = proteins.fetch_sequences_batch(
        frame, log_file_path=log_file, progress_callback=on_each,
        wait_callback=on_wait)
    for message in fetch_logs:
        _log(log_file, _plain(message))

    if was_cancelled:
        _log(log_file, "Stopped before the fetch finished. Nothing written.")
        return False
    if fetched is None or fetched.empty:
        # Said in full, because the cause is almost always this one and the
        # user cannot guess it from "0 sequences".
        _log(log_file,
             "ERROR: no sequences came back. The protein identifiers are "
             "probably not UniProt accessions -- a custom genome's IDs look "
             "like this. Use the Protein FASTA route instead.")
        return False

    if failed:
        _log(log_file, f"{len(failed)} identifiers could not be fetched: "
                       + ", ".join(failed[:20])
                       + (" ..." if len(failed) > 20 else ""))
        veda_log.warn("data", "uniprot_failed", count=len(failed),
                      sample=failed[:20])

    if progress_callback:
        progress_callback("finalizing", total, total, None, None)

    _write_master(fetched, project_dir)
    ok, message = proteins.generate_peptide_fasta(
        source_file, project_dir / PEPTIDE_FASTA, keywords)
    _log(log_file, _plain(message))
    if not ok:
        return False

    sequences = dict(zip(fetched["UniProtID"], fetched["Sequence"]))
    extra = {"uploaded_filename": source_file.name,
             "input_type": "fragpipe",
             "selected_organisms_keywords": keywords,
             "fetched_sequences": sequences,
             "validation_status": "success"}
    if "Initial_Peptides" in fetched.columns:
        extra["initial_peptides"] = {
            str(k): v for k, v in
            zip(fetched["UniProtID"], fetched["Initial_Peptides"])}
    _save_config(project_dir, extra)

    config.update_project_metadata(
        project_dir, "upload_and_filter",
        inputs={"filename": source_file.name},
        outputs={"n_peptides": stats.get("n_peptides"),
                 "n_proteins": len(fetched),
                 "n_failed": len(failed)},
        parameters={"species_keywords": keywords})
    _log(log_file, f"Step 1 finished: {len(fetched)} proteins with sequences.")
    return True


def _write_master(frame, project_dir):
    """master_proteins.fasta, in the format every later step expects."""
    target = Path(project_dir) / MASTER_FASTA
    with open(target, "w") as handle:
        for uid, sequence in zip(frame["UniProtID"], frame["Sequence"]):
            if pd.isna(sequence):
                continue
            handle.write(f">{uid}\n{sequence}\n")
    return target


def _save_config(project_dir, values):
    """Merge into project_config.json rather than replacing it.

    The Streamlit FASTA path wrote a whole new file here, which discarded
    whatever a previous FragPipe run had put there. Merging is what a user
    switching input routes mid-project would expect.
    """
    path = Path(project_dir) / "project_config.json"
    try:
        current = json.loads(path.read_text())
        if not isinstance(current, dict):
            current = {}
    except (OSError, json.JSONDecodeError):
        current = {}
    current.update(values)
    path.write_text(json.dumps(current, indent=4, default=str))
    return path
