"""DeepTMHMM worker -- runs the DTU/DeepTMHMM BioLib app in either mode.

One worker serves both modes because the only difference is pybiolib's
`machine` argument: the empty string runs the app on BioLib's hardware,
"local" runs the identical app image under the local Docker daemon. Both
produce the same three output files and the same predictions -- verified
byte-identical on the same input -- so everything downstream of the call is
shared.

What differs is the cost, measured on this project rather than assumed:

  cloud   147 B uploaded, ~1.4 KB downloaded per run, plus a BioLib queue
          wait of 3-8 minutes. Latency-bound, not bandwidth-bound. The
          sequences leave the machine.
  local   one-time 7.66 GB image pull (~10 min at ~106 Mbps here), then no
          per-run transfer at all. Compute is CPU-only and about 150x slower
          than cloud -- the cloud machine evidently has a GPU, though
          DeepTMHMM needs none: a local run was sampled 320 times with
          nvidia-smi and never once held a GPU compute process.

Invoked by backend.pipeline.run_deeptmhmm, never directly by the interface.
"""

import argparse
import sys
import os
import json
import re
import shutil
import subprocess
from pathlib import Path
import datetime
import time

def log(msg):
    print(f"[{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)

def parse_gff(content):
    """Parses TMRs.gff3 content."""
    proteins = {}
    
    lines = content.splitlines()
    for line in lines:
        line = line.strip()
        if not line: 
            continue
            
        # Parse Comments for Metadata
        if line.startswith("#"):
            # Extract ID and Length
            len_match = re.search(r"#\s+(\S+)\s+Length:\s+(\d+)", line)
            if len_match:
                pid = len_match.group(1)
                if pid not in proteins: proteins[pid] = {"id": pid, "gff_entries": []}
                proteins[pid]["length"] = int(len_match.group(2))
            
            # Extract ID and Predicted TMRs count
            tmr_match = re.search(r"#\s+(\S+)\s+Number of predicted TMRs:\s+(\d+)", line)
            if tmr_match:
                pid = tmr_match.group(1)
                if pid not in proteins: proteins[pid] = {"id": pid, "gff_entries": []}
                proteins[pid]["num_tmrs"] = int(tmr_match.group(2))
            continue
            
        if line.startswith("//"):
            continue

        # Parse Data Lines
        parts = line.split('\t')
        if len(parts) >= 4:
            # Assuming format: ID, Feature, Start, End, ...
            entry = {
                "feature": parts[1],
                "start": int(parts[2]),
                "end": int(parts[3])
            }
            if parts[0] in proteins:
                proteins[parts[0]]["gff_entries"].append(entry)
            else:
                proteins[parts[0]] = {"id": parts[0], "gff_entries": [entry]}
                
    return proteins

def parse_3line(content):
    """Parses predicted_topologies.3line content.

    DeepTMHMM labels each prediction by appending " | <class>" to the
    header it was given:

        >sp|SYN0001|OMPA_SYNTH | GLOB

    SPLIT ON THE LAST " | ", NOT THE FIRST "|". A UniProt header already
    has pipes in it, so splitting on the first one made the protein id
    "sp" and the topology class "SYN0001" -- for every protein in the
    file. These records go into a dict keyed by that id, so a run over
    twenty-five proteins came back with one, and the worker then deleted
    the .3line it had just read. " | " with its spaces is the separator
    DeepTMHMM writes and the one thing a FASTA id does not contain.
    """
    data = {}
    lines = content.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith(">"):
            header = line[1:].strip()
            if " | " in header:
                pid, _, pclass = header.rpartition(" | ")
                pid, pclass = pid.strip(), pclass.strip()
            else:
                # No class appended: the whole header is the id. Cutting
                # it at one of its own pipes would invent a protein.
                pid, pclass = header, "UNKNOWN"

            seq = lines[i + 1].strip() if i + 1 < len(lines) else ""
            topo = lines[i + 2].strip() if i + 2 < len(lines) else ""

            data[pid] = {
                "class": pclass,
                "sequence": seq,
                "topology": topo,
            }
            i += 3
        else:
            i += 1
    return data

def parse_md_summary(content):
    """Extracts the summary statistics from the markdown file."""
    summary = {"protein_types": {}, "region_types": {}}
    
    # Capture Protein types
    pt_section = re.search(r"Protein types:\n(.*?)\n\n", content, re.DOTALL)
    if pt_section:
        for match in re.finditer(r"(\w+\+?\w*):\s+(\d+)", pt_section.group(1)):
            summary["protein_types"][match.group(1)] = int(match.group(2))

    # Capture Region types
    rt_section = re.search(r"Region types:\n(.*?)(?:\n\n|\Z)", content, re.DOTALL)
    if rt_section:
         for match in re.finditer(r"(\w+):\s+(\d+)", rt_section.group(1)):
            summary["region_types"][match.group(1)] = int(match.group(2))
            
    return summary

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fasta", required=True)
    parser.add_argument("--outdir", required=True)
    parser.add_argument(
        "--machine", choices=["cloud", "local"], default="cloud",
        help="Where to run the prediction. 'cloud' uploads the FASTA to "
             "BioLib; 'local' runs the same app image under the local Docker "
             "daemon and uploads nothing."
    )
    args = parser.parse_args()

    local_mode = args.machine == "local"
    start_time = time.time()
    # Import BioLib (inside the isolated environment)
    log("Worker started.")
    try:
        # Patch for Python 3.7 compatibility
        if sys.version_info < (3, 8):
            import typing
            try:
                from typing_extensions import TypedDict
                if not hasattr(typing, "TypedDict"):
                    typing.TypedDict = TypedDict
            except ImportError:
                pass

        import biolib
        log("✅ BioLib imported successfully.")
    except ImportError:
        log("❌ Worker Error: 'biolib' not installed in this environment.")
        sys.exit(1)

    # Local mode runs the app image under Docker, so the daemon has to be
    # reachable before anything is loaded -- biolib's own failure here is a
    # bare connection error that names neither Docker nor the mode.
    if local_mode:
        if not shutil.which("docker"):
            log("❌ Local mode needs Docker, and no 'docker' binary is on PATH.")
            log("ℹ️  Install Docker, or re-run this step in cloud mode.")
            sys.exit(1)
        probe = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"],
                               capture_output=True, text=True)
        if probe.returncode != 0:
            log("❌ The Docker daemon is not reachable.")
            log(f"   docker info said: {probe.stderr.strip()[:300]}")
            log("ℹ️  Start Docker (or add your user to the 'docker' group),"
                " or re-run this step in cloud mode.")
            sys.exit(1)
        log(f"✅ Docker daemon reachable (server {probe.stdout.strip()}).")

    mode_name = "Local Docker Mode" if local_mode else "Cloud Mode"
    log(f"⚙️ Loading DeepTMHMM tool ({mode_name})...")
    try:
        # Load the tool
        tool = biolib.load('DTU/DeepTMHMM:1.0.24')
        
        log(f"⚙️ Processing {Path(args.fasta).name}...")

        if local_mode:
            log("🚀 Running DeepTMHMM locally. Nothing but app metadata leaves this machine.")
            log("ℹ️  First run on this machine pulls the app image, which is ~7.7 GB;"
                " later runs reuse it and need no download.")
            log("ℹ️  Local prediction is CPU-only and roughly 150x slower than cloud,"
                " so allow tens of minutes for a large FASTA.")
            log("ℹ️  Repeated \"Failed to create buffer network\" lines below are"
                " harmless: biolib logs them for a proxy it does not need in local mode.")
        else:
            log("🚀 Submitting job to BioLib Cloud. This may take time depending on queue status...")
            log("ℹ️  If this step hangs for >10 minutes, the BioLib cloud queue might be busy.")

        # --- THE CRITICAL FIX IS HERE ---
        # 1. We ONLY send the input file. 
        # 2. We do NOT send '--outdir'. The cloud tool will just write to its own default folder.
        # Use blocking=True to avoid 404 errors on output download (race condition).
        #
        # machine="" is pybiolib's own default and means "BioLib's hardware";
        # "local" runs the same image under the local Docker daemon.
        job = tool.cli(args=f"--fasta {args.fasta}",
                       machine="local" if local_mode else "",
                       blocking=True)

        log(f"🚀 Job finished (blocking mode).")

        # Check if the job crashed
        where = "Local" if local_mode else "Remote"
        if job.get_exit_code() != 0:
            log(f"🔍 DEBUG: {where} Job Exit Code: {job.get_exit_code()}")
            log(f"❌ Worker: {where} Job FAILED!")
            log("-" * 20 + f" {where.upper()} STDERR " + "-" * 20)
            print(job.get_stderr().decode(), flush=True)
            log("-" * 20 + f" {where.upper()} STDOUT " + "-" * 20)
            print(job.get_stdout().decode(), flush=True)
            log("-" * 50)
            sys.exit(1)
        else:
            log(f"✅ {where} Job Succeeded.")
            log("-" * 20 + f" {where.upper()} STDERR " + "-" * 20)
            print(job.get_stderr().decode(), flush=True)
            log("-" * 20 + f" {where.upper()} STDOUT " + "-" * 20)
            print(job.get_stdout().decode(), flush=True)
            log("-" * 50)

        # 3. Save Results
        # In cloud mode this downloads the outputs; in local mode it copies
        # them out of the container's result set. Same call either way.
        log(f"✅ Job finished. Saving results to {args.outdir}...")
        job.save_files(output_dir=args.outdir, overwrite=True)
        
        # 4. Parse to JSON and Cleanup
        try:
            outdir = Path(args.outdir)
            files_map = {
                "gff": outdir / "TMRs.gff3",
                "md": outdir / "deeptmhmm_results.md",
                "3line": outdir / "predicted_topologies.3line",
                "json": outdir / "result.json"
            }

            if all(f.exists() for k, f in files_map.items() if k != "json"):
                log("⚙️ Encoding results to JSON...")
                
                with open(files_map["3line"], 'r') as f:
                    three_line_data = parse_3line(f.read())
                with open(files_map["gff"], 'r') as f:
                    gff_data = parse_gff(f.read())
                with open(files_map["md"], 'r') as f:
                    summary_data = parse_md_summary(f.read())

                # Merge Data
                final_list = []
                for pid, info in three_line_data.items():
                    obj = info
                    obj['id'] = pid
                    if pid in gff_data:
                        obj['length'] = gff_data[pid].get('length', 0)
                        obj['num_tmrs'] = gff_data[pid].get('num_tmrs', 0)
                        obj['gff_entries'] = gff_data[pid].get('gff_entries', [])
                    final_list.append(obj)

                final_json = {
                    "summary": summary_data,
                    "proteins": final_list
                }

                with open(files_map["json"], 'w') as f:
                    json.dump(final_json, f, indent=2)
                log(f"✅ JSON saved to {files_map['json'].name}")

                # THE RAW FILES STAY. They used to be deleted here, the
                # moment result.json was written -- and result.json drops
                # the per-residue detail on purpose, so between them the
                # two decisions threw away the only copy. Step 13 names
                # them in its own description ("topology class per
                # protein; .gff3/.3line keep the detail"), which was a
                # promise about files this line had removed. They are a
                # few kilobytes.
                log("✅ Kept TMRs.gff3, predicted_topologies.3line and "
                    "deeptmhmm_results.md beside result.json.")
                
        except Exception as e:
            log(f"⚠️ Worker: Encoding/Cleanup failed: {e}")

        log("✅ Files saved successfully.")
        elapsed = time.time() - start_time
        log(f"⏱️ Elapsed Time: {elapsed:.2f} seconds")

    except Exception as e:
        e_str = str(e)
        if "compute_limit_exceeded" in e_str or "400 Error" in e_str:
            log("❌ BioLib Cloud Error: Server is busy (Compute Limit Exceeded).")
            log("ℹ️  This is a temporary BioLib issue. Please try again later,"
                " or switch this step to local mode, which does not queue.")
            sys.exit(1)
        if local_mode and ("no space left" in e_str.lower() or "disk" in e_str.lower()):
            log(f"❌ Local run failed, and the message mentions disk space: {e}")
            log("ℹ️  The DeepTMHMM app image needs ~7.7 GB in Docker's storage"
                " directory (plus room for Docker's own copy while it unpacks).")
            sys.exit(1)
        log(f"❌ Worker Exception: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
