import subprocess
import os
import sys
from pathlib import Path
from .. import config
from . import installed
from ..services import cancel
import datetime
import time

def log(msg, log_file=None):
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = f"[{timestamp}] {msg}"
    print(entry, flush=True)
    if log_file:
        with open(log_file, "a") as f:
            f.write(entry + "\n")

def run(fasta_path, output_dir, threshold=0.38, job=1, model=1, log_file=None,
        stop_file=None):
    start_time = time.time()
    log(f"⏳ Job Started: IL2Pred", log_file)
    log(f"⚙️ Worker: Running IL2Pred (Job {job}, Model {model})...", log_file)
    
    fasta_path = Path(fasta_path).resolve()
    output_dir = Path(output_dir).resolve()
    output_csv = output_dir / "il2pred_results.csv"
    
    log(f"📄 Input File: {fasta_path}", log_file)
    log(f"📂 Output File: {output_csv}", log_file)
    
    output_dir.mkdir(parents=True, exist_ok=True)

    # Last run's CSV goes before this one starts. The step folder is only
    # emptied when a run asks to Start Fresh, and the panel never does, so
    # without this the file that decides success below could be the answer
    # to an older question -- a crashed re-run would be reported as
    # complete and the step page would show the previous numbers.
    output_csv.unlink(missing_ok=True)

    if not installed(lambda m: log(m, log_file),
                     interpreter=config.IL2PRED_PYTHON,
                     tool=config.IL2PRED_DIR):
        return False

    # --- Create Patch Script for Pandas 2.0 Compatibility ---
    patch_script = config.IL2PRED_DIR / "il2pred_patch.py"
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

target_script = "il2pred.py"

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
    globs = globals().copy()
    globs.update({'__file__': target_script, '__name__': '__main__'})
    exec(code, globs)

except Exception as e:
    print(f"Wrapper Error: {e}")
    sys.exit(1)
"""
    try:
        with open(patch_script, "w") as f:
            f.write(patch_content)
    except Exception as e:
        log(f"⚠️ Warning: Could not write patch script: {e}", log_file)

    cmd = [
        # NOT TOOL_PYTHON: IL2Pred's models need scikit-learn >= 1.3, which
        # the AlgPred2/ToxinPred2 env cannot provide. See config.IL2PRED_PYTHON.
        config.IL2PRED_PYTHON,
        str(patch_script),
        "-i", str(fasta_path),
        "-o", str(output_csv),
        "-t", str(threshold),
        "-j", str(job),
        "-m", str(model),
        "-d", "2"
    ]

    try:
        log(f"🚀 Executing: {' '.join(cmd)}", log_file)
        result = cancel.run(
            cmd,
            stop_file=stop_file,
            cwd=str(config.IL2PRED_DIR), 
            capture_output=True,
            text=True,
            # Not the inherited environment: these models are pickled against
            # one scikit-learn and ~/.local can hold another. See
            # config.tool_env.
            env=config.tool_env(config.IL2PRED_PYTHON),
        )

        # Stopped, rather than finished or failed. Said before anything is
        # read off `result`: a killed tool leaves a signal return code and
        # partial output, which would otherwise be reported as a failure.
        if result.cancelled:
            log("\U0001f6d1 IL2Pred stopped by user.", log_file)
            return False

        if result.stderr:
            log(f"⚠️ IL2Pred STDERR: {result.stderr[-500:]}", log_file)
            
        elapsed = time.time() - start_time

        # Both halves matter. A non-zero exit is the tool saying it failed;
        # a missing CSV catches the run that fails and exits 0 anyway. The
        # CSV cannot be a leftover -- it was deleted before the run.
        if result.returncode != 0 or not output_csv.exists():
            log(f"❌ IL2Pred failed (exit {result.returncode}, "
                f"output {'written' if output_csv.exists() else 'missing'}). "
                f"Elapsed: {elapsed:.2f}s", log_file)
            log(f"STDOUT: {result.stdout}", log_file)
            return False

        log(f"✅ IL2Pred finished. Saved to {output_csv}. Elapsed: {elapsed:.2f}s", log_file)
        return True

    except Exception as e:
        log(f"❌ Execution Error: {e}", log_file)
        return False