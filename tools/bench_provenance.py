#!/usr/bin/env python
"""Price a provenance write, against the implementation it replaced.

Every step launch and every step completion rewrites project_data.json, and
those writes now take an advisory lock, go through a temp file and fsync it.
That is three costs added to a path that used to be one `open(path, "w")`,
so it is worth knowing what they cost before defending them.

The baseline is not re-typed here. It is extracted from a git commit with
`git show`, so it cannot drift from what was actually replaced -- pass
`--baseline` to compare against a different one.

This measures *latency only*. The correctness properties those costs buy --
no lost update across threads or processes, no torn read, no history lost to
a SIGKILL mid-write, orphaned temps reclaimed -- are pinned down in
tests/test_metadata_writes.py, which is where they belong, because a
benchmark cannot fail a build.

Two filesystems are measured because it matters which one a project sits on:
fsync is close to free on tmpfs and costs about a millisecond on ext4, and a
project folder can be either (or a bind mount, or NFS, which will be slower
still). The default pair is /tmp and a directory under $HOME.

  python tools/bench_provenance.py
  python tools/bench_provenance.py --baseline HEAD~5 --n 500
"""

import argparse
import ast
import contextlib
import json
import os
import pathlib
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

#: What has to come out of the old config.py for the baseline to run. Order
#: matters: `record_run_start` calls the two helpers above it.
BASELINE_NAMES = ["PROJECT_METADATA_FILENAME", "_read_metadata",
                  "_write_metadata", "_jsonable", "record_run_start"]

BASELINE_HEADER = ('"""The provenance writer as it stood at {commit}, '
                   'extracted by\ntools/bench_provenance.py. Not edited by '
                   'hand."""\n'
                   "import json\n"
                   "from pathlib import Path\n"
                   "from datetime import datetime\n\n\n")


def extract_baseline(commit, into):
    """Pull the old writer out of git and make an importable module of it."""
    blob = subprocess.run(["git", "show", f"{commit}:veda/config.py"],
                          cwd=REPO, capture_output=True, text=True)
    if blob.returncode != 0:
        sys.exit(f"cannot read veda/config.py at {commit}:\n{blob.stderr}")
    tree = ast.parse(blob.stdout)
    pieces = []
    for name in BASELINE_NAMES:
        node = None
        for n in tree.body:
            if getattr(n, "name", None) == name:
                node = n
                break
            if isinstance(n, ast.Assign) and any(
                    getattr(t, "id", None) == name for t in n.targets):
                node = n
                break
        if node is None:
            sys.exit(f"{commit} has no {name} in veda/config.py -- it is "
                     "probably older than the code being compared")
        pieces.append(ast.get_source_segment(blob.stdout, node))
    path = into / "provenance_baseline.py"
    path.write_text(BASELINE_HEADER.format(commit=commit)
                    + "\n\n\n".join(pieces) + "\n")
    sys.path.insert(0, str(into))
    import provenance_baseline
    return provenance_baseline


def no_fsync_writer(meta_file, data):
    """The current writer with only the durability barrier removed, so the
    table can show what fsync costs apart from the rename."""
    meta_file.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(meta_file.parent),
                               prefix=".project_data_")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=4)
        os.replace(tmp, meta_file)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def measure(writer_module, project, n, config, patched=None):
    """n timed record_run_start calls, in milliseconds."""
    real = config._write_metadata
    if patched is not None:
        config._write_metadata = patched
    try:
        out = []
        for i in range(n):
            t0 = time.perf_counter()
            writer_module.record_run_start(
                project, f"probe{i % 3}", {"input_file": "peptide.fasta"},
                {"clusters": 5, "motif_len": 9})
            out.append((time.perf_counter() - t0) * 1000)
        return out
    finally:
        config._write_metadata = real


def preload(config, project, entries):
    """Grow the file to the size a real project reaches. A 14-step project
    with allele lists in its parameters is about 10 KiB; the 100-entry row is
    there to show the cost is dominated by rewriting the whole file."""
    for i in range(entries):
        config.record_run_start(
            project, f"step{i:03d}",
            {"input_file": f"in{i}.fasta",
             "alleles": [f"HLA-A{j:02d}" for j in range(12)]},
            {"threshold": 0.5, "model": 2})


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--baseline", default="eeba963",
                    help="commit whose veda/config.py is the 'before' "
                         "(default: %(default)s, the last one before the "
                         "writes were serialised)")
    ap.add_argument("--n", type=int, default=200,
                    help="timed writes per row (default: %(default)s)")
    ap.add_argument("--entries", type=int, nargs="+", default=[1, 14, 100],
                    help="file sizes to measure, in recorded steps")
    ap.add_argument("--dir", action="append", metavar="PATH",
                    help="where to write (repeatable). Defaults to /tmp and "
                         "a directory under $HOME, to show both a memory and "
                         "a disk filesystem.")
    args = ap.parse_args()

    from veda import config

    roots = [pathlib.Path(d) for d in args.dir] if args.dir else [
        pathlib.Path(tempfile.gettempdir()) / "veda-bench-provenance",
        pathlib.Path.home() / ".cache" / "veda-bench-provenance"]

    with tempfile.TemporaryDirectory() as scratch:
        baseline = extract_baseline(args.baseline, pathlib.Path(scratch))
        variants = [(f"old ({args.baseline})", baseline, None),
                    ("new, no fsync", config, no_fsync_writer),
                    ("new (in tree)", config, None)]

        print(f"\n{args.n} writes per row, milliseconds per write\n")
        head = f"{'filesystem':<34} {'steps':>6} {'variant':<18}"
        print(head + f"{'mean':>8}{'p50':>8}{'p95':>8}{'p99':>8}")
        print("-" * (len(head) + 32))
        for root in roots:
            if root.exists():
                shutil.rmtree(root)
            fs = fs_of(root)
            for entries in args.entries:
                # Numbered, not named after the variant: two of the three are
                # called "new" and would land in the same folder.
                for which, (label, module, patch) in enumerate(variants):
                    project = root / f"{entries}-v{which}"
                    project.mkdir(parents=True)
                    preload(config, project, entries)
                    xs = sorted(measure(module, project, args.n, config, patch))
                    print(f"{fs:<34} {entries:>6} {label:<18}"
                          f"{statistics.mean(xs):8.3f}"
                          f"{statistics.median(xs):8.3f}"
                          f"{xs[int(.95 * len(xs))]:8.3f}"
                          f"{xs[int(.99 * len(xs))]:8.3f}")
                print()
            shutil.rmtree(root, ignore_errors=True)


def fs_of(path):
    """'ext4 on /dev/nvme0n1p1' for whichever mount the path lands on."""
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    out = subprocess.run(["df", "-T", str(probe)],
                         capture_output=True, text=True)
    try:
        dev, kind = out.stdout.splitlines()[1].split()[:2]
        return f"{kind} on {dev}"
    except Exception:
        return str(probe)


if __name__ == "__main__":
    main()
