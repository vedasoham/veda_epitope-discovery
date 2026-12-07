"""Running NetMHCpan and NetMHCIIpan over a large input, in batches.

This is the longest-running thing VEDA does. A class II run over a few
thousand peptides and a wide allele selection is tens of minutes, sometimes
hours, and it has to survive the things that happen during hours: the user
pressing Stop, the machine running low on memory, the server being restarted
underneath a run that is still going.

It was the last large piece of logic still trapped inside `src/main.py`, and
it is here for the reason the rest of this package exists -- a request handler
has to be able to start it, and a test has to be able to run it without
NetMHCpan installed.

WHAT THE CALLER STILL OWNS
--------------------------
Progress is reported through `progress_callback(phase, completed, total,
parts)` rather than written to disk here. That is a deliberate split, not
tidiness: the on-disk `status.txt` protocol is what lets a run be picked up
again after the server process has gone away, so it must keep being written,
but *what* it says about process identity is the caller's business. The
Streamlit app writes `running:<pid>:...` with its own PID so that a status
file left behind by a previous server reads as stale. A FastAPI worker will
want a job id in the same slot. Neither belongs in here.

The phases:

    ("running",    done,  total_batches,    parts_per_batch)
    ("finalizing", done,  total_json_files, parts_per_batch)
    ("stopped",    None,  None,             None)
    ("completed",  None,  None,             None)

WHAT IS LOAD-BEARING AND MUST NOT BE "SIMPLIFIED"
-------------------------------------------------
`ALLELE_LIMIT = 20` is a command-line length limit, not a performance knob.
Past it the tool invocation exceeds what the shell will accept and the run
fails in a way that looks like a tool error.

The resume skip (`expected_json.exists()`) is why a run that died three hours
in does not start from zero. It is also why the batch files are left alone
until the very end.

The STOP check happens per allele *chunk*, not just per batch. One batch is a
whole pass over every selected allele, so checking only at the batch boundary
is the difference between Stop taking a second and taking several minutes.

The 80 %-RAM `gc.collect()` trigger is what keeps a wide run from being killed
by the OOM killer while it holds every peptide in a set.

The final concatenation is native string surgery rather than
`json.load`/`json.dump`, because the combined result is routinely over a
gigabyte and re-parsing it would double the peak memory of the slowest step.
"""

import gc
import json
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psutil

from . import cancel, fasta, fsinfo

#: Alleles per tool invocation. A command-line length limit -- see above.
ALLELE_LIMIT = 20

#: Records per batch file. Keeps NetMHCpan's memory flat over a large input.
BATCH_SIZE = 90

#: Peak-memory guard. Above this, collect before reading the next file.
RAM_PERCENT_CEILING = 80.0

#: Files that survive the cleanup pass at the end of a run.
def _files_to_keep(tool_name):
    return {f"{tool_name}.log", "status.txt", "netmhc_results.json",
            "netmhc_stats.json", "netmhc_out.txt"}


def chunk_alleles(alleles, limit=ALLELE_LIMIT):
    """Split an allele selection into command-line-sized chunks.

    Always returns at least one chunk, so a run with no alleles selected
    still executes once and lets the tool report what it thinks of that,
    rather than silently doing nothing.
    """
    chunks = [list(alleles[i:i + limit]) for i in range(0, len(alleles), limit)]
    return chunks or [[]]


def _tool_key(tool_name):
    """"NetMHCIIpan" -> "netmhciipan".

    The `"ii" in` test is on the lowercased name on purpose: it used to be
    on the raw name, so "NetMHCIIpan" with its capital I's fell through to
    the class I branch and ran the wrong tool against class II alleles.
    """
    return "netmhciipan" if "ii" in tool_name.lower() else "netmhcpan"


