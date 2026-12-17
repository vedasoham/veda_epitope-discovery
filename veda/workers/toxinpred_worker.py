import subprocess
import os
import sys
from pathlib import Path
from .. import config
from . import installed
from ..services import cancel
import datetime
import time

def run(fasta_path, output_dir, threshold=0.6, model=1, log_file=None,
        stop_file=None):
    def log(msg):
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry = f"[{timestamp}] {msg}"
        print(entry)
        if log_file:
            with open(log_file, "a") as f:
                f.write(entry + "\n")

    start_time = time.time()
    log(f"⏳ Job Started: ToxinPred 2.0")
    log(f"⚙️ Worker: Running ToxinPred 2.0 (Model {model}) in toxinpred2...")
    
    fasta_path = Path(fasta_path).resolve()
    output_dir = Path(output_dir).resolve()
    output_csv = output_dir / "toxinpred_results.csv"
    
    log(f"📄 Input File: {fasta_path}")
    log(f"📂 Output File: {output_csv}")
    log(f"📝 Log File: {log_file}")
    
    # --- Update envfile dynamically ---
    # The tool requires an 'envfile' in its directory with absolute paths.
    envfile_path = config.TOXINPRED_DIR / "envfile"
    blastp_path = Path(config.TOOL_PYTHON).parent / "blastp"
    
    # Based on directory listing:
    # Database/data.* -> BLASTDB:.../Database/data
    # progs/MERCI_motif_locator.pl -> MERCI:...
    # Database/pos_motif.txt -> MOTIFS:...
    
    env_content = f"BLASTP:{blastp_path}\n" \
                  f"BLASTDB:{config.TOXINPRED_DIR}/Database/data\n" \
                  f"MERCI:{config.TOXINPRED_DIR}/progs/MERCI_motif_locator.pl\n" \
                  f"MOTIFS:{config.TOXINPRED_DIR}/Database/pos_motif.txt\n"
    try:
        with open(envfile_path, "w") as f:
            f.write(env_content)
    except Exception as e:
        log(f"⚠️  Warning: Could not write envfile: {e}")

    # --- Create Patch Script for Pandas 2.0 Compatibility ---
    # ToxinPred2 uses .append() which was removed in Pandas 2.0.
    # We create a wrapper that monkey-patches it back before running the tool.
    patch_script = config.TOXINPRED_DIR / "toxinpred_patch.py"
    patch_content = """
import sys
import pandas as pd
import runpy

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

# Run the actual tool
try:
    runpy.run_path("toxinpred2.py", run_name="__main__")
except Exception as e:
    print(f"Wrapper Error: {e}")
    sys.exit(1)
"""
    try:
        with open(patch_script, "w") as f:
            f.write(patch_content)
    except Exception as e:
        log(f"⚠️ Warning: Could not write patch script: {e}")

    output_dir.mkdir(parents=True, exist_ok=True)

    # Last run's CSV goes before this one starts. The step folder is only
    # emptied when a run asks to Start Fresh, and the panel never does, so
    # without this the file that decides success below could be the answer
    # to an older question -- a crashed re-run would be reported as
    # complete and the step page would show the previous numbers.
    output_csv.unlink(missing_ok=True)

    # The directory, not the script: this worker writes a pandas-2
    # wrapper into it and runs that, so the wrapper's absence would be
    # its own doing rather than a missing install.
    if not installed(log,
                     interpreter=config.TOOL_PYTHON,
                     tool=config.TOXINPRED_DIR):
        return False

    cmd = [
        config.TOOL_PYTHON,
        str(patch_script), # Run the patch wrapper instead of the original script
        "-i", str(fasta_path),
        "-o", str(output_csv),
        "-t", str(threshold),
        "-m", str(model),
        "-d", "2" # Display 2: All peptides (useful for pipelines to see negatives too)
    ]

    try:
        # We must run inside the directory so it finds 'RF_model'
        log(f"🚀 Executing: {' '.join(cmd)}")
        result = cancel.run(
            cmd,
            stop_file=stop_file,
            cwd=str(config.TOXINPRED_DIR), 
            capture_output=True,
            text=True,
            # Not the inherited environment: these models are pickled against
            # one scikit-learn and ~/.local can hold another. See
            # config.tool_env.
            env=config.tool_env(config.TOOL_PYTHON),
        )

        # Stopped, rather than finished or failed. Said before anything is
        # read off `result`: a killed tool leaves a signal return code and
        # partial output, which would otherwise be reported as a failure.
        if result.cancelled:
            log("\U0001f6d1 ToxinPred stopped by user.")
            return False

        if result.stderr:
            # Print only last 500 chars to avoid clutter
            log(f"⚠️ ToxinPred STDERR: {result.stderr[-500:]}")
            
        elapsed = time.time() - start_time

        # Both halves matter. A non-zero exit is the tool saying it failed;
        # a missing CSV catches the run that fails and exits 0 anyway. The
        # CSV cannot be a leftover -- it was deleted before the run.
        if result.returncode != 0 or not output_csv.exists():
            log(f"❌ ToxinPred failed (exit {result.returncode}, "
                f"output {'written' if output_csv.exists() else 'missing'}). "
                f"Elapsed: {elapsed:.2f}s")
            log(f"STDOUT: {result.stdout}")
            return False

        log(f"✅ ToxinPred finished. Saved to {output_csv}. Elapsed: {elapsed:.2f}s")
        return True

    except Exception as e:
        log(f"❌ Execution Error: {e}")
        return False