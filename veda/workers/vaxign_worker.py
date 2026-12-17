import subprocess
import os
from pathlib import Path
from .. import config
from ..services import cancel
import sys
import shutil
import re
import datetime
import time

#: The organism types that do not go through the bacterial pipeline.
#:
#: Vaxign-ML's non-bacterial path scores on SPAAN, TMHMM, immunogenicity
#: and the molecular descriptors. It leaves out PSORTb and SignalP, which
#: are the two bacterial predictors: PSORTb is a bacterial localisation
#: predictor and SignalP is run here with a gram+/gram- model. Both return
#: a number for a Plasmodium or a Candida protein, which is the problem --
#: the number means nothing and the classifier would weigh it anyway.
#:
#: The tool spells that path "virus", because the stock virus model was
#: the only non-bacterial one it shipped. That is why -t below is "virus"
#: for a Plasmodium protein: it names the feature set, not the organism.
#:
#: The stock virus model is deliberately not offered. It loads and runs --
#: pass no -s and VaxignML.py reads VaxignML_virus.sav out of the image --
#: but nobody here has validated it, and on a four-protein smoke test it
#: missed HBsAg, which is the hepatitis B vaccine antigen. Offering it
#: would be offering a number we cannot vouch for. Bringing it back means
#: restoring the option in steps.py and letting -s be omitted for it.
#:
#: Values are the subdirectory of config.VAXIGN_MODEL_DIR that holds the
#: model.
NON_BACTERIAL = {"parasite": "parasite", "fungus": "fungus"}

#: The two that go through VaxignML.sh, which takes the organism as its
#: third argument and turns it into the model's Gram flag.
BACTERIAL = ("g+", "g-")


def log(msg, log_file=None):
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = f"[{timestamp}] {msg}"
    print(entry, flush=True)
    if log_file:
        with open(log_file, "a") as f:
            f.write(entry + "\n")

