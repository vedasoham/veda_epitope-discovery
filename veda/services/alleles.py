"""What the binding predictors can be asked for, and what VEDA offers.

THE GAP THIS MODULE EXISTS TO MAKE VISIBLE
------------------------------------------
`config.NETMHCIIPAN_ALLELES` holds 1,280 alleles across three species, and
every one of them is DR. NetMHCIIpan 4.3's own table has 11,069, of which
5,910 are DQ and 2,069 are DP. So a class II run in VEDA cannot find a DQ or
DP binder, and nothing anywhere said so: the multiselect simply did not
offer them, which looks the same as a tool that does not support them.

That is a scientific limitation, not a cosmetic one, and Part II §24.2 asks
for `total` and `offered` to be reported separately so it shows up as a
number rather than as an absence. `total` is read from the tool's own allele
table when the tool is installed, because a figure this module made up would
be worth nothing.

The counts are cached: the files are 11,069 and 12,651 lines, they never
change under a running server, and the allele picker asks on every keystroke.
"""

from functools import lru_cache
from pathlib import Path

from .. import config

CLASSES = ("mhc1", "mhc2")

#: Where each tool keeps its own list. These are the tools' data files, not
#: VEDA's, so they are named here rather than in config.py -- config is about
#: where the tools are, and this is about what is inside one.
_TABLES = {
    "mhc1": ("NETMHCPAN_DIR", "data/allelenames"),
    "mhc2": ("NETMHCIIPAN_DIR", "data/allele.list"),
}


def offered(mhc_class, species=None):
    """The alleles VEDA offers, optionally for one species."""
    _check(mhc_class)
    table = (config.NETMHCPAN_SPECIES_ALLELES if mhc_class == "mhc1"
             else config.NETMHCIIPAN_SPECIES_ALLELES)
    if species:
        return list(table.get(species, ()))
    return list(config.NETMHCPAN_ALLELES if mhc_class == "mhc1"
                else config.NETMHCIIPAN_ALLELES)


def species_counts(mhc_class):
    """(name, count) per species, biggest first.

    Counts in the labels because they are what makes the list navigable: a
    user looking for a mouse allele among 3,586 needs to know there are six.
    """
    _check(mhc_class)
    table = (config.NETMHCPAN_SPECIES_ALLELES if mhc_class == "mhc1"
             else config.NETMHCIIPAN_SPECIES_ALLELES)
    counts = [(name, len(members)) for name, members in table.items()]
    return sorted(counts, key=lambda pair: (-pair[1], pair[0]))


@lru_cache(maxsize=4)
def tool_total(mhc_class):
    """How many alleles the installed tool knows, or None if it is not here.

    None rather than zero or a guess: "we could not ask" and "the tool
    supports none" are different answers and a client should say so
    differently.
    """
    _check(mhc_class)
    attribute, relative = _TABLES[mhc_class]
    root = getattr(config, attribute, None)
    if root is None:
        return None
    table = Path(root) / relative
    try:
        with table.open() as handle:
            return sum(1 for line in handle if line.strip())
    except OSError:
        return None


def gap_note(mhc_class):
    """One sentence on what the offered list leaves out, or None.

    Written for the person about to start a run, which is why it says what
    cannot be found rather than what is missing from a list.
    """
    if mhc_class != "mhc2":
        return None
    total = tool_total("mhc2")
    mine = config.NETMHCIIPAN_ALLELES
    if any("DQ" in a or "DP" in a for a in mine):
        return None
    if total is None:
        return ("Only DR alleles are offered, so this run cannot find a DQ "
                "or DP binder.")
    return (f"Only DR alleles are offered: {len(mine):,} of the "
            f"{total:,} NetMHCIIpan knows. A DQ or DP binder cannot be "
            "found by this run, however the peptides score.")


def search(mhc_class, query=None, species=None, limit=None):
    """Filter the offered list. Case-insensitive substring, nothing clever.

    No fuzzy matching on purpose. An allele name is an identifier a user is
    copying from somewhere, and a near-miss match on `DRB1*03:01` that
    quietly returns `DRB1*13:01` would be worse than no match at all.
    """
    found = offered(mhc_class, species)
    if query:
        needle = query.strip().lower()
        found = [a for a in found if needle in a.lower()]
    return found[:limit] if limit else found


def catalogue(mhc_class, query=None, species=None, limit=500):
    """Everything the allele picker needs in one answer."""
    _check(mhc_class)
    found = search(mhc_class, query, species)
    total = tool_total(mhc_class)
    all_offered = offered(mhc_class)
    return {
        "mhc_class": mhc_class,
        "species": [{"name": n, "count": c} for n, c in species_counts(mhc_class)],
        "alleles": found[:limit],
        "total": total if total is not None else len(all_offered),
        "offered": len(all_offered),
        "matched": len(found),
        "truncated": len(found) > limit,
        "gap_note": gap_note(mhc_class),
    }


def _check(mhc_class):
    if mhc_class not in CLASSES:
        raise ValueError(f"mhc_class must be one of {CLASSES}, not {mhc_class!r}")
