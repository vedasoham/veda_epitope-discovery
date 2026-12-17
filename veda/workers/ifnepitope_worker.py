"""IFNEpitope2 worker -- predicts interferon-gamma inducing epitopes.

Runs the tool in a private working directory, which is the whole reason
this worker is longer than its siblings.

ifnepitope2.py resolves everything against its own cwd: `envfile`,
`model/human_et.pkl`, `./model.zip`, the uuid-named query FASTA it writes
-- and `RES_1_6_6.out`, the BLAST hit table, whose name is fixed. Run two
projects' step 12 at once in the shared install directory and both runs
write that one file: one is scored against the other's BLAST hits, and the
other crashes when `os.remove` finds it already gone. The job manager
cannot stop it, because its lock is keyed on (project_id, step_key) and
these are two different projects.

So each run gets its own directory of symlinks back into the install, and
writes its own envfile and wrapper there. Nothing is copied -- the models
and the BLAST database stay where they are -- and the directory goes when
the run ends.
"""

import subprocess
import os
import shutil
import sys
import tempfile
from pathlib import Path
import datetime
import time
from .. import config
from . import installed
from ..services import cancel

def run(fasta_path, output_dir, threshold=0.49, host=1, job=1, window=8,
        log_file=None, stop_file=None):
    def log(msg):
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry = f"[{timestamp}] {msg}"
        print(entry)
        if log_file:
            with open(log_file, "a") as f:
                f.write(entry + "\n")

    start_time = time.time()
    log(f"⏳ Job Started: IFNEpitope")
    log(f"⚙️ Worker: Running IFNEpitope (Host {host}, Job {job}) in ifnepitope2...")
    
    fasta_path = Path(fasta_path).resolve()
    output_dir = Path(output_dir).resolve()
    output_csv = output_dir / "ifnepitope_results.csv"
    install_dir = Path(config.IFNEPITOPE_DIR)

    log(f"📄 Input File: {fasta_path}")
    log(f"📂 Output File: {output_csv}")
    log(f"📝 Log File: {log_file}")

    # --- Create Patch Script for Pandas 2.0 Compatibility ---
    patch_content = """
import sys
import pandas as pd
import os

# Monkey-patch DataFrame.append, which pandas removed in 2.0.
#
# This has to reproduce pandas 1.5 semantics, not merely forward to concat():
# when `other` was a list that did not hold DataFrames, pandas wrapped it in
# DataFrame(other) first. Leaving that step out makes every
#     df.append(other_df.values.tolist())
# raise the TypeError "cannot concatenate object of type list; only Series and
# DataFrame objs are valid", which reads like a bug in the tool and is really a
# gap in this shim. IFNepitope2 began calling append that way upstream, and the
# failure reached two separate bug reports before it was traced back to here.
if not hasattr(pd.DataFrame, "append"):
    def append(self, other, ignore_index=False, verify_integrity=False, sort=False):
        from pandas import DataFrame, Index, Series, concat
        if isinstance(other, dict):
            if not ignore_index:
                raise TypeError("Can only append a dict if ignore_index=True")
            other = Series(other)
        if isinstance(other, Series):
            if other.name is None and not ignore_index:
                raise TypeError("Can only append a Series if ignore_index=True"
                                " or if the Series has a name")
            index = Index([other.name], name=self.index.name)
            other = other.to_frame().T.infer_objects().rename_axis(index.names)
        elif isinstance(other, (list, tuple)):
            if len(other) and not isinstance(other[0], DataFrame):
                other = DataFrame(other)
                if self.index.name is not None and not ignore_index:
                    other.index.name = self.index.name
        parts = [self, *other] if isinstance(other, (list, tuple)) else [self, other]
        return concat(parts, ignore_index=ignore_index,
                      verify_integrity=verify_integrity, sort=sort)
    pd.DataFrame.append = append

target_script = "ifnepitope2.py"

if not os.path.exists(target_script):
    print(f"Wrapper Error: {target_script} not found.")
    sys.exit(1)

try:
    # Read file with utf-8-sig to handle potential BOM
    with open(target_script, "r", encoding="utf-8-sig") as f:
        source = f.read()
    
    sys.argv[0] = target_script
    
    # Compile and execute manually to avoid runpy quirks
    code = compile(source, target_script, "exec")
    
    # Set up globals
    globs = globals().copy()
    globs.update({'__file__': target_script, '__name__': '__main__'})
    
    exec(code, globs)

except SyntaxError as e:
    print(f"Wrapper Error: invalid syntax ({target_script}, line {e.lineno})")
    try:
        with open(target_script, "r") as f:
            lines = f.readlines()
            if lines and "<html" in lines[0].lower():
                print("CRITICAL: File appears to be HTML (download error).")
            elif 0 < e.lineno <= len(lines):
                print(f"Offending line: {lines[e.lineno-1].strip()}")
    except: pass
    sys.exit(1)
except Exception as e:
    print(f"Wrapper Error: {e}")
    sys.exit(1)
"""
    output_dir.mkdir(parents=True, exist_ok=True)

    # Last run's CSV goes before this one starts. The step folder is only
    # emptied when a run asks to Start Fresh, and the panel never does, so
    # without this the file that decides success below could be the answer
    # to an older question -- a crashed re-run would be reported as
    # complete and the step page would show the previous numbers.
    output_csv.unlink(missing_ok=True)

    if not installed(log,
                     interpreter=config.IFNEPITOPE_PYTHON,
                     tool=install_dir):
        return False

    # --- this run's own working directory ---------------------------------
    # Symlinks, not copies: `model/` alone is tens of megabytes and the
    # BLAST database more, and the tool only ever reads them. `envfile`
    # and the wrapper are skipped because this run writes its own -- and
    # writing them here rather than into the install is the point.
    work_dir = Path(tempfile.mkdtemp(prefix="veda-ifnepitope-"))
    try:
        for entry in sorted(install_dir.iterdir()):
            if entry.name in ("envfile", "ifnepitope_patch.py"):
                continue
            try:
                (work_dir / entry.name).symlink_to(entry)
            except OSError as e:
                log(f"⚠️ Could not link {entry.name} into the run folder: {e}")

        # The tool reads these two positionally -- it drops every line
        # containing "#" and then insists on exactly two remaining -- so
        # the keys are labels for a human and the order is what counts.
        # BLASTDB is a directory, not a database prefix: the tool appends
        # "/human_db" or "/mouse_db" itself.
        #
        # blastp is looked for beside TOOL_PYTHON, not beside this tool's
        # own interpreter, and that is deliberate: IFNEpitope runs under
        # the veda-ifn environment, which has the pinned scikit-learn its
        # models were pickled against but no BLAST. veda-tools has blastp.
        blastp_path = Path(config.TOOL_PYTHON).parent / "blastp"
        (work_dir / "envfile").write_text(
            f"BLASTP:{blastp_path}\n"
            f"BLASTDB:{install_dir}/Database\n")

        patch_script = work_dir / "ifnepitope_patch.py"
        patch_script.write_text(patch_content)

        return _execute(log, work_dir, patch_script, fasta_path, output_csv,
                        threshold, host, job, window, stop_file, start_time)
    finally:
        # Scaffolding, not output. Left behind it would accumulate one
        # directory per run, and each one pins the install directory's
        # inodes through its symlinks.
        shutil.rmtree(work_dir, ignore_errors=True)


