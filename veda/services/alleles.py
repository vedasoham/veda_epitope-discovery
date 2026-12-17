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


def _every(mhc_class):
    """The whole offered list, in its own order."""
    return (config.NETMHCPAN_ALLELES if mhc_class == "mhc1"
            else config.NETMHCIIPAN_ALLELES)


def _table(mhc_class):
    """Which allele belongs to which species.

    Read straight out of `config`, which derives it by name prefix --
    `HLA-` human, `Mamu-` monkey, `Patr-` chimpanzee, `BoLA-` bovine,
    `SLA-` pig, `H-2-` mouse, `DLA-` dog, `Eqca-` horse, `Gogo-` gorilla.
    Nothing re-derives it here or in the client: the whole run is decided
    by which alleles were ticked, so there is exactly one definition of
    which ones belong to a species and it is that dictionary.
    """
    return (config.NETMHCPAN_SPECIES_ALLELES if mhc_class == "mhc1"
            else config.NETMHCIIPAN_SPECIES_ALLELES)


def offered(mhc_class, species=None):
    """The alleles VEDA offers, optionally narrowed to some species.

    `species` is one name or several, and several means the union -- the
    picker is tick boxes, so asking for mouse *and* bovine is the ordinary
    case rather than a special one.

    The answer keeps the offered list's own order, not the order the names
    arrived in: ticking Mouse before Human must not shuffle the list
    somebody is reading down.

    A name the table does not have contributes nothing instead of raising.
    The names come from this same endpoint, so an unknown one means a
    client holding a stale catalogue, and "no alleles for that" is more
    use to them than a 500.
    """
    _check(mhc_class)
    every = list(_every(mhc_class))
    if not species:
        return every
    names = [species] if isinstance(species, str) else list(species)
    table = _table(mhc_class)
    wanted = set()
    for name in names:
        wanted.update(table.get(name, ()))
    return [a for a in every if a in wanted]


def species_counts(mhc_class):
    """(name, count) per species, biggest first.

    Counts in the labels because they are what makes the list navigable: a
    user looking for a mouse allele among 3,586 needs to know there are six.
    """
    _check(mhc_class)
    counts = [(name, len(members)) for name, members in _table(mhc_class).items()]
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
    # "Only DR alleles are offered" was not true: eight mouse H-2-IA and
    # H-2-IE alleles are in the list, and I-A is the mouse's DQ rather
    # than its DR. The sentence is worth getting right -- somebody
    # reading it while four H-2-IA alleles sit ticked above learns to
    # distrust the panel. Say what is actually missing, which is the
    # thing a run can be planned around.
    table = _table("mhc2")
    non_dr = {name for name, members in table.items()
              if any("DR" not in a for a in members)}
    extra = (" plus " + _join(sorted(non_dr)) + " H-2" if non_dr else "")
    counted = (f"{len(mine):,} of the {total:,} NetMHCIIpan knows"
               if total is not None else f"{len(mine):,}")
    return (f"No DQ or DP allele is offered: the list is DR{extra}, "
            f"{counted}. A DQ or DP binder cannot be found by this run, "
            "however the peptides score.")


def _join(names):
    """"a", "a and b", "a, b and c" -- lower-cased, because the sentence
    they land in is prose rather than a list of labels."""
    names = [n.lower() for n in names]
    if len(names) < 2:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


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
    # `config` lists five of the class II DRB1s twice, so Human is 907
    # entries and 902 alleles. Two rows for one allele is a picker that
    # looks broken, and a `matched` of 907 makes the picker's own "Select
    # all 907" hand back 902 -- a promise its answer does not keep.
    #
    # `offered` deliberately still counts the raw list. 1,280 is what this
    # build lists, and the gap note's arithmetic against the 11,069 the
    # tool knows is about that list rather than about distinct names;
    # changing it would quietly restate a number Part II 24.2 asks for.
    found = list(dict.fromkeys(found))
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
