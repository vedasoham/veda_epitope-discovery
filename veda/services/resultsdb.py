"""A browsable index over a NetMHC result file.

WHY A DATABASE AND NOT JUST THE JSON
------------------------------------
`netmhc_results.json` is a flat list of one record per (peptide, allele)
pair. A modest class II run over 1,815 peptides and 67 alleles is 143,782
records and 26 MB. A run over the 2,915 human class I alleles is two orders
of magnitude bigger. None of that can be handed to a browser, and none of it
can be usefully sorted or filtered in a client that only has one page of it.

Doing the filtering in Python per request would mean reading and sorting the
whole file on every keystroke of a search box. So the file is indexed once
into SQLite beside itself, and the index is what gets paged. Building it is
cheap relative to producing the file -- the tool run that wrote those 143,782
records took minutes -- and it is rebuilt automatically when the file changes.

THE EMPTY LEVEL
---------------
The parser writes `level: ""` for a peptide that binds nothing, not `"NB"`.
Rows are stored here as `NB` so that counting and filtering work the obvious
way, and `""` is accepted as an alias on the way in. The JSON on disk is not
touched: it is the tool's output as the Streamlit app wrote it, and a reader
of that file in five years should not have to know about this module.
"""

import json
import sqlite3
from pathlib import Path

#: Columns, in the order a table should show them.
COLUMNS = ("protein_id", "peptide", "allele", "affinity", "rank", "level")

#: What a client may sort by. A whitelist because the value is interpolated
#: into SQL -- there is no way to bind a column name.
SORTABLE = frozenset(COLUMNS)

#: Binding levels, strongest first. "NB" is this module's name for the
#: parser's empty string.
LEVELS = ("SB", "WB", "NB")

#: Rows per insert batch. Large enough that the transaction overhead
#: disappears, small enough that the list of tuples stays small.
INSERT_CHUNK = 20_000


def index_path(results_json):
    """Where the index for this result file lives: beside it."""
    return Path(results_json).with_suffix(".sqlite")


def _signature(results_json):
    """What makes an index stale. Size and mtime, as fsinfo uses elsewhere."""
    stat = Path(results_json).stat()
    return f"{stat.st_size}:{int(stat.st_mtime)}"


def _normalise_level(value):
    text = str(value or "").strip().upper()
    return text if text in ("SB", "WB") else "NB"


def is_current(results_json, db_path=None):
    """True when an index exists and matches the file it came from."""
    results_json = Path(results_json)
    db_path = Path(db_path or index_path(results_json))
    if not results_json.exists() or not db_path.exists():
        return False
    try:
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as db:
            row = db.execute(
                "SELECT value FROM meta WHERE key = 'signature'").fetchone()
    except sqlite3.Error:
        return False
    return bool(row) and row[0] == _signature(results_json)


def build(results_json, db_path=None, progress=None):
    """Index `results_json` into SQLite. Returns the index's path.

    Written to a temporary file and renamed, so an interrupted build never
    leaves a half-populated index that `is_current` would then trust.
    """
    results_json = Path(results_json)
    db_path = Path(db_path or index_path(results_json))
    scratch = db_path.with_suffix(".sqlite.building")
    scratch.unlink(missing_ok=True)

    with results_json.open() as handle:
        records = json.load(handle)
    if not isinstance(records, list):
        raise ValueError(
            f"{results_json.name} is a {type(records).__name__}, not the list "
            "of records NetMHC results are. It may be from a failed run.")

    db = sqlite3.connect(scratch)
    try:
        db.executescript("""
            PRAGMA journal_mode = OFF;
            PRAGMA synchronous = OFF;
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE hits (
                protein_id TEXT,
                peptide    TEXT,
                allele     TEXT,
                affinity   REAL,
                rank       REAL,
                level      TEXT
            );
        """)
        rows = []
        total = len(records)
        for index, record in enumerate(records, 1):
            rows.append((
                record.get("protein_id"),
                record.get("peptide"),
                record.get("allele"),
                _as_float(record.get("affinity")),
                _as_float(record.get("rank")),
                _normalise_level(record.get("level")),
            ))
            if len(rows) >= INSERT_CHUNK:
                db.executemany("INSERT INTO hits VALUES (?,?,?,?,?,?)", rows)
                rows.clear()
                if progress:
                    progress(index, total)
        if rows:
            db.executemany("INSERT INTO hits VALUES (?,?,?,?,?,?)", rows)
        if progress:
            progress(total, total)

        # Indexed after the insert, not before: building an index while
        # loading 143,782 rows costs several times what building it once at
        # the end does.
        db.executescript("""
            CREATE INDEX hits_level   ON hits(level);
            CREATE INDEX hits_allele  ON hits(allele);
            CREATE INDEX hits_rank    ON hits(rank);
            CREATE INDEX hits_peptide ON hits(peptide);
        """)
        db.executemany("INSERT INTO meta VALUES (?,?)", [
            ("signature", _signature(results_json)),
            ("rows", str(total)),
            ("source", results_json.name),
        ])
        db.commit()
    finally:
        db.close()

    scratch.replace(db_path)
    return db_path