def _scan_one(path):
    """Peptides, strong/weak binders, alleles and event counts in one file.

    Returns `(peptides, sb, wb, alleles, sb_events, wb_events)`. A file that
    will not parse contributes nothing: a single corrupt batch out of
    hundreds should cost its own numbers, not the whole summary.
    """
    peps, sb, wb, als = set(), set(), set(), set()
    sb_events, wb_events = 0, 0
    try:
        with open(path, "r") as handle:
            data = json.load(handle)
    except Exception:
        return peps, sb, wb, als, sb_events, wb_events

    if isinstance(data, list):
        for item in data:
            pep = item.get("peptide")
            allele = item.get("allele")
            level = item.get("level")
            if pep:
                peps.add(pep)
                if level == "SB":
                    sb.add(pep)
                    sb_events += 1
                elif level == "WB":
                    wb.add(pep)
                    wb_events += 1
            if allele:
                als.add(allele)
    return peps, sb, wb, als, sb_events, wb_events


def _merge_scans(items, resolve=None, on_each=None):
    """Fold `_scan_one` results together, collecting under a RAM ceiling.

    `on_each(index)` fires *before* the item is resolved, not after. That
    ordering is the whole value of it when `resolve` blocks on a worker:
    progress reads as "working on N", and a bar that advanced only on
    completion would sit at the second-to-last file looking hung for as
    long as the last one took.
    """
    peps, sb, wb, als = set(), set(), set(), set()
    sb_events, wb_events = 0, 0
    for index, item in enumerate(items):
        if on_each is not None:
            on_each(index)
        res = resolve(item) if resolve is not None else item
        peps.update(res[0])
        sb.update(res[1])
        wb.update(res[2])
        als.update(res[3])
        sb_events += res[4]
        wb_events += res[5]
        if psutil.virtual_memory().percent > RAM_PERCENT_CEILING:
            gc.collect()
    return peps, sb, wb, als, sb_events, wb_events


def _summary(peps, sb, wb, als, sb_events, wb_events):
    """The seven numbers the result header shows, in its order.

    Weak binders exclude anything already strong, and non-binders exclude
    both -- the three counts partition the peptide set rather than
    overlapping, which is what makes them add up on screen.
    """
    return (len(peps), len(als), len(sb), len(wb - sb),
            len(peps - (sb | wb)), sb_events, wb_events)


def read_stats(json_path):
    """Summarise a finished run straight from its JSON. `None` if unreadable.

    The fallback for a run whose `netmhc_stats.json` is missing or corrupt --
    an older run, or one whose finalize step was interrupted. It is expensive
    by nature, which is why `cached_stats` exists; call that from anything
    that redraws.

    Three strategies, cheapest first:

    1. If the intermediate `batch_*.json` files are still there, read those
       in parallel. Many small files parallelise; one huge one does not.
    2. Otherwise bulk-load `netmhc_results.json`, but only if it plausibly
       fits -- a parsed dict runs about five times the file size.
    3. Otherwise walk it a line at a time. The file is written one record
       per line by the concatenation below, so this works without a
       streaming parser, and it is the only strategy that cannot run the
       machine out of memory.
    """
    json_path = Path(json_path)
    res_dir = json_path.parent

    batch_files = sorted(res_dir.glob("batch_*.json"))
    if batch_files and len(batch_files) > 1:
        valid = [f for f in batch_files if f.name != "netmhc_results.json"]
        workers = min(32, (os.cpu_count() or 4) * 2)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            merged = _merge_scans(pool.map(_scan_one, valid))
        return _summary(*merged)

    try:
        if not json_path.exists():
            return None
        file_size = json_path.stat().st_size
        mem = psutil.virtual_memory()

        peps, sb, wb, als = set(), set(), set(), set()
        sb_events, wb_events = 0, 0

        if (file_size * 5) < (mem.total * 0.8 - mem.used):
            with open(json_path, "r") as handle:
                data = json.load(handle)
            if isinstance(data, list):
                for item in data:
                    pep = item.get("peptide")
                    allele = item.get("allele")
                    level = item.get("level")
                    if pep:
                        peps.add(pep)
                        if level == "SB":
                            sb.add(pep)
                            sb_events += 1
                        elif level == "WB":
                            wb.add(pep)
                            wb_events += 1
                    if allele:
                        als.add(allele)
            del data
            gc.collect()
        else:
            with open(json_path, "r") as handle:
                for i, line in enumerate(handle):
                    if i % 100000 == 0 and \
                            psutil.virtual_memory().percent > RAM_PERCENT_CEILING:
                        gc.collect()
                    line = line.strip()
                    if line in ("[", "]", ""):
                        continue
                    if line.endswith(","):
                        line = line[:-1]
                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    pep = item.get("peptide")
                    allele = item.get("allele")
                    level = item.get("level")
                    if pep:
                        peps.add(pep)
                        if level == "SB":
                            sb.add(pep)
                            sb_events += 1
                        elif level == "WB":
                            wb.add(pep)
                            wb_events += 1
                    if allele:
                        als.add(allele)
    except Exception:
        return None

    return _summary(peps, sb, wb, als, sb_events, wb_events)


