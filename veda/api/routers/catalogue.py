"""What exists, independent of any project: the steps, and the alleles.

Both are static for the life of the server. They are endpoints rather than
constants baked into the client because they are derived from what is
installed on *this* machine -- which alleles the tool's own table has, and
which steps this build knows how to run -- and a client that shipped its own
copy would disagree with the server the first time either changed.
"""

from fastapi import APIRouter, HTTPException, Query, status

from veda import steps as registry
from veda.api import schemas
from veda.services import alleles as alleles_mod

router = APIRouter(tags=["catalogue"])


@router.get("/steps", response_model=list[schemas.StepInfo])
def list_steps():
    """Every step this build can run, in pipeline order.

    Steps 8-14 are absent rather than listed as unavailable: a client should
    not draw a panel it cannot run. They arrive with Phase 4.
    """
    return [step.describe() for step in registry.ALL]


@router.get("/steps/{step_key}", response_model=schemas.StepInfo)
def get_step(step_key: str):
    step = registry.by_key(step_key)
    if step is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"No step named {step_key!r}. This build has: "
                   + ", ".join(s.key for s in registry.ALL))
    return step.describe()


@router.get("/alleles/{mhc_class}", response_model=schemas.AlleleCatalogue)
def allele_catalogue(
    mhc_class: str,
    species: list[str] | None = Query(
        None, description="Species names, spelled as /alleles returns "
                          "them. Repeat the parameter for several and they "
                          "union; omit it for every species."),
    q: str | None = Query(None, description="Case-insensitive substring"),
    limit: int = Query(500, ge=1, le=20000),
):
    """The alleles a binding predictor can be asked for.

    `total` and `offered` are different numbers and both are returned. The
    class II list is 1,280 of the 11,069 NetMHCIIpan knows: human and
    bovine DR, and the eight mouse H-2-IA/IE alleles, with no DQ and no DP
    -- so a class II run cannot find a DQ or DP binder.
    Reporting only what VEDA offers would hide that completely, since an
    allele that is never offered looks exactly like one the tool does not
    support. `gap_note` says it in a sentence.
    """
    if mhc_class not in alleles_mod.CLASSES:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"mhc_class must be mhc1 or mhc2, not {mhc_class!r}")
    return alleles_mod.catalogue(mhc_class, query=q, species=species,
                                 limit=limit)