def _as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _fallback_path(results_json, fallback_dir):
    """Where the index goes when it cannot go beside the file.

    Named after the result file's full path, hashed, because two projects
    can both have `netmhcpan/netmhc_results.json` and the fallback
    directory is shared.
    """
    import hashlib
    digest = hashlib.sha256(
        str(Path(results_json).resolve()).encode()).hexdigest()[:16]
    return Path(fallback_dir) / "result-index" / f"{digest}.sqlite"


def current_path(results_json, fallback_dir=None):
    """The index, if one is already built and up to date. Else None.

    Separate from `ensure` so a request handler can tell "ready to serve"
    from "needs a build" without doing the build. A 26 MB result file
    indexes in under half a second, but the same code has to behave for a
    file a hundred times that, and a request that blocks for a minute is
    indistinguishable from a hung server.
    """
    beside = Path(index_path(results_json))
    if is_current(results_json, beside):
        return beside
    if fallback_dir is not None:
        spare = _fallback_path(results_json, fallback_dir)
        if is_current(results_json, spare):
            return spare
    return None


def ensure(results_json, db_path=None, progress=None, fallback_dir=None):
    """The index, built if it is missing or stale. Returns its path.

    The index normally lives beside the result file, which keeps it with the
    data it describes -- copy the project folder and the index comes too.
    But a project folder is routinely a read-only mount or a full disk, and
    a results table that cannot be viewed because its cache cannot be
    written would be a poor trade. So on OSError the index goes to
    `fallback_dir` instead, under a hash of the result file's path.
    """
    beside = Path(db_path or index_path(results_json))
    if is_current(results_json, beside):
        return beside
    if fallback_dir is not None:
        spare = _fallback_path(results_json, fallback_dir)
        if is_current(results_json, spare):
            return spare
    try:
        return build(results_json, beside, progress=progress)
    except OSError:
        if fallback_dir is None:
            raise
        spare = _fallback_path(results_json, fallback_dir)
        spare.parent.mkdir(parents=True, exist_ok=True)
        return build(results_json, spare, progress=progress)


def _connect(db_path):
    db = sqlite3.connect(f"file:{Path(db_path)}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def _where(level=None, allele=None, peptide=None, protein=None):
    """The filter, as a SQL fragment and its parameters.

    Every value is bound. The only thing interpolated anywhere in this
    module is a column name, and that comes from SORTABLE.
    """
    clauses, params = [], []
    if level:
        wanted = [_normalise_level(l) for l in
                  ([level] if isinstance(level, str) else level)]
        clauses.append("level IN (%s)" % ",".join("?" * len(wanted)))
        params.extend(wanted)
    if allele:
        wanted = [allele] if isinstance(allele, str) else list(allele)
        clauses.append("allele IN (%s)" % ",".join("?" * len(wanted)))
        params.extend(wanted)
    if peptide:
        clauses.append("peptide LIKE ?")
        params.append(f"%{peptide.upper()}%")
    if protein:
        clauses.append("protein_id LIKE ?")
        params.append(f"%{protein}%")
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), params


def page(db_path, *, offset=0, limit=100, sort="rank", descending=False,
         level=None, allele=None, peptide=None, protein=None):
    """One page of rows, with how many the filter matched.

    `total` and `matched` are both returned because a table showing
    "1-100 of 3,670" next to a search box needs to say what it is 3,670 of.
    """
    if sort not in SORTABLE:
        raise ValueError(
            f"Cannot sort by {sort!r}. Columns: {', '.join(sorted(SORTABLE))}")
    limit = max(1, min(int(limit), 5000))
    where, params = _where(level, allele, peptide, protein)
    direction = "DESC" if descending else "ASC"

    with _connect(db_path) as db:
        total = db.execute("SELECT COUNT(*) FROM hits").fetchone()[0]
        matched = db.execute(f"SELECT COUNT(*) FROM hits{where}",
                             params).fetchone()[0]
        rows = db.execute(
            f"SELECT {', '.join(COLUMNS)} FROM hits{where} "
            # The second key is not decoration: ties on %rank are common --
            # a peptide scored against two alleles it binds equally -- and
            # without it the same query can return rows in a different order
            # each time, so paging skips and repeats rows.
            f"ORDER BY {sort} {direction}, peptide ASC, allele ASC "
            "LIMIT ? OFFSET ?",
            [*params, limit, max(0, int(offset))]).fetchall()

    return {
        "total": total,
        "matched": matched,
        "offset": max(0, int(offset)),
        "limit": limit,
        "columns": list(COLUMNS),
        "rows": [dict(row) for row in rows],
    }


def facets(db_path):
    """What the filter controls should offer, with counts."""
    with _connect(db_path) as db:
        levels = {row["level"]: row["n"] for row in db.execute(
            "SELECT level, COUNT(*) AS n FROM hits GROUP BY level")}
        alleles = [dict(row) for row in db.execute(
            "SELECT allele AS name, COUNT(*) AS count FROM hits "
            "GROUP BY allele ORDER BY allele")]
        proteins = db.execute(
            "SELECT COUNT(DISTINCT protein_id) FROM hits").fetchone()[0]
        peptides = db.execute(
            "SELECT COUNT(DISTINCT peptide) FROM hits").fetchone()[0]
    return {
        "levels": [{"name": name, "count": levels.get(name, 0)}
                   for name in LEVELS],
        "alleles": alleles,
        "n_proteins": proteins,
        "n_peptides": peptides,
    }
