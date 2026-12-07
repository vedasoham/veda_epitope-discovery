from pathlib import Path
from typing import List, Optional
import subprocess
import shutil
import os
import time
import json
from Bio import SeqIO
import shlex
import datetime
from . import config
from . import veda_log

from .workers import netmhc_worker, gibbs_worker, vaxign_worker, algpred_worker, toxinpred_worker, il2pred_worker, il4pred_worker, ifnepitope_worker
from .services import cancel
from . import parsers

# NOTE: These are placeholder functions. You will replace the logic inside them
# with your actual tool execution code (e.g., using subprocess.run).

def _log(file_path: Path, message: str):
    """Writes a timestamped message to a log file."""
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_entry = f"[{timestamp}] {message}\n"
    print(message)  # Also print to stdout
    if file_path:
        with open(file_path, "a") as f:
            f.write(log_entry)

def clean_fasta_by_length(input_path: Path, output_path: Path, min_length: int = 8) -> int:
    """
    Filters sequences in a FASTA file by length.
    Returns the number of sequences kept.
    """
    kept_count = 0
    try:
        with open(input_path, 'r') as f_in, open(output_path, 'w') as f_out:
            header = None
            seq = []
            
            def process_entry(h, s):
                nonlocal kept_count
                s_str = "".join(s).strip()
                if len(s_str) >= min_length:
                    f_out.write(f">{h}\n{s_str}\n")
                    kept_count += 1
            for line in f_in:
                line = line.strip()
                if not line: continue
                if line.startswith(">"):
                    if header: process_entry(header, seq)
                    header = line[1:]
                    seq = []
                else: seq.append(line)
            if header: process_entry(header, seq)
        return kept_count
    except Exception as e:
        print(f"Error cleaning FASTA: {e}")
        return 0

def prepare_mhc_pep_file(input_path: Path, output_path: Path, max_length: int, min_length: int = 7) -> int:
    """
    Reads a FASTA file and generates a PEPTIDE file format for NetMHC tools.
    - If sequence length <= max_length: keeps as is.
    - If sequence length > max_length: splits into sliding windows of max_length.
    Format: <Peptide Sequence> \t <Protein ID>
    """
    kept_count = 0
    try:
        with open(input_path, 'r') as f_in, open(output_path, 'w') as f_out:
            header = None
            seq = []
            
            def process_entry(h, s):
                nonlocal kept_count
                s_str = "".join(s).strip().replace("*", "").upper()
                L = len(s_str)
                if L < min_length: return
                
                if L <= max_length:
                    f_out.write(f"{s_str}\t{h}\n")
                    kept_count += 1
                else:
                    for i in range(L - max_length + 1):
                        window = s_str[i:i + max_length]
                        f_out.write(f"{window}\t{h}\n")
                        kept_count += 1

            for line in f_in:
                line = line.strip()
                if not line: continue
                if line.startswith(">"):
                    if header: process_entry(header, seq)
                    header = line[1:].split()[0]  # Use first word as ID to prevent parsing errors
                    seq = []
                else: seq.append(line)
            if header: process_entry(header, seq)
        return kept_count
    except Exception as e:
        print(f"Error preparing peptide file: {e}")
        return 0

def process_fragpipe_and_fetch_fasta(
    uploaded_file: Path, species_keyword: str
) -> bool:
    print(f"BACKEND: Processing {uploaded_file.name} for species '{species_keyword}'")
    # TODO: Implement FragPipe filtering and UniProt FASTA fetching logic
    return True

# Wall-clock ceilings per mode. Cloud is bounded by BioLib's queue plus a
# GPU-backed prediction; local is CPU-only and about 150x slower on compute,
# and a first local run also has to pull a 7.7 GB image, so it gets much
# longer before being called hung.
_TMHMM_TIMEOUTS = {"cloud": 7200, "local": 28800}