def run(fasta_path, output_dir, organism_type="g+", sudo_password=None, progress_callback=None, log_file=None, threads=1, stop_file=None):
    """
    Runs Vaxign-ML via the provided shell script (Docker wrapper).
    Args:
        fasta_path: Path to input FASTA
        output_dir: Folder to save results
        organism_type: 'g+' or 'g-' for the bacterial model, or one
            of the keys of NON_BACTERIAL above -- 'parasite', 'fungus'.
        sudo_password: Optional sudo password for elevated permissions
        progress_callback: the job manager's, called as
            (phase, completed, total, parts). Not (percent,
            message): see the note at the call site.
        threads: Number of CPU threads to use (sets OMP_NUM_THREADS etc)
        stop_file: If this appears, the job and everything it started are
            signalled and the call returns False.
    """
    start_time = time.time()
    log(f"⏳ Job Started: Vaxign-ML", log_file)
    log(f"⚙️ Worker: Running Vaxign-ML ({organism_type}) with {threads} threads...", log_file)

    fasta_path = Path(fasta_path).resolve()
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Sanitize FASTA to prevent Vaxign-ML KeyErrors on non-standard amino acids (U, B, Z, J, X, O)
    sanitized_fasta = output_dir / fasta_path.name
    try:
        log("🧹 Sanitizing FASTA to remove non-standard amino acids...", log_file)
        replacements = 0
        with open(fasta_path, 'r') as f_in, open(sanitized_fasta, 'w') as f_out:
            for line in f_in:
                if line.startswith(">"):
                    f_out.write(line)
                else:
                    seq = line.upper()
                    orig_seq = seq
                    seq = seq.replace('U', 'C').replace('B', 'D').replace('Z', 'E')
                    seq = seq.replace('J', 'L').replace('X', 'A').replace('O', 'K')
                    if seq != orig_seq:
                        replacements += sum(1 for a, b in zip(orig_seq, seq) if a != b)
                    f_out.write(seq)
        if replacements > 0:
            log(f"⚠️ Sanitized {replacements} non-standard amino acid(s).", log_file)
        else:
            log("✅ No non-standard amino acids found.", log_file)
        fasta_path = sanitized_fasta
    except Exception as e:
        log(f"⚠️ Warning: FASTA sanitization failed: {e}", log_file)
    
    log(f"📄 Input File: {fasta_path}", log_file)
    log(f"📂 Output Directory: {output_dir}", log_file)
    log(f"📝 Log File: {log_file}", log_file)
    
    # Vaxign-ML runs out of a bind-mounted host directory. When that directory
    # is absent, Docker silently creates it empty instead of failing, so the
    # container starts in an empty working directory and the only symptom is
    # a "can't open file" line -- which looks like a container problem and is
    # really a missing install. Check it here, where the message can say what
    # actually went wrong.
    if not config.VAXIGN_DIR.is_dir():
        log(f"\u274c Vaxign-ML is not installed: {config.VAXIGN_DIR} not found.", log_file)
        log("   The tools stage fetches it from github.com/VIOLINet/Vaxign-ML-docker.", log_file)
        log("   Re-run it and watch for a 'Vaxign-ML -- download failed' line:", log_file)
        log("     ./install.sh --only tools", log_file)
        return False

    # Anything that is neither bacterial nor in the table above would
    # otherwise fall through to the wrapper script and be handed to it as
    # though it were a Gram flag, which it would pass to the bacterial
    # model without complaint. The API refuses an organism outside the
    # step's option list before it ever gets here, so this guard is for
    # the worker's other callers and for a future option added in one
    # place and not the other.
    if organism_type not in BACTERIAL and organism_type not in NON_BACTERIAL:
        log(f"\u274c Unknown organism type {organism_type!r}.", log_file)
        offered = ", ".join(BACTERIAL + tuple(NON_BACTERIAL))
        log(f"   Vaxign-ML is run here for: {offered}.", log_file)
        return False

    cmd = []
    if organism_type in NON_BACTERIAL:
        # This branch used to run a `virus_predict.py` out of the install
        # directory. That file is not in the image, and it is not anywhere
        # in the upstream repository's history either. VaxignML.py's own
        # -t virus does the job, and writes {stem}.result.tsv, which is
        # the name the result handling below already expects.
        model_dir = config.VAXIGN_MODEL_DIR / NON_BACTERIAL[organism_type]
        if not (model_dir / "VaxignML.sav").is_file():
            log(f"\u274c No {organism_type} model at {model_dir}.", log_file)
            log("   Unlike the bacterial model, this one is not in the", log_file)
            log("   image: it is trained locally. Rebuild it with", log_file)
            log(f"     {config.VAXIGN_DIR}/eukaryote-training/retrain.sh", log_file)
            log("   then copy the three files into the directory above.", log_file)
            return False

        if sudo_password:
            cmd.extend(["sudo", "-S"])
        cmd.extend([
            "docker", "run", "--rm",
            "-e", "PYTHONIOENCODING=utf-8",
            # The threads slider was read into a log line and then dropped
            # on the floor: nothing was ever set from it. Docker does not
            # pass the host environment through, so it has to be given to
            # the container explicitly to have any effect at all.
            "-e", f"OMP_NUM_THREADS={threads}",
            "-e", f"MKL_NUM_THREADS={threads}",
            "-e", f"OPENBLAS_NUM_THREADS={threads}",
        ])
        # Three paths have to be visible inside the container, and two of
        # them are usually the same folder: the worker sanitises the input
        # into the output directory before running. Docker tolerates the
        # repeat, but a command that mounts one path twice reads like a
        # mistake in a log somebody is debugging from.
        for host in dict.fromkeys(
                [config.VAXIGN_DIR, fasta_path.parent, output_dir]):
            cmd.extend(["-v", f"{host}:{host}"])
        cmd.extend([
            # /app is where the image keeps VaxignML.py and the stock
            # models it insists on finding. Running the image's copy rather
            # than the one in the install directory keeps the two from
            # drifting apart.
            "-w", "/app",
            config.VAXIGN_IMAGE,
            "python3.6", "/app/VaxignML.py",
            "-i", str(fasta_path),
            "-o", str(output_dir),
            "-t", "virus",
        ])
        # -s only reads the unsuffixed Scaler.sav/VaxignML.sav/
        # VaxignML.scores when it points somewhere other than the image's
        # own model directory, which is exactly what this is. Pointing it
        # at /app/model instead would load the stock virus model -- see
        # the note on NON_BACTERIAL for why that is not on offer.
        cmd.extend(["-s", str(model_dir)])
    else:
        if sudo_password:
            cmd.extend(["sudo", "-S"])
        cmd.append("bash")
        cmd.append(str(config.VAXIGN_SCRIPT))
        cmd.append(str(fasta_path))
        cmd.append(str(output_dir))
        cmd.append(organism_type)

    # Steps for progress bar estimation
    steps = [
        "moving files", "standardization", "filteration", "annotation", 
        "recognition", "AAcompo", "charge", "hdr", "multiplets", 
        "dipep", "final output", "Extracting Viral Features", "Prediction Complete"
    ]
    total_steps = len(steps)

    try:
        # Mask password in logs if printing command (optional, but good practice not to print it)
        log(f"🚀 Executing: {' '.join(cmd)}", log_file)
        
        input_str = f"{sudo_password}\n" if sudo_password else None
        
        # Its own session, so stopping reaches the whole job. This one is a
        # shell script that runs `docker`, so signalling just the script
        # would leave the container running.
        process = subprocess.Popen(
            cmd,
            cwd=str(config.VAXIGN_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.PIPE if sudo_password else None,
            text=True,
            bufsize=1,
            start_new_session=True
        )
        
        if sudo_password:
            process.stdin.write(input_str)
            process.stdin.flush()
            process.stdin.close()

        log("--- Vaxign-ML STREAM ---", log_file)
        current_step_idx = 0
        
        for line in process.stdout:
            if cancel.stopped(stop_file):
                log("\U0001f6d1 Stop requested -- terminating Vaxign-ML.", log_file)
                cancel.terminate(process)
                return False
            line = line.strip()
            if not line: continue
            log(line, log_file)
            
            # Warning for empty filtration (common issue with peptide inputs)
            if "No of seq in the filtered file : 0" in line:
                log("⚠️ WARNING: Vaxign-ML filtered out all sequences! It requires longer sequences (proteins), not peptides.", log_file)
            
            # Progress Parsing
            if line.startswith(">") or "Extracting Viral" in line or "Prediction Complete" in line:
                msg = line.replace(">", "").replace("...", "").strip()
                # Find which step this is
                matched = False
                for i, s in enumerate(steps):
                    if s in msg:
                        current_step_idx = i + 1
                        matched = True
                        break
                
                if not matched:
                    current_step_idx += 1
                
                # The job manager's protocol is
                # (phase, completed, total, parts) -- not Streamlit's
                # (percent, message), which is what this called for its
                # first year and which put a float where the phase goes.
                # That float reached the status-file writer and came back
                # as "data must be str, not float": the tool had finished
                # and written its predictions, and the step was marked
                # failed on the way out.
                if progress_callback:
                    progress_callback(msg, min(current_step_idx, total_steps),
                                      total_steps, 1)

        # The read loop above ends when the child closes its output, which
        # can be well before it exits; the stop file is honoured here too so
        # a job that has gone quiet is still stoppable.
        if cancel.wait(process, stop_file=stop_file):
            log("\U0001f6d1 Stop requested -- terminating Vaxign-ML.", log_file)
            return False

        if process.returncode == 0:
            # Rename generic result to match pipeline expectations if needed
            generic_result = output_dir / "result.tsv"
            virus_result = output_dir / f"{fasta_path.stem}_predictions.tsv"
            expected_result = output_dir / f"{fasta_path.stem}.result.tsv"
            
            if virus_result.exists() and not expected_result.exists():
                shutil.move(str(virus_result), str(expected_result))
            elif generic_result.exists() and not expected_result.exists():
                shutil.move(str(generic_result), str(expected_result))
            elif not expected_result.exists():
                tsvs = list(output_dir.glob("*.tsv"))
                if len(tsvs) == 1:
                    shutil.move(str(tsvs[0]), str(expected_result))

            # A zero exit is not evidence that anything was predicted.
            # VaxignML.py wraps its whole main() in a bare `except:` that
            # prints the exception and returns normally, so a bad argument,
            # a missing model or a crash mid-run all come back as success
            # with no output. Without this check the step went green and
            # the failure surfaced several steps later, as a missing file
            # with nothing to say about why.
            if not expected_result.exists():
                log(f"❌ Vaxign-ML exited 0 but wrote no {expected_result.name}.",
                    log_file)
                log("   The tool reports success for an error it swallowed;", log_file)
                log("   the stream above is the only account of what failed.", log_file)
                return False

            end_time = time.time()
            elapsed = end_time - start_time
            log(f"✅ Vaxign-ML finished. Output in {output_dir}. Elapsed: {elapsed:.2f}s", log_file)
            if progress_callback:
                progress_callback("writing results", total_steps, total_steps, 1)
            return True
        else:
            end_time = time.time()
            elapsed = end_time - start_time
            log(f"❌ Vaxign-ML Failed (Exit {process.returncode}). Elapsed: {elapsed:.2f}s", log_file)
            return False

    except Exception as e:
        log(f"❌ Execution Error: {e}", log_file)
        return False