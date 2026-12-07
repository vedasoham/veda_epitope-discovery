# What was ported, and from where

The rebuild shares no code with the Streamlit tree at runtime — no symlink,
no submodule, no import across the boundary. The pure modules Phase 0
produced were therefore **copied** into `veda/`, which is the migration
itself rather than a shortcut around it.

This file records what came over, so that a later phase can tell ported code
from code written here, and so a fix made on either side can be found on the
other.

| Ported file | From `veda_git` | Changed in the port |
|---|---|---|
| `veda/config.py` | `src/config.py` | nothing |
| `veda/veda_log.py` | `src/backend/veda_log.py` | `import config` → `from veda import config` |
| `veda/projects.py` | `src/backend/projects.py` | three imports repointed |
| `veda/results.py` | `src/backend/results.py` | nothing |
| `veda/services/bindmount.py` | same path under `src/backend/` | nothing |
| `veda/services/cancel.py` | same | nothing |
| `veda/services/docker_probe.py` | same | `import config` repointed |
| `veda/services/fsinfo.py` | same | nothing |
| `veda/services/telemetry.py` | same | nothing |

Source commit: `6f13b78` (Phase 0 complete).

Nothing else was touched. No logic was rewritten during the copy, on purpose:
a port that also refactors cannot be verified as a port.

## Not yet ported

`fasta`, `filtering`, `uploads`, `tabular`, `mhc_runner`, `figures`,
`parsers`, `pipeline` and the eleven workers. They come with the steps that
need them, in Phases 3 and 4. Porting them now would mean carrying untested
code in this tree for two phases.

## Written here, not ported

| File | Why it is new |
|---|---|
| `veda/services/runstatus.py` | The `status.txt` protocol was implemented inline in `main.py`'s `worker_status()`. It is a contract, so it is now a module with tests. |
| `veda/services/jobs.py` | Part II §23. Did not exist; Streamlit used bare threads and a status file. |
| `veda/api/**` | The whole HTTP layer. |

## A divergence from the spec worth knowing

Part II §23 writes the JobManager's path as `src/backend/services/jobs.py` —
the blueprint assumed the API would be built inside the Streamlit repo and
cut over in Phase 5. It is here instead, because the rebuild was given a
tree of its own. Nothing else about the brief changed.