def run_deeptmhmm(fasta_file: Path, stop_file: Path = None, timeout: int = None,
                  machine: str = "cloud") -> bool:
    """Predict transmembrane topology with DeepTMHMM.

    machine="cloud" (the default) runs the prediction on BioLib's hardware,
    which *uploads the sequences in fasta_file to BioLib's servers*.
    machine="local" runs the same app image under the local Docker daemon and
    uploads nothing but app metadata. Both return the same predictions --
    verified byte-identical on the same input -- and both write the same files.
    The caller is responsible for having told the user which one applies before
    cloud mode sends anything; the UI step asks for consent.

    Either way the prediction runs in a subprocess under config.TMHMM_PYTHON
    rather than in this process, for two reasons. biolib belongs to the
    veda-tmhmm environment, not to the UI environment this module is imported
    into; and the worker that subprocess runs (config.TMHMM_WORKER_SCRIPT)
    carries the fixes for collecting the results -- it sends no --outdir to the
    app's CLI and waits with blocking=True, which is what stopped the 404s that
    the in-process implementation this replaced used to hit.

    Results land in <fasta_file's directory>/deeptmhmm, with the merged
    topology in result.json.

    Passing stop_file makes the run abandonable: if that path appears, the
    subprocess (and its process group) is terminated and this returns False.
    Note that in cloud mode this abandons the local waiter, not the remote
    job, which BioLib goes on running to completion.
    """
    if machine not in _TMHMM_TIMEOUTS:
        raise ValueError(f"machine must be 'cloud' or 'local', not {machine!r}")
    if timeout is None:
        timeout = _TMHMM_TIMEOUTS[machine]
    output_dir = fasta_file.parent / "deeptmhmm"
    output_dir.mkdir(parents=True, exist_ok=True)
    log_file = output_dir / "deeptmhmm.log"
    start_time = time.time()

    where = "local Docker" if machine == "local" else "BioLib cloud"
    _log(log_file, f"BACKEND: Starting DeepTMHMM ({where}) for {fasta_file.name}")

    worker = Path(config.TMHMM_WORKER_SCRIPT)
    if not worker.exists():
        _log(log_file, f"ERROR: worker script missing: {worker}")
        return False

    interpreter = Path(config.TMHMM_PYTHON)
    if not interpreter.exists():
        _log(log_file, f"ERROR: the veda-tmhmm interpreter is missing: {interpreter}")
        _log(log_file, "       Run ./install.sh --only envs to create it.")
        return False

    try:
        n_records = sum(1 for _ in SeqIO.parse(fasta_file, "fasta"))
    except Exception as e:
        _log(log_file, f"ERROR: could not parse {fasta_file}: {e}")
        return False

    if n_records == 0:
        _log(log_file, "ERROR: no sequences in the input file; nothing to submit.")
        return False

    # Recorded as a data event, not merely as a step start. Cloud mode is
    # the only path in the whole pipeline that sends sequence data off this
    # machine, and `veda_log.data_event` exists so that "what left here, and
    # when" is answerable from one file. The local branch is logged too, so
    # the absence of a cloud_submit is positive evidence rather than a gap
    # in the record. Written here rather than in the router because this is
    # the one function both modes pass through, so it cannot be bypassed.
    if machine == "local":
        _log(log_file, f"Running {n_records} sequence(s) locally. Nothing is uploaded."
                       " A first run also pulls a ~7.7 GB image.")
        veda_log.data_event("local_run", tool="DeepTMHMM", sequences=n_records)
    else:
        _log(log_file, f"Submitting {n_records} sequence(s) to BioLib. Queue waits are normal.")
        veda_log.data_event("cloud_submit", destination="BioLib DTU/DeepTMHMM",
                            sequences=n_records, source_file=fasta_file.name)

    cmd = [str(interpreter), "-u", str(worker),
           "--fasta", str(fasta_file), "--outdir", str(output_dir),
           "--machine", machine]

    # PYTHONPATH is why this needs a built environment rather than the
    # inherited one: the UI environment's site-packages on the child's path
    # would shadow veda-tmhmm's own biolib. config.tool_env drops it, with
    # the rest of the launcher's scrub list, and adds PYTHONNOUSERSITE.
    env = config.tool_env(interpreter)

    _log(log_file, f"Executing: {' '.join(cmd)}")

    import signal

    def _terminate(proc):
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (AttributeError, ProcessLookupError, OSError):
            try:
                proc.terminate()
            except Exception:
                pass
        try:
            proc.wait(timeout=20)
        except Exception:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                pass

    try:
        with open(log_file, "a") as lf:
            # start_new_session so the whole job can be signalled as a group.
            proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT,
                                    env=env, start_new_session=True)

        while True:
            rc = proc.poll()
            if rc is not None:
                break
            if stop_file is not None and Path(stop_file).exists():
                _log(log_file, "🛑 Stop requested -- terminating the DeepTMHMM job.")
                _terminate(proc)
                return False
            if time.time() - start_time > timeout:
                _log(log_file, f"❌ Timed out after {timeout}s waiting for DeepTMHMM.")
                _terminate(proc)
                return False
            # Interruptible, so Stop is acted on at once rather than at the
            # end of whichever two-second nap it landed in.
            cancel.sleep(2, stop_file=stop_file)

    except Exception as e:
        _log(log_file, f"ERROR: could not run the DeepTMHMM worker: {e}")
        return False

    elapsed = time.time() - start_time
    result_json = output_dir / "result.json"

    if rc != 0:
        _log(log_file, f"❌ BACKEND: DeepTMHMM worker exited {rc} after {elapsed:.2f}s."
                       " The worker's own output is above.")
        return False

    if not result_json.exists():
        _log(log_file, "❌ BACKEND: the worker reported success but wrote no result.json.")
        return False

    _log(log_file, f"✅ BACKEND: DeepTMHMM finished. Results in {output_dir}."
                   f" Elapsed: {elapsed:.2f}s")
    return True