def _stats_signature(json_path):
    """What `read_stats` would see, cheaply. Changes when the answer would.

    Covers the sibling `batch_*.json` files as well as the target, because
    strategy 1 above reads them -- keying on the one path, as the Streamlit
    cache used to, would hand back a half-finished answer after the rest of
    a run landed.
    """
    json_path = Path(json_path)
    try:
        st = json_path.stat()
        head = (st.st_mtime_ns, st.st_size)
    except OSError:
        head = (0, 0)
    batches = sorted(json_path.parent.glob("batch_*.json"))
    newest = 0
    for b in batches:
        try:
            newest = max(newest, b.stat().st_mtime_ns)
        except OSError:
            pass
    return head + (len(batches), newest)


#: `read_stats` is a pure function of file content, so a cached answer never
#: needs to expire -- the signature in the key does the invalidating. The
#: Streamlit app used `@st.cache_data` for the same reason and with the same
#: unbounded growth; one entry is seven integers.
_FOREVER = float("inf")


def cached_stats(json_path):
    """`read_stats`, remembered per file version. Safe to call on every redraw.

    The whole point of the original: these files run to gigabytes and the
    result header asked for them on every rerun.
    """
    key = ("mhc_stats", str(json_path), _stats_signature(json_path))
    return fsinfo.cached(key, lambda: read_stats(json_path), ttl=_FOREVER)