def _execute(log, work_dir, patch_script, fasta_path, output_csv,
             threshold, host, job, window, stop_file, start_time):
    """Start the tool in `work_dir` and decide whether it finished."""
    cmd = [
        str(config.IFNEPITOPE_PYTHON),
        str(patch_script),
        "-i", str(fasta_path),
        "-o", str(output_csv),
        "-t", str(threshold),
        "-s", str(host),   # 1: Human, 2: Mouse
        "-j", str(job),    # 1: Predict, 2: Design, 3: Scan
        "-w", str(window), # Window length (for scan)
        "-d", "2"          # Display: 2: All peptides
    ]

    try:
        log(f"🚀 Executing: {' '.join(cmd)}")
        result = cancel.run(
            cmd,
            stop_file=stop_file,
            cwd=str(work_dir),
            capture_output=True,
            text=True,
            # Not the inherited environment: these models are pickled against
            # one scikit-learn and ~/.local can hold another. See
            # config.tool_env.
            env=config.tool_env(config.IFNEPITOPE_PYTHON),
        )

        # Stopped, rather than finished or failed. Said before anything is
        # read off `result`: a killed tool leaves a signal return code and
        # partial output, which would otherwise be reported as a failure.
        if result.cancelled:
            log("\U0001f6d1 IFNEpitope stopped by user.")
            return False

        if result.stderr:
            log(f"⚠️ IFNEpitope STDERR: {result.stderr[-500:]}")
            
        elapsed = time.time() - start_time

        # Both halves matter. A non-zero exit is the tool saying it failed;
        # a missing CSV catches the run that fails and exits 0 anyway. The
        # CSV cannot be a leftover -- it was deleted before the run.
        if result.returncode != 0 or not output_csv.exists():
            log(f"❌ IFNEpitope failed (exit {result.returncode}, "
                f"output {'written' if output_csv.exists() else 'missing'}). "
                f"Elapsed: {elapsed:.2f}s")
            log(f"STDOUT: {result.stdout}")
            return False

        log(f"✅ IFNEpitope finished. Saved to {output_csv}. Elapsed: {elapsed:.2f}s")
        return True

    except Exception as e:
        log(f"❌ Execution Error: {e}")
        return False