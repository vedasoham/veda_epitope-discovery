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
    found = []
    for path in root.rglob("*.ds.out"):
        match = _GROUPS.search(path.name)
        found.append({
            "name": path.name,
            "path": str(path),
            "groups": int(match.group(1)) if match else None,
        })
    return sorted(found, key=lambda s: (s["groups"] is None,
                                        s["groups"] or 0, s["name"]))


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


def logos(folder):
    """The sequence logos on disk, by cluster.

    Part II §24.4: these PNGs already exist for every past run, so serving
    them costs nothing and changes no part of the pipeline. Seq2Logo appends
    its own `-001` suffix per format, which is where the odd names come
    from.
    """
    root = run_root(folder)
    if root is None:
        return []
    directory = root / "logos"
    if not directory.is_dir():
        return []
    found = []
    for path in sorted(directory.glob("*.png")):
        match = _LOGO_GROUP.search(path.name)
        found.append({
            "name": path.name,
            "cluster": int(match.group(1)) if match else None,
            "size_bytes": path.stat().st_size,
        })
    return sorted(found, key=lambda i: (i["cluster"] is None,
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