def run_batched(tool_name, input_fasta, output_dir, alleles, species="human",
                batch_size=BATCH_SIZE, threads=4, length=9,
                progress_callback=None, stop_file=None, run_mhc=None,
                settle_seconds=1.0):
    """Run `tool_name` over `input_fasta` in batches. True if it finished.

    `settle_seconds` is the interruptible pause between batches; tests set
    it to 0. `progress_callback` and `run_mhc` are injection points: the first so the
    caller owns the on-disk status protocol (see the module docstring), the
    second so this can be tested without NetMHCpan installed. Both default to
    doing the real thing.

    Returns False for a run the user stopped and for a run that produced no
    parseable output at all; in both cases the `"stopped"` phase has already
    been reported, so the caller does not need to distinguish them to render
    a sane page.
    """
    from .. import pipeline

    run_mhc = run_mhc if run_mhc is not None else pipeline.run_mhc
    output_dir = Path(output_dir)
    start_t = time.time()

    # This used to set NMHOME, NETMHCpan/NETMHCIIpan, OMP_NUM_THREADS,
    # MKL_NUM_THREADS and TMPDIR on os.environ -- process-wide state in a
    # function that two steps can be inside at once. Running class I and
    # class II together left whichever started second pointing both tools at
    # its own NMHOME, so the other one read the wrong data directory.
    #
    # None of it was needed: netmhc_worker.run() builds its own env for each
    # subprocess, deriving NMHOME and the tool variables from the tool path
    # it is given, forcing TMPDIR, and pinning OMP/MKL to 1 per process
    # because the parallelism here is one process per allele chunk. The
    # threads argument reaches the worker as max_jobs, below.
    batches = fasta.split_batches(input_fasta, output_dir, batch_size=batch_size)
    log_file = output_dir / f"{tool_name}.log"
    stop_file = Path(stop_file) if stop_file is not None else output_dir / "STOP"
    total_batches = len(batches)

    allele_chunks = chunk_alleles(alleles)
    n_parts = len(allele_chunks)

    def report(phase, completed=None, total=None, parts=None):
        if progress_callback is not None:
            progress_callback(phase, completed, total, parts)

    def log(text):
        with open(log_file, "a") as handle:
            handle.write(text)

    report("running", 0, total_batches, n_parts)

    with open(log_file, "w") as handle:
        handle.write(f"Starting batched {tool_name} (Batch Size: {batch_size}, Threads: {threads})\n")
        handle.write(f"Total batches: {len(batches)}\n")
        handle.write(f"Allele chunks: {n_parts} (Total alleles: {len(alleles)})\n")

    tool_key = _tool_key(tool_name)

    def give_up(where):
        """Record that the user stopped the run, here.

        Called from every point the loop can be interrupted. It used to be
        inline at the top of the batch loop only, which meant Stop was
        noticed no sooner than the end of the batch it was pressed during --
        minutes, for a wide allele selection. The tool itself is killed by
        netmhc_worker, which watches the same file.
        """
        log(f"\n!!! Process Stopped by User at {where}\n")
        report("stopped")
        try:
            stop_file.unlink()
        except OSError:
            pass
        return False

    for i, b_file in enumerate(batches):
        if stop_file.exists():
            return give_up(f"Batch {i+1}")

        for chunk_idx, allele_chunk in enumerate(allele_chunks):
            # Checked per chunk as well as per batch: one batch is a whole
            # pass over every selected allele, so this is the difference
            # between Stop taking a second and taking several minutes.
            if stop_file.exists():
                return give_up(f"Batch {i+1}, part {chunk_idx+1}")
            part_suffix = f" [Part {chunk_idx+1}/{n_parts}]" if n_parts > 1 else ""

            current_fasta = b_file
            is_temp_file = False
            if n_parts > 1:
                current_fasta = b_file.parent / f"{b_file.stem}_part{chunk_idx}{b_file.suffix}"

            # --- RESUME: an already-written result is three hours not repeated
            expected_json = output_dir / f"{current_fasta.stem}.json"
            if expected_json.exists():
                log(f"[SKIP] Batch {i+1}{part_suffix}: Results exist ({expected_json.name}).\n")
                report("running", i + 1, total_batches, n_parts)
                continue

            if n_parts > 1:
                if not current_fasta.exists():
                    shutil.copy(b_file, current_fasta)
                is_temp_file = True

            try:
                ok = run_mhc(fasta_file=current_fasta, tool=tool_key,
                             species=species, alleles=allele_chunk,
                             max_jobs=threads, log_file=log_file,
                             length=length, stop_file=stop_file)
                if not ok:
                    log(f"!!! Batch {i+1}{part_suffix} Failed: NetMHC tool returned an error or empty output.\n")
            except Exception as exc:
                err = str(exc)
                log(f"!!! Batch {i+1}{part_suffix} Failed: {err}\n")
                if "interpreter shutdown" in err:
                    log("\n[DIAGNOSIS] Interpreter shutdown\n"
                        "The background worker thread was terminated. This usually occurs if the application restarts while a job is initializing.\n"
                        "-> ACTION: Please restart the run. If persistent, try reducing threads.\n")
                    report("stopped")
                    return False
                elif "No match" in err or "not found" in err:
                    log("\n[DIAGNOSIS] Binary not found\n"
                        f"The system could not locate the executable for {tool_name}.\n"
                        "-> ACTION: Verify the paths in 'src/config.py' match your installation.\n")
                elif "Permission denied" in err:
                    log("\n[DIAGNOSIS] Permission denied\n"
                        "The tool binary is not executable.\n"
                        f"-> ACTION: Run 'chmod +x' on the {tool_name} binary.\n")
                else:
                    log(f"\n[DIAGNOSIS] Unknown error: {err}\n")
            finally:
                if is_temp_file and current_fasta.exists():
                    current_fasta.unlink()

        if stop_file.exists():
            return give_up(f"Batch {i+1}")

        report("running", i + 1, total_batches, n_parts)
        gc.collect()
        # A breath between batches, so a Stop pressed during one is acted on
        # before the next starts and the filesystem has settled behind a
        # tool that writes its output on the way out. Interruptible: a plain
        # sleep(1) here is a second of the Stop delay for no reason.
        if settle_seconds:
            cancel.sleep(settle_seconds, stop_file=stop_file)

    return _finalize(tool_name, output_dir, log_file, total_batches, n_parts,
                     threads, start_t, report)


