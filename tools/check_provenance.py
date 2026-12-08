#!/usr/bin/env python
"""Show, by hand, what the provenance writer survives -- and what it used to.

tests/test_metadata_writes.py asserts all of this and fails the build if it
regresses. This prints it instead, old against new, for when you want to
watch it rather than be told. Nothing here touches a real project: every
scenario works in a temporary directory that is removed afterwards.

The "old" column is not a reconstruction. It is veda/config.py as it stood at
a given commit, pulled out with `git show`, so it cannot quietly diverge from
what was actually replaced.

  python tools/check_provenance.py
  python tools/check_provenance.py --baseline HEAD~3 --keep

A row passes only if the new column is clean *and* the old one is not. A row
where both are clean proves nothing -- it means the scenario stopped
reproducing the bug, and the scenario is what needs fixing, not the code.
"""

import argparse
import json
import pathlib
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

from bench_provenance import extract_baseline          # noqa: E402

# Run with -I, so the child inherits no sys.path and no PYTHONPATH: both the
# repo and the directory holding the extracted baseline have to be named here
# or the import fails, the child dies instantly, and a scenario that never ran
# looks like a scenario that lost nothing.
SPINNER = '''
import pathlib, sys
sys.path.insert(0, %r)
sys.path.insert(0, %r)
%s
project = pathlib.Path(sys.argv[1])
tag = sys.argv[2] if len(sys.argv) > 2 else None
count = int(sys.argv[3]) if len(sys.argv) > 3 else None
if count is None:
    i = 0
    while True:
        M.record_run_start(project, "spin%%d" %% (i %% 6),
                           {"input_file": "x.fasta"})
        i += 1
else:
    for i in range(count):
        M.record_run_start(project, "p%%ss%%d" %% (tag, i),
                           {"input_file": "x.fasta"})
'''


def child_script(where, module_path, import_line):
    path = where / f"child_{module_path}.py"
    path.write_text(SPINNER % (str(REPO), str(where), import_line))
    # Prove the child can actually start before a scenario relies on it.
    probe = subprocess.run([sys.executable, "-I", "-c",
                            f"import sys; sys.path.insert(0, {str(REPO)!r});"
                            f" sys.path.insert(0, {str(where)!r}); {import_line}"],
                           capture_output=True, text=True)
    if probe.returncode != 0:
        sys.exit("a child process cannot import the writer under test, so "
                 "every scenario using one would silently report success:\n"
                 + probe.stderr.strip())
    return path


# ------------------------------------------------------------------ scenarios

def lost_updates(M, project, threads=16, per_thread=40):
    """Threads of one process, each recording its own steps."""
    keys = {f"t{t}s{i}" for t in range(threads) for i in range(per_thread)}
    gate = threading.Barrier(threads)

    def work(t):
        gate.wait()
        for i in range(per_thread):
            M.record_run_start(project, f"t{t}s{i}", {"input_file": "x.fasta"})

    ts = [threading.Thread(target=work, args=(t,)) for t in range(threads)]
    for x in ts:
        x.start()
    for x in ts:
        x.join(120)
    try:
        data = json.loads((project / M.PROJECT_METADATA_FILENAME).read_text())
    except ValueError:
        return "file left unparseable", False
    missing = len(keys - set(data))
    return f"{missing} of {len(keys)} entries lost", missing == 0


def torn_reads(M, project, seconds=4.0):
    """Readers racing writers, which is what the UI does on every poll."""
    M.record_run_start(project, "seed", {"input_file": "x.fasta"})
    path = project / M.PROJECT_METADATA_FILENAME
    stop, bad, total = threading.Event(), [0], [0]

    def writer():
        i = 0
        while not stop.is_set():
            M.record_run_start(project, f"s{i % 8}", {"input_file": "x.fasta"})
            i += 1

    def reader():
        while not stop.is_set():
            try:
                json.loads(path.read_text())
            except (ValueError, FileNotFoundError):
                bad[0] += 1
            total[0] += 1

    crew = ([threading.Thread(target=writer) for _ in range(3)]
            + [threading.Thread(target=reader) for _ in range(3)])
    for x in crew:
        x.start()
    time.sleep(seconds)
    stop.set()
    for x in crew:
        x.join(60)
    pct = 100.0 * bad[0] / max(total[0], 1)
    return f"{bad[0]} of {total[0]} reads torn ({pct:.1f}%)", bad[0] == 0


