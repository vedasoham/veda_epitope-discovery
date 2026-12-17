"""IL4Pred 2.0 worker -- predicts IL-4 inducing peptides (human or mouse).

Deliberately simpler than its siblings in two ways.

No pandas shim. il4pred2.py and its bundled Pfeature use list.append only,
never the DataFrame.append that pandas 2.0 removed, so the wrapper script the
other Raghava workers need would add a failure mode and buy nothing. Verified
by running the tool bare on its own shipped fixture under veda-tools
(pandas 2.3.1): the predictions reproduce the shipped output.csv exactly for
all five peptides. A shim would also not have helped where it matters --
features are generated in a *separate* python3 process, which a monkey-patch in
this process could never reach. The il4pred_patch.py some installs still carry
in the tool directory is a leftover; nothing references it.

PATH, on the other hand, is load-bearing. See config.IL4PRED_PYTHON.
"""

import datetime
import os
import subprocess
import time
from pathlib import Path

from .. import config
from . import installed
from ..services import cancel


def log(msg, log_file=None):
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = f"[{timestamp}] {msg}"
    print(entry, flush=True)
    if log_file:
        with open(log_file, "a") as f:
            f.write(entry + "\n")


def _diagnose(stdout, stderr):
    """Turn IL4Pred's terse one-line errors into something actionable.

    The tool prints a single "ERROR: ..." to stderr and exits 1, so the raw
    text alone rarely says what to change.
    """
    blob = f"{stdout}\n{stderr}"

    if "Invalid sequence length" in blob:
        offending = [
            line.strip()
            for line in blob.splitlines()
            if "Invalid sequence length" in line
        ]
        return (
            f"input rejected: {offending[0] if offending else 'invalid sequence length'}"
            f" -- IL4Pred aborts the whole file on the first peptide outside"
            f" {config.IL4PRED_MIN_LEN}-{config.IL4PRED_MAX_LEN} aa rather than skipping it."
            " Filter the FASTA to that range before running."
        )
    if "Feature generation failed" in blob:
        return (
            "Pfeature could not generate features. The usual cause is the bare"
            " 'python3' it spawns resolving to 3.13+, where"
            " csv.writer(delimiter='\\n') raises 'bad delimiter value'."
            " Check that the veda-tools bin directory is on PATH."
        )
    if "incompatible dtype" in blob:
        return "a model will not unpickle on this scikit-learn build (veda-tools pin moved)"
    if "Invalid host/job combination" in blob:
        return "no model for that host/job pair"

    tail = [ln for ln in blob.splitlines() if ln.strip() and not ln.startswith("#")]
    return tail[-1].strip() if tail else "no output and no error message"


def run(fasta_path, output_dir, threshold=0.5, host=1, job=1, log_file=None,
        stop_file=None):
    """Run IL4Pred 2.0.

    host: 1 = human, 2 = mouse          (the tool's -s)
    job:  1 = main, 2 = alternate 1, 3 = alternate 2   (the tool's -j)
    """
    start_time = time.time()
    host_name = {1: "human", 2: "mouse"}.get(host, str(host))
    job_name = {1: "main", 2: "alternate 1", 3: "alternate 2"}.get(job, str(job))

    log("⏳ Job Started: IL4Pred 2.0", log_file)
    log(f"⚙️ Worker: Running IL4Pred (host {host}={host_name}, method {job}={job_name})...", log_file)

    fasta_path = Path(fasta_path).resolve()
    output_dir = Path(output_dir).resolve()
    output_csv = output_dir / "il4pred_results.csv"

    log(f"📄 Input File: {fasta_path}", log_file)
    log(f"📂 Output File: {output_csv}", log_file)

    output_dir.mkdir(parents=True, exist_ok=True)

    # Last run's CSV goes before this one starts, so the check at the end
    # cannot be satisfied by a leftover. See the other four workers: the
    # return code alone did not cover a tool that fails and exits 0.
    output_csv.unlink(missing_ok=True)

    # The check the other four did not have, now the one they all share.
    script = Path(config.IL4PRED_SCRIPT)
    interpreter = Path(config.IL4PRED_PYTHON)
    if not installed(lambda m: log(m, log_file),
                     interpreter=interpreter, script=script):
        return False

    cmd = [
        str(interpreter),
        script.name,
        "-i", str(fasta_path),
        "-o", str(output_csv),
        "-s", str(host),
        "-j", str(job),
        "-t", str(threshold),
        # -d 2 reports non-inducers too. The default (1) writes only the
        # positives, which would leave the UI unable to show a denominator and
        # make an all-negative run indistinguishable from a crash.
        "-d", "2",
    ]

    # il4pred2.py spawns a bare "python3" for feature generation, so the
    # interpreter's own bin/ has to come first on PATH. config.IL4PRED_PYTHON
    # explains what breaks otherwise; config.tool_env does the PATH prepend,
    # and the import isolation that keeps sklearn out of ~/.local.
    env = config.tool_env(interpreter)

    try:
        log(f"🚀 Executing: {' '.join(cmd)}", log_file)
        result = cancel.run(
            cmd,
            stop_file=stop_file,
            cwd=str(config.IL4PRED_DIR),
            env=env,
            capture_output=True,
            text=True,
        )

        # Stopped, rather than finished or failed. Said before anything is
        # read off `result`: a killed tool leaves a signal return code and
        # partial output, which would otherwise be reported as a failure.
        if result.cancelled:
            log("\U0001f6d1 IL4Pred stopped by user.", log_file)
            return False

        if result.stderr:
            log(f"⚠️ IL4Pred STDERR: {result.stderr[-500:]}", log_file)

        elapsed = time.time() - start_time

        # The tool writes nothing at all when it fails, so presence of the
        # CSV is the real test -- but check the return code too: a zero-row
        # file from a successful run is a legitimate (if empty) result. A
        # leftover cannot reach here; it was deleted before the run.
        if result.returncode != 0 or not output_csv.exists():
            log(f"❌ IL4Pred failed (exit {result.returncode}). Elapsed: {elapsed:.2f}s", log_file)
            log(f"   Reason: {_diagnose(result.stdout, result.stderr)}", log_file)
            log(f"STDOUT: {result.stdout[-1500:]}", log_file)
            return False

        rows = max(0, sum(1 for _ in open(output_csv, encoding="utf-8")) - 1)
        log(f"✅ IL4Pred finished: {rows} peptides scored. Saved to {output_csv}."
            f" Elapsed: {elapsed:.2f}s", log_file)
        return True

    except Exception as e:
        log(f"❌ Execution Error: {e}", log_file)
        return False