def _finalize(tool_name, output_dir, log_file, total_batches, n_parts,
              threads, start_t, report):
    """Merge the per-batch results into one file, summarise, and tidy up."""
    def log(text):
        with open(log_file, "a") as handle:
            handle.write(text)

    log("\nFinalizing results...\n")

    json_files = sorted(output_dir.glob("batch_*_part*.json"))
    if not json_files:
        json_files = sorted(output_dir.glob("batch_*.json"))

    if not json_files:
        log("[FAILED] No valid JSON results were generated. All batches failed.\n")
        report("stopped")
        return False

    final_json_path = output_dir / "netmhc_results.json"
    stats_json_path = output_dir / "netmhc_stats.json"
    total_json_files = len(json_files)

    # 1. Stats, in parallel. Many small files; the merge is the serial part.
    log("Extracting statistics in parallel...\n")

    def tick(index):
        if index % 10 == 0:
            report("finalizing", index, total_json_files, n_parts)

    with ThreadPoolExecutor(max_workers=min(32, threads * 2)) as pool:
        futures = [pool.submit(_scan_one, jf) for jf in json_files]
        merged = _merge_scans(futures, resolve=lambda f: f.result(), on_each=tick)

    report("finalizing", total_json_files, total_json_files, n_parts)

    peps, sb, wb, als, sb_events, wb_events = merged
    n_peptides = len(peps)
    stats_data = {
        "n_peptides": n_peptides, "n_alleles": len(als), "n_sb": len(sb),
        "n_wb": len(wb - sb), "n_nb": n_peptides - len(sb | wb),
        "n_sb_events": sb_events, "n_wb_events": wb_events,
        "n_batches": total_batches, "n_parts": n_parts,
    }
    with open(stats_json_path, "w") as handle:
        json.dump(stats_data, handle, indent=4)
    log(f"[OK] Stats summary saved to {stats_json_path.name}\n")

    # 2. Concatenation as text. See the module docstring on why not json.
    log("Concatenating files natively...\n")
    with open(final_json_path, "w") as out:
        out.write("[\n")
        first = True
        for jf in json_files:
            try:
                with open(jf, "r") as handle:
                    content = handle.read().strip()
                if content.startswith("["):
                    content = content[1:]
                if content.endswith("]"):
                    content = content[:-1]
                content = content.strip()
                if not content:
                    continue
                if not first:
                    out.write(",\n")
                out.write(content)
                first = False
            except Exception as exc:
                log(f"  - Warning: Could not concatenate {jf.name}: {exc}\n")
        out.write("\n]\n")

    final_txt_path = output_dir / "netmhc_out.txt"
    txt_files = [jf.with_suffix(".txt") for jf in json_files
                 if jf.with_suffix(".txt").exists()]
    if txt_files:
        with open(final_txt_path, "w") as out:
            for tf in txt_files:
                try:
                    with open(tf, "r") as handle:
                        out.write(handle.read())
                        out.write("\n")
                except Exception as exc:
                    log(f"  - Warning: Could not concatenate {tf.name}: {exc}\n")

    # 3. Cleanup. Everything else in here is an intermediate.
    log("Cleaning up intermediate files...\n")
    keep = _files_to_keep(tool_name)
    for item in output_dir.iterdir():
        if item.is_file() and item.name not in keep:
            try:
                item.unlink()
            except OSError as exc:
                log(f"  - Warning: Could not delete {item.name}: {exc}\n")
    log("Cleanup complete.\n")

    log(f"\n[OK] Finished in {time.time() - start_t:.2f}s\n")
    log("Batch processing complete.\n")
    report("completed")
    return True