def run_mhc(
    fasta_file: Path, tool: str, species: str, alleles: List[str], max_jobs: int = 16, log_file: Path = None, length: int = 8,
    stop_file: Path = None
) -> bool:
    print(f"BACKEND: Running {tool} for {species} with alleles {alleles} on {fasta_file.name}")
    
    if "netmhc" in tool.lower():
        # Prepare output directory
        if fasta_file.parent.name == tool.lower():
            output_dir = fasta_file.parent
        else:
            output_dir = fasta_file.parent / tool.lower()
            output_dir.mkdir(parents=True, exist_ok=True)

        if log_file is None:
            log_file = output_dir / "netmhc.log"
        
        original_stem = fasta_file.stem

        # Determine which tool to use
        if "ii" in tool.lower():
            # NetMHCIIpan
            tool_bin = config.NETMHCIIPAN_BIN
            tool_home = config.NETMHCIIPAN_DIR

            # NetMHCIIpan expects allele format like 'DRB1_0101', not 'DRB1*01:01'.
            # This function converts the user-friendly format to the tool's expected format.
            def format_mhc2_allele(a: str) -> str:
                if a.startswith("H-2-"): # Keep mouse alleles as is
                    return a
                if "DQ" in a or "DP" in a: # DP/DQ must be passed as full heterodimers without stripping HLA-
                    return a
                # Convert DRB1*01:01 -> DRB1_0101 or HLA-DRB1*01:01 -> DRB1_0101
                return a.replace("HLA-", "").replace("*", "_").replace(":", "")

            alleles_str = ",".join([format_mhc2_allele(a) for a in alleles])
        else:
            # NetMHCpan (Class I)
            tool_bin = config.NETMHCPAN_BIN
            tool_home = config.NETMHCPAN_DIR
            
            # For NetMHCpan, the allele format is generally correct as is.
            alleles_str = ",".join(alleles)

        min_len = 9 if "ii" in tool.lower() else 8

        # Prepare PEPTIDE file instead of just cleaning FASTA
        _log(log_file, f"✂️ Preparing peptide file (Max length {length}, Min length {min_len})...")
        pep_file = output_dir / f"{fasta_file.stem}_pep.txt"
        
        # Prepare peptides: keep if <= length, chop into windows if > length
        kept_count = prepare_mhc_pep_file(fasta_file, pep_file, max_length=length, min_length=min_len)
        if kept_count == 0:
            _log(log_file, f"❌ Error: No valid peptides generated (all < {min_len} AA).")
            return False
        
        _log(log_file, f"✅ Prepared {kept_count} peptides for exact evaluation.")

        # Run Worker
        success = netmhc_worker.run(
            fasta_path=pep_file,
            output_dir=output_dir,
            alleles=alleles_str,
            length=length,
            tool_path=tool_bin,
            tool_home=tool_home,
            max_jobs=max_jobs,
            log_file=log_file,
            stop_file=stop_file
        )
        
        if success:
            # Worker output is based on fasta_path.stem (which is ..._pep)
            worker_out = output_dir / f"{pep_file.stem}.txt"
            final_out = output_dir / f"{original_stem}.txt"
            
            if worker_out.exists():
                shutil.move(worker_out, final_out)
            
            return process_netmhc_results(output_dir, final_out)
    
    return False

