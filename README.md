# VEDA — rebuild

**Vaccine Epitope Discovery & Analysis**, rebuilt as a FastAPI backend with a
React frontend.

This is a new tree. It shares no code, no history and no runtime with the
Streamlit application, and it is not a branch, fork or copy of it. Nothing here
imports from there and nothing there imports from here. That separation is
deliberate and is the point of starting again rather than migrating in place.

## Status

Nothing is built here yet. `docs/` holds the specification the build works
from; the first implementation commit has not been made.

**Phase 0 is complete, and it happened in the Streamlit tree, not this one.**
That was deliberate: Phase 0 is the extraction of logic out from behind
Streamlit calls into pure services, and each piece is independently useful
there whether or not this rebuild ever lands. What it leaves behind is the
thing this tree calls — `backend/services/`, 2,587 lines, no Streamlit import
anywhere in it, 458 tests. Part II §20 records what each extraction decided;
three of those decisions are inherited here.

Phase 1 — the FastAPI core — is the first phase whose code belongs in this
directory.

## The specification

Two documents, in `docs/`:

| | |
|---|---|
| **Part I — As Built** | What the Streamlit application actually is, to the level of the individual widget key and hex value: the full palette, all 28 icons, the stylesheet cascade, every page, the background-execution and cancellation protocol, the ten publication figures, the data contracts and the test suite. This is the reference the rebuild is measured against. |
| **Part II — To Build** | The corrected forward spec: 22 corrections to the original migration blueprint, the revised phase plan, the target design-token set, the target component inventory, the API contract, the page-by-page target, the parity checklist and the open decisions. |

Both are generated from the HTML sources beside them. Edit the HTML, then run
`docs/build_pdf.sh` to regenerate the PDFs. Do not edit the PDFs.

**Read Part II §18 before writing any code.** The original blueprint is stale
in ways that matter — its file-line map no longer resolves, its palette is a
seven-colour subset of the ~50 tokens the product actually uses, and several
of its Phase 1 items were already solved inside Streamlit and should be
delegated rather than reimplemented.

## The one open item that changes results

Part I §16.1 and Part II §24.2 record it: the MHC-II allele set is **1,280
alleles across 3 species, DR-only — no DQ and no DP**. A figure of "907 of
11,069" has been carried in planning documents and is wrong. Every other
correction in these documents is about appearance or structure; this one
changes what the pipeline can conclude, so it needs a decision before the
allele-selection UI is rebuilt.

## Relationship to the old tree

The Streamlit application remains at its own location, maintained and
unchanged. It is the working product and stays that way until this one reaches
parity on the checklist in Part II §26.

Its state at the time this tree was created:

    ea7f54b  2026-12-07  Ask the mount question about this checkout, not about
                         one home directory

Reference it by reading it. Do not symlink to it, add it as a submodule, or
import across the boundary.

## Rules this tree keeps

1. **No research data in the repository.** Runs, datasets and result workbooks
   live outside it; the API is handed a path. See the note at the top of
   `.gitignore`.
2. **No third-party tool binaries.** Several are licensed to an individual and
   are not redistributable. The installer fetches them.
3. **No lab infrastructure in source or in commit messages** — no hostnames, no
   IP addresses, no mirror URLs with tokens. Use placeholders.
4. **Test fixtures are synthetic.** File formats are copied from real tool
   output; the data in them is invented. A peptide table is still research data
   when it is checked in as a fixture.
