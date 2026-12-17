"""Reading a finished GibbsCluster run: its solutions, and its logos.

GIBBSCLUSTER'S OUTPUT SHAPE
---------------------------
The tool writes into a *timestamped* subdirectory of the output folder --
`<project>/gibbscluster/836591/` -- and inside that, one solution per group
count it tried:

    res/gibbs.1g.ds.out      one cluster
    res/gibbs.2g.ds.out      two clusters
    ...
    cores/gibbs.1of3.core    the cores of each cluster of each solution
    logos/..._group2-001.png the sequence logo for one cluster
    images/gibbs.KLDvsClusters.tab

So "the result" is not one file. The optimal cluster count the tool suggests
is a suggestion, and the Streamlit page said so: every solution is resolved
and offered, because looking at all of them is the work.

THE TWENTY-FOUR COLUMNS THAT ARE FOURTEEN
-----------------------------------------
A real `.ds.out` row looks like this:

    G  0    0   AQVSRAWNVL  AQVSRAWNV o  0 ip -99 il -99 dp -99 dl -99 \
       Peplist sS  2.615 bgG   2 bgS  0.230 cS  2.431

Twenty-four whitespace-separated fields -- but ten of them are literal
labels (`G`, `o`, `ip`, `il`, `dp`, `dl`, `sS`, `bgG`, `bgS`, `cS`) printed
before the value they name, and the header line repeats each label next to
its column name. Drop the labels and exactly the fourteen documented
columns are left, so GibbsCluster 2.0's documentation is right; the file
just writes a label in front of each number.

A label column is found by asking whether its header is also every one of
its values -- `bgG` under a header of `bgG`. That is what separates it from
a genuinely constant column such as `Annotation`, whose values are
`Peplist`, not `Annotation`.

Note for review: the Streamlit page matched fourteen or thirteen columns
and otherwise left pandas' integer headers in place. Against this file it
counted twenty-four and so always fell through, showing `0 1 2 ... 23` with
the header line as the first row of data and the labels as columns of their
own. This reads the file correctly instead. It is a display fix: nothing a
tool writes changes, so the run outputs still compare byte for byte.

The annotation is optional, and a file without a header line (a commented
header, a hand-trimmed file) still parses -- by count, fourteen or thirteen
columns, and otherwise with positional names rather than guessed ones. A
wrong header on a numeric column is worse than no header at all.
"""

import re
from pathlib import Path

import pandas as pd

#: GibbsCluster 2.0's documented columns for a `.ds.out` file.
DS_COLUMNS = ("Gn", "Num", "Sequence", "Core", "of", "IP", "IL", "DP", "DL",
              "Annotation", "Self", "bgG", "bgScore", "cScore")

#: The same without the optional annotation.
DS_COLUMNS_NO_ANNOTATION = tuple(c for c in DS_COLUMNS if c != "Annotation")

_GROUPS = re.compile(r"gibbs\.(\d+)g\.ds\.out$")
_LOGO_NAME = re.compile(r"(gibbs\.(\d+)g)_group(\d+)")
_LOGO_GROUP = re.compile(r"group(\d+)")


def run_root(folder):
    """The timestamped directory GibbsCluster actually wrote into.

    Newest, when there are several: re-running leaves the old one behind and
    the user means the run they just did. Returns the folder itself when
    there is no subdirectory, which is what a partial or failed run looks
    like.
    """
    folder = Path(folder)
    if not folder.is_dir():
        return None
    stamped = [p for p in folder.iterdir() if p.is_dir() and p.name.isdigit()]
    if not stamped:
        return folder if folder.is_dir() else None
    return max(stamped, key=lambda p: p.stat().st_mtime)


def solutions(folder):
    """Every clustering solution, fewest groups first.

    Sorted by the group count parsed out of the name, not alphabetically:
    `gibbs.10g` sorts before `gibbs.2g` as a string, which would put the
    ten-cluster solution second in the list.
    """
    root = run_root(folder)
    if root is None:
        return []
    totals = kld_by_groups(folder)
    best = max(totals, key=totals.get) if totals else None
    found = []
    for path in root.rglob("*.ds.out"):
        match = _GROUPS.search(path.name)
        groups = int(match.group(1)) if match else None
        found.append({
            "name": path.name,
            "path": str(path),
            "groups": groups,
            # The tool's own score for this solution, and whether it is the
            # one the tool would pick. Carried, not acted on: the list is
            # still every solution, in group order. See the docstring.
            "kld": totals.get(groups),
            "best": groups is not None and groups == best,
        })
    return sorted(found, key=lambda s: (s["groups"] is None,
                                        s["groups"] or 0, s["name"]))


#: GibbsCluster's own ranking of its solutions, written by the run.
KLD_TABLE = "images/gibbs.KLDvsClusters.tab"


def kld_by_groups(folder):
    """Each solution's total KLD, from the table the run already wrote.

    The file is a matrix: one row per group count, one column per cluster
    within it, zero-padded to the widest row.

            1       2       3
        1   5.078   0       0
        2   2.772   2.357   0
        3   1.553   1.731   1.333

    GibbsCluster ranks a solution by the *sum* of its clusters' Kullback-
    Leibler distances -- how far each cluster's motif is from background --
    so the best solution here is two clusters at 5.129, not the one cluster
    at 5.078 that happens to be listed first.

    Returned as {groups: total}. Empty when the run wrote no table, which
    an older run or an interrupted one may not have: the caller offers
    every solution either way, so a missing ranking costs the user the
    suggestion and nothing else.
    """
    root = run_root(folder)
    if root is None:
        return {}
    path = root / KLD_TABLE
    totals = {}
    try:
        with open(path) as handle:
            for line in handle:
                parts = line.split()
                if len(parts) < 2:
                    continue
                try:
                    groups = int(parts[0])
                    values = [float(v) for v in parts[1:]]
                except ValueError:
                    # The header row names the cluster columns, not a
                    # solution. Skipped rather than guessed at.
                    continue
                totals[groups] = sum(values)
    except OSError:
        return {}
    return totals