def process_netmhc_results(output_dir: Path, txt_file: Path = None) -> bool:
    """Parses the raw output txt into JSON."""
    if txt_file is None:
        txt_file = output_dir / "netmhc_out.txt"
        json_out = output_dir / "netmhc_results.json"
    else:
        json_out = output_dir / f"{txt_file.stem}.json"

    # Written by both branches. This used to be assigned inside the else, so
    # the no-argument call -- which is how both non-batched MHC steps call it
    # -- raised UnboundLocalError at the write below the moment there was any
    # output to parse.
    stats_out = output_dir / "netmhc_stats.json"

    if txt_file.exists():
        results = parsers.parse_netmhc_output(txt_file)
        # Save parsed JSON
        with open(json_out, 'w') as f:
            json.dump(results, f, indent=4)
            
            # Generate Stats safely
            unique_peptides, alleles, sb_peps, wb_peps = set(), set(), set(), set()
            sb_evts, wb_evts = 0, 0
            for item in results:
                pep, alll, lvl = item.get('peptide'), item.get('allele'), item.get('level')
                if pep:
                    unique_peptides.add(pep)
                    if lvl == 'SB': 
                        sb_peps.add(pep)
                        sb_evts += 1
                    elif lvl == 'WB': 
                        wb_peps.add(pep)
                        wb_evts += 1
                if alll: alleles.add(alll)
                    
            n_peptides = len(unique_peptides)
            stats_data = {
                "n_peptides": n_peptides, "n_alleles": len(alleles), "n_sb": len(sb_peps),
                "n_wb": len(wb_peps - sb_peps), "n_nb": n_peptides - len(sb_peps | wb_peps),
                "n_sb_events": sb_evts, "n_wb_events": wb_evts
            }
            with open(stats_out, "w") as f:
                json.dump(stats_data, f, indent=4)
                
        return True
    return False

def run_gibbscluster(peptide_file: Path, output_dir: Path, clusters: int = 5, motif_len: int = 9) -> bool:
    print(f"BACKEND: Running GibbsCluster on {peptide_file.name}")
    output_dir.mkdir(parents=True, exist_ok=True)
    log_file = output_dir / "gibbscluster.log"
    _log(log_file, f"Starting GibbsCluster: clusters={clusters}, motif_len={motif_len}")
    
    success = gibbs_worker.run(
        peptide_file=peptide_file,
        output_dir=output_dir,
        clusters=clusters,
        motif_len=motif_len,
        jobs=4, # Default to 4 threads
        log_file=log_file
    )
    _log(log_file, f"GibbsCluster finished. Success: {success}")
    return success

def run_vaxign_ml(fasta_file: Path, organism: str, sudo_password: str = None, progress_file: Path = None) -> bool:
    print(f"BACKEND: Running Vaxign-ML for {organism} on {fasta_file.name}")
    
    output_dir = fasta_file.parent / "vaxign"
    output_dir.mkdir(parents=True, exist_ok=True)
    log_file = output_dir / "vaxign.log"
    _log(log_file, f"Starting Vaxign-ML: organism={organism}")
    
    def update_progress(pct, msg):
        if progress_file:
            try:
                with open(progress_file, 'w') as f:
                    json.dump({"progress": pct, "message": msg}, f)
            except:
                pass

    success = vaxign_worker.run(
        fasta_path=fasta_file,
        output_dir=output_dir,
        organism_type=organism,
        sudo_password=sudo_password,
        progress_callback=update_progress,
        log_file=log_file
    )
    _log(log_file, f"Vaxign-ML finished. Success: {success}")
    return success

def run_algpred(fasta_file: Path, threshold: float = 0.3, model: int = 2,
                stop_file: Path = None) -> bool:
    print(f"BACKEND: Running AlgPred 2.0 on {fasta_file.name}")
    output_dir = fasta_file.parent / "algpred"
    output_dir.mkdir(parents=True, exist_ok=True)
    log_file = output_dir / "algpred.log"
    _log(log_file, f"Starting AlgPred 2.0: threshold={threshold}, model={model}")
    
    success = algpred_worker.run(
        fasta_path=fasta_file,
        output_dir=output_dir,
        threshold=threshold,
        model=model,
        log_file=log_file,
        stop_file=stop_file
    )
    _log(log_file, f"AlgPred finished. Success: {success}")
    return success

