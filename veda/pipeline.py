"""The step runners that are not a worker module of their own.

WHY EVERY RUNNER HERE TAKES A `progress_callback` IT DOES NOT CALL
------------------------------------------------------------------
`JobManager._run` sets `progress_callback` on the kwargs of whatever the
registry names as a step's runner, for all of them, before calling it. A
runner that does not accept the argument does not merely go without
progress: the call raises TypeError before the tool is reached, the job is
marked failed inside a second, and the reason is lost with the handle, so
the panel shows a step that greys out and comes back saying nothing.

That is what had happened to eight of the twelve runnable steps -- these
six, plus GibbsCluster and DeepLoc2 -- which were ported with the
signatures the Streamlit app called them with. Streamlit had no live
progress, so nothing in those signatures ever needed one, and nothing
caught it until a step was run from the rebuilt interface.

So the parameter is part of the contract, not an optional extra, and
`tests/test_steps.py::test_every_runner_accepts_what_the_job_manager_passes`
holds the whole registry to it. These six have no interior progress worth
reporting -- each is one subprocess over one file -- so they accept it and
do not call it. Deleting it would stop the step dead.
"""

from pathlib import Path
from typing import List
import re
import subprocess
import shutil
import os
import time
import json
from Bio import SeqIO
import datetime
from . import config
from . import veda_log

from .workers import netmhc_worker, algpred_worker, toxinpred_worker, il2pred_worker, il4pred_worker, ifnepitope_worker
from .services import cancel
from . import parsers

#: DeepTMHMM's own progress line. It rewrites it in place with a carriage
#: return, so the log holds every version of it and the last one is the
#: newest: "Topology prediction:   8% 2/25 [03:46<43:42, 114.01s/seq]".
_TMHMM_COUNT = re.compile(r"Topology prediction:\s*\d+%\s*(\d+)/(\d+)")

#: Its coarser phases, for before the per-sequence loop starts.
_TMHMM_STEP = re.compile(r"Step \d+/\d+ \| ([^\n\r]+)")


def _deeptmhmm_progress(log_file, tail_bytes=8192):
    """The newest progress DeepTMHMM has printed, or None.

    Read from the log rather than taken off a pipe: the child's stdout
    already goes straight to that file, and intercepting it would mean
    holding a long run's whole output in this process to re-emit it.

    This matters more here than anywhere else in the pipeline. Local mode
    is minutes per sequence -- measured at 110 s on this machine's CPU, so
    about 104 minutes for a small proteome -- and without it the panel
    says "running" for that entire time with no way to tell a working job
    from a wedged one.
    """
    try:
        with open(log_file, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - tail_bytes))
            tail = handle.read().decode("utf-8", "replace")
    except OSError:
        return None
    counts = _TMHMM_COUNT.findall(tail)
    if counts:
        done, total = counts[-1]
        return "predicting topologies", int(done), int(total)
    steps = _TMHMM_STEP.findall(tail)
    if steps:
        return steps[-1].strip().rstrip("."), None, None
    return None


def _log(file_path: Path, message: str):
    """Writes a timestamped message to a log file."""
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_entry = f"[{timestamp}] {message}\n"
    print(message)  # Also print to stdout
    if file_path:
        with open(file_path, "a") as f:
            f.write(log_entry)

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

# Wall-clock ceilings per mode. Cloud is bounded by BioLib's queue plus a
# GPU-backed prediction; local is CPU-only and about 150x slower on compute,
# and a first local run also has to pull a 7.7 GB image, so it gets much
# longer before being called hung.
_TMHMM_TIMEOUTS = {"cloud": 7200, "local": 28800}


def run_deeptmhmm(fasta_file: Path, stop_file: Path = None, timeout: int = None,
                  machine: str = "cloud", progress_callback=None) -> bool:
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

        last_seen = None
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
            if progress_callback:
                seen = _deeptmhmm_progress(log_file)
                if seen is not None and seen != last_seen:
                    phase, done, total = seen
                    progress_callback(phase, done, total, 1)
                    last_seen = seen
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

def run_algpred(fasta_file: Path, threshold: float = 0.3, model: int = 2,
                stop_file: Path = None, progress_callback=None) -> bool:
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
                  stop_file: Path = None, progress_callback=None) -> bool:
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
                stop_file: Path = None, progress_callback=None) -> bool:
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
                stop_file: Path = None, progress_callback=None) -> bool:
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
                   stop_file: Path = None, progress_callback=None) -> bool:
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

# Six functions stood below this line and are gone, because nothing called
# them and each had been overtaken by something that is called:
#
#   run_cytokine_tool()               TODO was "implement IL4Pred2/IFNEpitope
#                                     execution logic"; both now exist, just
#                                     above, as run_il4pred/run_ifnepitope.
#   process_fragpipe_and_fetch_fasta()  TODO was FragPipe filtering and UniProt
#                                     fetching; services/step1.py does both,
#                                     via proteins.load_and_filter_fragpipe
#                                     and proteins.fetch_sequences_batch.
#   generate_report()                 TODO was HTML report generation. It
#                                     returned True without writing anything.
#   clean_fasta_by_length()           superseded by services.fasta
#                                     .filter_by_length, which the interface
#                                     actually reaches.
#   run_gibbscluster()                real code, but the step registry calls
#   run_vaxign_ml()                   gibbscluster_worker.run and
#                                     vaxign_worker.run directly. The
#                                     gibbs_worker.py that run_gibbscluster
#                                     drove is deleted with it: it could
#                                     neither be cancelled nor draw a logo,
#                                     so a second entry point into
#                                     GibbsCluster silently lacked both.
#
# The first three were stubs that reported success for work they never did,
# which is worse than absent -- a caller could not tell. Deleted rather than
# left as a map of what to build, because steps.py is that map now.