def read_solution(path):
    """One `.ds.out` as a DataFrame with the columns it actually has."""
    path = Path(path)
    header = _header_line(path)
    if header is None:
        return _read_headerless(path)
    frame = pd.read_csv(path, sep=r"\s+", comment="#", header=0)
    frame = frame.drop(columns=_label_columns(frame))
    if len(frame.columns) == len(DS_COLUMNS):
        frame.columns = list(DS_COLUMNS)
    elif len(frame.columns) == len(DS_COLUMNS_NO_ANNOTATION):
        frame.columns = list(DS_COLUMNS_NO_ANNOTATION)
    return frame


def _header_line(path):
    """The file's header tokens, or None if it has no header line.

    Recognised by `Sequence` and `Core`, which every version names. A file
    whose header was commented out or trimmed away is read positionally
    instead of having a header invented for it.
    """
    with open(path, "r") as handle:
        for line in handle:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            tokens = stripped.split()
            if "Sequence" in tokens and "Core" in tokens:
                return tokens
            return None
    return None


def _label_columns(frame):
    """The columns that are a literal label repeated under its own name.

    Empty frames are left alone: every column of no rows would qualify,
    and dropping all of them loses the header a caller came for.
    """
    if frame.empty:
        return []
    return [c for c in frame.columns
            if frame[c].astype(str).str.strip().eq(str(c)).all()]


def _read_headerless(path):
    """A `.ds.out` with no header line: named by count, else positionally."""
    frame = pd.read_csv(path, sep=r"\s+", comment="#", header=None)
    if len(frame.columns) == len(DS_COLUMNS):
        frame.columns = list(DS_COLUMNS)
    elif len(frame.columns) == len(DS_COLUMNS_NO_ANNOTATION):
        # Not malformed: a run whose input carried no annotations.
        frame.columns = list(DS_COLUMNS_NO_ANNOTATION)
    else:
        # Named positionally rather than guessed. A wrong header on a
        # numeric column is worse than no header at all.
        frame.columns = [f"col{i + 1}" for i in range(len(frame.columns))]
    return frame


def solution_page(path, offset=0, limit=200):
    """One page of a solution table, JSON-safe."""
    frame = read_solution(path)
    limit = max(1, min(int(limit), 5000))
    offset = max(0, int(offset))
    window = frame.iloc[offset:offset + limit]
    return {
        "name": Path(path).name,
        "total": int(len(frame)),
        "offset": offset,
        "limit": limit,
        "columns": [str(c) for c in frame.columns],
        "rows": window.where(window.notna(), None).to_dict(orient="records"),
    }


def _logo_name(name):
    """The solution and cluster one logo filename belongs to.

    `gibbs.2g_group1-001.png` is cluster 1 of the two-cluster solution.
    Seq2Logo appends its own `-001` per output format, which is where the
    tail comes from. A name without the full shape still gives up its
    cluster number if it has one, and a name that yields nothing is kept
    and served under its own filename rather than dropped.
    """
    full = _LOGO_NAME.search(name)
    if full is not None:
        return full.group(1), int(full.group(2)), int(full.group(3))
    group = _LOGO_GROUP.search(name)
    return None, None, (int(group.group(1)) if group else None)


def logos(folder, groups=None):
    """The sequence logos on disk, by solution and then by cluster.

    Part II §24.4: these PNGs already exist for every past run, so serving
    them costs nothing and changes no part of the pipeline.

    THE CLUSTER NUMBER IS NOT A NAME
    --------------------------------
    One run draws a logo for every cluster of *every* solution it tried, so
    a run that tried one, two and three clusters leaves six files. Their
    cluster numbers are 1, 1, 1, 2, 2, 3 -- three different files all
    called "cluster 1", and only the solution they belong to tells them
    apart. So each logo carries its solution, and `groups=2` narrows the
    gallery to the solution being looked at.

    The group count parsed out of the filename is the key, not the name:
    the solution is the file `gibbs.2g.ds.out` and the logo is the file
    `gibbs.2g_group1-001.png`, two spellings of the same two clusters. Each
    logo reports the solution under the name the rest of this module uses
    for it, so a caller never has to know the second spelling. A logo whose
    solution file is gone -- a cleaned `res/`, which happens -- reports
    None and keeps its own numbers.
    """
    root = run_root(folder)
    if root is None:
        return []
    directory = root / "logos"
    if not directory.is_dir():
        return []
    named = {s["groups"]: s["name"] for s in solutions(folder)}
    found = []
    for path in sorted(directory.glob("*.png")):
        _, count, cluster = _logo_name(path.name)
        if groups is not None and count != groups:
            continue
        found.append({
            "name": path.name,
            "solution": named.get(count),
            "groups": count,
            "cluster": cluster,
            "size_bytes": path.stat().st_size,
        })
    return sorted(found, key=lambda i: (i["groups"] is None, i["groups"] or 0,
                                        i["cluster"] is None,
                                        i["cluster"] or 0, i["name"]))


def logo_path(folder, name):
    """Resolve one logo by name, or None.

    The name is reduced to a basename and the result checked to be inside
    the logos directory. It arrives in a URL.
    """
    root = run_root(folder)
    if root is None:
        return None
    directory = (root / "logos").resolve()
    base = Path(str(name)).name
    if base in ("", ".", ".."):
        return None
    candidate = (directory / base).resolve()
    try:
        candidate.relative_to(directory)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None