def killed_mid_write(M, project, script, rounds=20):
    """SIGKILL while a write is in flight."""
    for i in range(10):
        M.record_run_start(project, f"pre{i:02d}", {"input_file": "x.fasta"})
    committed = set(json.loads(
        (project / M.PROJECT_METADATA_FILENAME).read_text()))
    damaged = 0
    for _ in range(rounds):
        kid = subprocess.Popen([sys.executable, "-I", str(script), str(project)],
                               stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
        time.sleep(random.uniform(0.02, 0.09))
        kid.send_signal(signal.SIGKILL)
        kid.wait(10)
        try:
            data = json.loads(
                (project / M.PROJECT_METADATA_FILENAME).read_text())
        except (ValueError, FileNotFoundError):
            damaged += 1
            for k in sorted(committed):
                M.record_run_start(project, k, {"input_file": "x.fasta"})
            continue
        if not committed <= set(data):
            damaged += 1
    return f"{damaged} of {rounds} rounds lost history", damaged == 0


def across_processes(M, project, script, procs=4, per_proc=60):
    """Separate interpreters on one file -- the cutover shape."""
    kids = [subprocess.Popen(
        [sys.executable, "-I", str(script), str(project), str(k), str(per_proc)],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        for k in range(procs)]
    for k in kids:
        k.wait(240)
        if k.returncode != 0:
            return (f"a writer exited {k.returncode}: "
                    + k.stderr.read().decode().strip().splitlines()[-1][:40]), False
    try:
        data = json.loads((project / M.PROJECT_METADATA_FILENAME).read_text())
    except ValueError:
        return "file left unparseable", False
    want = {f"p{k}s{i}" for k in range(procs) for i in range(per_proc)}
    missing = len(want - set(data))
    return f"{missing} of {len(want)} entries lost", missing == 0


SCENARIOS = [
    ("16 threads, 40 steps each, one project", lost_updates, False),
    ("3 readers against 3 writers, 4s", torn_reads, False),
    ("SIGKILL mid-write, 20 rounds", killed_mid_write, True),
    ("4 separate processes, one file", across_processes, True),
]


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--baseline", default="eeba963",
                    help="commit to compare against (default: %(default)s)")
    ap.add_argument("--dir", help="where to work (default: a temp dir under "
                                  "$HOME, so the filesystem is a real disk)")
    ap.add_argument("--keep", action="store_true",
                    help="leave the working directory behind to poke at")
    args = ap.parse_args()

    from veda import config

    work = pathlib.Path(args.dir) if args.dir else pathlib.Path(
        tempfile.mkdtemp(prefix="veda-check-", dir=str(pathlib.Path.home())))
    work.mkdir(parents=True, exist_ok=True)
    print(f"working in {work}")

    try:
        baseline = extract_baseline(args.baseline, work)
        columns = [(f"old ({args.baseline})", baseline,
                    "import provenance_baseline as M"),
                   ("new (in tree)", config, "from veda import config as M")]

        print(f"\n{'scenario':<42} {'old':<34} {'new':<30} verdict")
        print("-" * 118)
        failures = 0
        for title, run, needs_child in SCENARIOS:
            cells = {}
            for label, module, import_line in columns:
                project = work / f"{run.__name__}-{label.split()[0]}"
                if project.exists():
                    shutil.rmtree(project)
                project.mkdir(parents=True)
                if needs_child:
                    script = child_script(work, label.split()[0], import_line)
                    cells[label] = run(module, project, script)
                else:
                    cells[label] = run(module, project)

            old_text, old_clean = cells[columns[0][0]]
            new_text, new_clean = cells[columns[1][0]]
            if new_clean and not old_clean:
                verdict = "FIXED"
            elif new_clean:
                verdict = "inconclusive - old passed too"
            else:
                verdict = "STILL BROKEN"
                failures += 1
            print(f"{title:<42} {old_text:<34} {new_text:<30} {verdict}")

        print()
        if failures:
            print(f"{failures} scenario(s) still broken.")
        else:
            print("Every scenario the old writer failed, the new one survives.")
        return 1 if failures else 0
    finally:
        if args.keep:
            print(f"\nleft behind: {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