def run_toxinpred(fasta_file: Path, threshold: float = 0.6, model: int = 1,
                  stop_file: Path = None) -> bool:
    print(f"BACKEND: Running ToxinPred on {fasta_file.name} with threshold {threshold}")
    output_dir = fasta_file.parent / "toxinpred"
    output_dir.mkdir(parents=True, exist_ok=True)
    log_file = output_dir / "toxinpred.log"
    _log(log_file, f"Starting ToxinPred 2.0: threshold={threshold}, model={model}")
    
    success = toxinpred_worker.run(
        fasta_path=fasta_file,
        output_dir=output_dir,
        threshold=threshold,
        model=model,
        log_file=log_file,
        stop_file=stop_file
    )
    _log(log_file, f"ToxinPred finished. Success: {success}")
    return success

def run_il2pred(fasta_file: Path, threshold: float = 0.38, job: int = 1, model: int = 1,
                stop_file: Path = None) -> bool:
    print(f"BACKEND: Running IL2Pred on {fasta_file.name}")
    output_dir = fasta_file.parent / "il2pred"
    output_dir.mkdir(parents=True, exist_ok=True)
    log_file = output_dir / "il2pred.log"
    _log(log_file, f"Starting IL2Pred: threshold={threshold}, job={job}, model={model}")
    
    success = il2pred_worker.run(
        fasta_path=fasta_file,
        output_dir=output_dir,
        threshold=threshold,
        job=job,
        model=model,
        log_file=log_file,
        stop_file=stop_file
    )
    _log(log_file, f"IL2Pred finished. Success: {success}")
    return success

def run_il4pred(fasta_file: Path, threshold: float = 0.5, host: int = 1, job: int = 1,
                stop_file: Path = None) -> bool:
    """Run IL4Pred 2.0 on a FASTA of peptides.

    host: 1 = human, 2 = mouse.  job: 1 = main model, 2/3 = the alternates.

    The caller must have filtered the FASTA to config.IL4PRED_MIN_LEN ..
    config.IL4PRED_MAX_LEN: one out-of-range peptide makes IL4Pred discard the
    whole file. The UI step does this; a programmatic caller has to as well.
    """
    print(f"BACKEND: Running IL4Pred on {fasta_file.name}")
    output_dir = fasta_file.parent / "il4pred"
    output_dir.mkdir(parents=True, exist_ok=True)
    log_file = output_dir / "il4pred.log"
    _log(log_file, f"Starting IL4Pred 2.0: threshold={threshold}, host={host}, job={job}")

    success = il4pred_worker.run(
        fasta_path=fasta_file,
        output_dir=output_dir,
        threshold=threshold,
        host=host,
        job=job,
        log_file=log_file,
        stop_file=stop_file
    )
    _log(log_file, f"IL4Pred finished. Success: {success}")
    return success

def run_ifnepitope(fasta_file: Path, threshold: float = 0.49, host: int = 1, job: int = 1, window: int = 8,
                   stop_file: Path = None) -> bool:
    print(f"BACKEND: Running IFNEpitope on {fasta_file.name}")
    output_dir = fasta_file.parent / "ifnepitope"
    output_dir.mkdir(parents=True, exist_ok=True)
    log_file = output_dir / "ifnepitope.log"
    _log(log_file, f"Starting IFNEpitope: threshold={threshold}, host={host}, job={job}, window={window}")
    
    success = ifnepitope_worker.run(
        fasta_path=fasta_file,
        output_dir=output_dir,
        threshold=threshold,
        host=host,
        job=job,
        window=window,
        log_file=log_file,
        stop_file=stop_file
    )
    _log(log_file, f"IFNEpitope finished. Success: {success}")
    return success

# run_cytokine_tool() stood here. Its TODO was "implement IL4Pred2/IFNEpitope
# execution logic"; both now exist as run_il4pred() and run_ifnepitope(), so
# the stub is gone rather than left to report success for work it never did.
# It had no callers.

def generate_report(csv_files: List[Path]) -> bool:
    print(f"BACKEND: Generating report from {len(csv_files)} CSVs.")
    # TODO: Implement HTML report generation logic
    return True