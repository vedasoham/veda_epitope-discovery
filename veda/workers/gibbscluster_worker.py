import subprocess
import os
from pathlib import Path
import datetime
import time
import shutil
from .. import config
from ..services import cancel
from ..seq2logo_runner import run_seq2logo


def _clear_previous_output(output_dir, keep=(), keep_paths=()):
    """Delete what the last run left, and nothing else.

    `keep` is matched on name at the top level, `keep_paths` on the resolved
    path anywhere. Both exist because two different things must survive: the
    job manager's own bookkeeping, which it is still writing, and the input
    file, which for several steps the registry filters into this very
    folder before the runner is called.
    """
    output_dir = Path(output_dir)
    if not output_dir.exists():
        return
    keep = {name for name in keep if name}
    keep_paths = {Path(p).resolve() for p in keep_paths}
    for entry in output_dir.iterdir():
        if entry.name in keep or entry.resolve() in keep_paths:
            continue
        if entry.is_dir():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            entry.unlink(missing_ok=True)


def run(peptide_file, output_dir, clusters, motif_len, stop_file=None,
        log_file=None, progress_callback=None):
    """Cluster the peptides, then draw a logo per cluster.

    `progress_callback` is the job manager's, and every runner has to take
    it: the manager passes it positionally-by-name to whatever the registry
    names, so a runner without it raises TypeError before the tool is
    reached and the step cannot start at all. This one has two phases worth
    reporting -- the Perl clustering, then Seq2Logo -- because together they
    are minutes and a panel with no progress at all looks hung.
    """
    def say(phase):
        if progress_callback:
            progress_callback(phase, None, None, None)

    # --- Cleanup and Setup ---
    output_dir = Path(output_dir).resolve()
    # Everything this step wrote last time goes, but not the files the job
    # manager owns: `status.txt` is how a client knows a run is going, and
    # the input the registry prepared may itself be in here. Deleting the
    # whole folder, which is what this did, took both -- so a re-run raced
    # its own status file, and a step whose input is filtered into its
    # folder deleted the file it was about to read.
    _clear_previous_output(output_dir, keep={Path(log_file).name
                                             if log_file else None,
                                             "status.txt", "STOP"},
                           keep_paths={Path(peptide_file).resolve()})
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Re-initialize log file after cleanup
    if log_file:
        log_file = Path(log_file)
        log_file.touch()

    def log(msg):
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry = f"[{timestamp}] {msg}"
        print(entry)
        if log_file:
            # Use line buffering to ensure logs are written immediately
            with open(log_file, "a", buffering=1) as f:
                f.write(entry + "\n")

    start_time = time.time()
    log(f"⏳ Job Started: GibbsCluster")
    log(f"⚙️ Worker: Running GibbsCluster (Clusters: {clusters}, Length: {motif_len})...")
    
    peptide_file = Path(peptide_file).resolve()
    
    log(f"📄 Input File: {peptide_file}")
    log(f"📂 Output Directory: {output_dir}")
    if log_file: log(f"📝 Log File: {log_file}")

    cmd = [
        "perl",
        str(config.GIBBSCLUSTER_SCRIPT),
        "-f", str(peptide_file),
        "-g", f"1-{clusters}",
        "-l", str(motif_len),
        "-R", str(output_dir),
        "-k", "4", # Number of seeds
        "-T"  # Trash removal
    ]

    # Prepare Environment
    # The tool requires the 'GIBBS' environment variable to find its
    # libraries; config.tool_env takes PERL5LIB away, which is what keeps
    # this Perl script on the system perl's own modules.
    env = config.tool_env(GIBBS=str(config.GIBBSCLUSTER_DIR))

    try:
        say("clustering")
        log(f"🚀 Executing: {' '.join(cmd)}")
        # Streamed through services.cancel so that stopping signals the whole
        # process group. GibbsCluster is a Perl script that forks the real
        # work; terminating only the process we spawned, which is what this
        # did before, left that work running and the machine busy.
        with open(log_file, "a", buffering=1) as f:
            retcode, cancelled = cancel.stream(
                cmd, lambda line: f.write(line + "\n"),
                stop_file=stop_file, env=env,
                encoding='utf-8', errors='replace')

        if cancelled:
            log("🛑 Stop signal received. GibbsCluster was terminated.")
            return False

        elapsed = time.time() - start_time
        
        if retcode == 0 and any(output_dir.rglob("*.ds.out")):
            log(f"✅ GibbsCluster finished. Output in {output_dir}. Elapsed: {elapsed:.2f}s")
            
            # Auto-run Seq2Logo integration
            say("drawing logos")
            log(f"\n🧬 Starting Seq2Logo integration...")
            seq2logo_result = run_seq2logo(str(output_dir), output_subdir="logos")
            
            if seq2logo_result.get("success"):
                log(f"✅ Seq2Logo completed successfully!")
                log(f"   Generated {seq2logo_result.get('total', 0)} logos")
                log(f"   Saved to: {seq2logo_result.get('output_dir')}")
            else:
                log(f"⚠️  Seq2Logo encountered issues: {seq2logo_result.get('error')}")
            
            return True
        else:
            log(f"❌ GibbsCluster Failed (Exit Code {retcode}). Check logs for details. Elapsed: {elapsed:.2f}s")
            return False

    except Exception as e:
        log(f"❌ Execution Error: {e}")
        return False