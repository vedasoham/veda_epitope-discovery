# VEDA tests

Characterization tests for the parts of VEDA that do not import Streamlit.

They exist for one reason: the FastAPI migration moves roughly 750 lines of
logic out of `src/main.py` into `src/backend/services/`, and a refactor with
no tests is a rewrite with extra steps. These pin down what the code does
now, so that after the move it can be shown to still do it.

## Running them

    /home/jrf-1/.veda/mamba/envs/veda-ui/bin/python -m pytest tests -q

or, inside the environment (`veda shell`):

    python -m pytest tests -q

There is no `pytest.ini`; `conftest.py` puts `src/` on the path so that
`from backend import parsers` resolves the same way it does in the app.

## The fixtures are synthetic, and must stay that way

Every sequence under `fixtures/` was invented. None of it comes from a real
run, even though the file *formats* were copied exactly from real NetMHCpan
4.2b and NetMHCIIpan 4.3 output.

This is deliberate. `.gitignore` is an allowlist specifically to keep
unpublished research data out of a public repository, and a test fixture is
no exception to that — a peptide table is still a peptide table when it is
checked in under `tests/`. If you need a bigger or more realistic case, write
a generator, do not paste in output from `data/`.

## What is covered

| File | Covers |
|---|---|
| `test_parsers.py` | NetMHC class I/II output → records; binding level assignment |
| `test_pipeline.py` | `process_netmhc_results` in both call shapes |
| `test_projects.py` | registry, slugify, search, notes, disk space, folder listing, export |
| `test_results.py` | `summary()` / `write_canonical()` over a project tree |
| `test_filtering.py` | the MHC SB/WB/NB set builder extracted from `main.py` |

## What is not covered, and why

The tools themselves. Nothing here runs NetMHCpan, Docker, or BioLib: those
need licensed binaries, 1.7 GB of installed software and, for two of them,
the network. Tests that cannot run on a fresh clone are tests nobody runs.
