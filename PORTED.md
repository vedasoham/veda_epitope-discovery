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

## Phase 3's port: the tool layer

| Ported file | From `veda_git` | Changed in the port |
|---|---|---|
| `veda/parsers.py` | `src/backend/parsers.py` | **nothing — byte-identical** |
| `veda/pipeline.py` | `src/backend/pipeline.py` | `import config` → `from . import config` |
| `veda/proteins.py` | `src/backend/proteins.py` | the `try: import config` fallback became a plain import — *dropped entirely 2026-12-08 with the `Experiment` class, its only user* |
| `veda/seq2logo_runner.py` | `src/backend/seq2logo_runner.py` | dropped a `sys.path` hack for the old layout; **one more change, see below** |
| `veda/tmhmm_runner.py` | `src/backend/tmhmm_runner.py` | **nothing** — *deleted 2026-12-08, see below* |
| `veda/services/uploads.py` | same path under `src/backend/` | **nothing** |
| `veda/services/fasta.py` | same | **nothing** |
| `veda/services/filtering.py` | same | one sort, see below |
| `veda/services/tabular.py` | same | **nothing** |
| `veda/services/mhc_runner.py` | same | **nothing** |
| `veda/services/figures.py` | same | `import config` repointed (Phase 4) |
| `veda/workers/` (12 files) | `src/backend/workers/` | `import config` and `from backend.…` repointed; `tmhmm_worker.py` and `tmhmm_local_worker.py` **byte-identical**. *`gibbs_worker.py` deleted 2026-12-08, leaving 11* |

Source commit: `6f13b78`.

### Deleted since the port, 2026-12-08

The table above records the *port*, which is why nothing in it was rewritten on the way
across. Some of it has since been deleted outright, after checking for a caller:

| Gone | Why it was safe |
|---|---|
| `pipeline.clean_fasta_by_length` | superseded by `services.fasta.filter_by_length` |
| `pipeline.process_fragpipe_and_fetch_fasta` | stub; `services/step1.py` does both halves |
| `pipeline.generate_report` | stub; returned `True` without writing a report |
| `pipeline.run_gibbscluster` + `veda/workers/gibbs_worker.py` | the step registry calls `gibbscluster_worker.run`, which this pair lacked cancellation and Seq2Logo support for |
| `pipeline.run_vaxign_ml` | the step registry calls `vaxign_worker.run` directly |
| `proteins.Experiment` (incl. `run_deeptmhmm`, `run_vaxign`) + `veda/tmhmm_runner.py` + `config.TMHMM_STANDALONE_SCRIPT` | the class had never run — the constant it named was undefined in `veda_git`, so its DeepTMHMM call raised `AttributeError` building its command |

`tmhmm_local_worker.py` and `config.TMHMM_LOCAL_WORKER_SCRIPT` are **kept** on purpose: the
file is the written record of why the hand-rolled Docker path was abandoned, and the constant
exists so that note is findable. See §26 of part 2 for what the removal exposed.

**The copy itself was verifiably imports-only.** Eight of the twenty-three
files are byte-identical to the old tree; in the rest, every changed line
was an import. That is checked rather than asserted — see the diff script
in the Phase 3 commit message. No logic was rewritten *during* the copy,
because a port that also refactors cannot be verified as a port.

Since then, three of these files have changed on purpose, each one for a
bug found by running the real thing: `config.WORKERS_DIR`,
`filtering.summary_frame`'s sort, and `seq2logo_runner`'s path to
Seq2Logo. They are written up below so the same fixes can be made in
`veda_git`, where two of the three still bite.

### What the port had to change outside the imports

**`config.WORKERS_DIR`.** The old tree had `BASE_DIR = src/` with the backend
a subpackage at `src/backend/`. Here the package is flat: what was
`src/backend/x.py` is `veda/x.py`. `WORKERS_DIR` was `BACKEND_DIR /
"workers"` and silently resolved to a folder that does not exist. It matters
because that path is used to build a command line for a *different
interpreter*, so a wrong value does not fail at import — it fails minutes
later as a DeepTMHMM worker that will not start.

**`workers/__init__.py`.** The old tree had none; `backend/workers/` was an
implicit namespace package. Written here, with the note on why workers run in
a process group of their own.

**`filtering.summary_frame`'s sort.** Made stable, with the tie broken on
the peptide. This is the one place where the port changed behaviour on
purpose, and it was found by comparing output against a real Streamlit run
rather than by reading the code.

`inputs/mhc_filtered_summary.csv` is sorted most-promiscuous-first on
SB+WB allele count. Nearly every peptide is a non-binder, so that key is 0
for about 1,650 of 1,815 rows: one enormous tie group. `sort_values`
defaults to `kind="quicksort"`, which is not stable, and numpy's introsort
changed its permutation of equal keys between 1.x and 2.x — so the same
code, on the same input, with the same pandas 2.3.3, produced two different
row orders under numpy 1.26.4 and numpy 2.2.6. Measured: 1,768 of 1,815
rows moved, every value in every column identical.

`veda_git`'s commit `cbd55c1` ("Make the Step 5 summary CSV reproducible")
fixed the half of this that was visible — set iteration order feeding the
frame — and left the sort. The comment it added says the sort is stable; it
is not.

So the sort is now `sort_values(["_order", "Peptide"], ascending=[False,
True], kind="mergesort")`, and the file is reproducible on either numpy.

**Fixed in `veda_git` too**, 2026-12-07, commit `b288b08`. Checked by
running `summary_frame` over a synthetic 1,815-row frame with a 1,650-row
tie group under both interpreters on this machine: the CSV now hashes
`b4c0b7ee` under numpy 1.26.4 and under numpy 2.2.6 alike, where the old
single-key quicksort gave `d8de2431` and `a40750ab`.

**`seq2logo_runner`'s path to Seq2Logo.** Found through
`config.SEQ2LOGO_SCRIPT`, which is where every other tool in this family is
found and which `config` already defines. The function ignored it and built
its own path from `PROJECT_ROOT / "resources" / "tools" / "seq2logo-2.2"`.
That folder does not exist in either tree: the tools are installed under
the root `install.sh` resolves, which on this machine is a third checkout
altogether.

The failure was silent, which is why it lasted. GibbsCluster finished, its
exit status was success, one `❌ ERROR: Seq2Logo.py not found at:` line went
into the log, and `logos/` was left empty. **So no sequence logo this
pipeline was meant to draw has ever existed** — not a logo that rendered
wrong, none at all, for every run in both trees. The gallery in Part II
§24.4 is described as free because the PNGs are already on disk for every
past run; they were not, and this is why.

Found by running the real tool and looking at the folder, not by reading
the code: the step passes either way.

**Fixed in `veda_git` too**, 2026-12-07, commit `709fef0`
(`src/backend/seq2logo_runner.py`, the same lines). Checked by running it:
GibbsCluster over 240 synthetic peptides with three planted motifs now
writes 6 logos and 24 files into `logos/`, where that folder used to be
left empty, and all six PNGs are byte-identical to this tree's. The logo
for the largest cluster shows the planted motif, so these are the first
sequence logos the pipeline has ever drawn.

### Not ported, deliberately

`src/backend/manager.py` (`PipelineManager`). It is the Streamlit analogue of
`services/jobs.py`: a detached process, a PID file, a log file, and a status
read back by sniffing the log for a success string. `services/jobs.py`,
`services/cancel.py` and `services/runstatus.py` own all of that here, and
`pipeline.run_deeptmhmm` already superseded its one live method. It is an
unused import in the old tree too.

`src/backend/generate_stats.py`. Nothing references it, in either tree.

### Steps 8–12's tool layer came over early

`pipeline.py` has `run_algpred`, `run_toxinpred`, `run_il2pred`, `run_il4pred`
and `run_ifnepitope`, and their five workers came with them. Their panels
arrived in Phase 4; all fourteen steps are in `veda/steps.py` now. The tool
layer came early because splitting `pipeline.py` down the middle would have
been the riskier move: a second pass over the same file is a second chance
to change behaviour by accident.

**Two of the five cannot take a single sequence, and three can.** Part I
lists this as open against all five — "these tools build 1-D arrays and fail
scikit-learn's 2-D validation" — so each was run on a one-peptide FASTA and
on a three-peptide one to find out which:

| | one peptide | |
| --- | --- | --- |
| AlgPred 2.0 | fails | `ValueError: Expected 2D array, got 1D array` |
| ToxinPred 2.0 | fails | no output file, nothing in the log past its banner |
| IL2Pred | works | a correct one-row result in 0.55 s |
| IL4Pred | works | likewise |
| IFNEpitope | works | 3 of 3 in 0.73 s — see the correction below |

`Step.min_sequences` is 2 for the first two and unset for the rest, so the
gate refuses exactly the runs that cannot succeed. A guard over all five, as
the open item was written, would have refused two runs that work.

**Correction, Phase 5: the IFNEpitope failure above was mine, not the
tool's.** Phase 4 recorded that IFNEpitope could not run on this machine in
either tree, having seen

```
node array from the pickle has an incompatible dtype:
- expected: [... 'weighted_n_node_samples', 'missing_go_to_left'], 'formats': [... 'u1']
- got     : [... ('weighted_n_node_samples', '<f8')]
```

and read it as the bundled forests predating scikit-learn 1.3.
`missing_go_to_left` *is* the field 1.3 added, so the error was diagnosed
correctly and attributed wrongly.

`installer/envs/veda-ifn.yml` pins `scikit-learn=1.2.*` precisely so those
forests load, and the installed environment has 1.2.2. The run imported
1.7.2, out of `~/.local/lib/python3.10/site-packages` — which comes *before*
an environment's own site-packages on `sys.path`, and holds 659 packages
here:

```
$ $VEDA_HOME/mamba/envs/veda-ifn/bin/python -c "import sklearn; ..."
1.7.2   ~/.local/lib/python3.10/site-packages/sklearn/__init__.py
$ PYTHONNOUSERSITE=1 ...same command
1.2.2   .../envs/veda-ifn/lib/python3.10/site-packages/sklearn/__init__.py
```

The launcher exports `PYTHONNOUSERSITE=1` for the whole process tree, so an
installed VEDA never had this fault. A development server started by hand
does, and that is where the run was made. Nothing needs regenerating and
nothing is broken in either tree as installed.

What *was* missing from this code: every tool subprocess inherited whatever
environment the server was started in. `config.tool_env()` now builds one —
`PYTHONNOUSERSITE=1`, the launcher's whole `VEDA_SCRUB_VARS` list, and the
interpreter's own `bin/` first on PATH — and eleven spawn sites use it, with
`tests/test_tool_env.py` asserting on the syntax tree that each passes
`env=`. IFNEpitope then predicts 3 of 3 in 0.73 s with no launcher involved.

The same shape of fault explains Phase 3's other open item. Step 5 was
recorded as "could not be run here: deeploc2 is not on this machine's PATH".
It is installed, at `$VEDA_HOME/mamba/envs/veda-ui/bin/deeploc2`; the worker
asked for it by bare name, which resolves only once something has put
`veda-ui/bin` on PATH — the launcher does, a development server does not.
`config.DEEPLOC_BIN` now looks beside the UI interpreter first, and DeepLoc2
localised two proteins in 15.9 s.

Nothing else was touched. No logic was rewritten during the copy, on purpose:
a port that also refactors cannot be verified as a port.

## Not yet ported

Nothing. `services/figures.py` was the last one and came over in Phase 4;
its MHC cutoffs are duplicated in `services/mhcsummary.py`, and both say
where the numbers come from so the two cannot quietly disagree.

`dashboard.py` is not in the table and never will be: it is Streamlit's
figure *drawing* code, and the figures are drawn in the browser now. What
it knew that is worth keeping — the ten figures' construction, the
customizer's controls and their defaults — is reproduced in the client, and
the reading of the numbers was already split out into `services/figures.py`
during Phase 0 precisely so that this could happen.

## Written here, not ported

| File | Why it is new |
|---|---|
| `veda/services/runstatus.py` | The `status.txt` protocol was implemented inline in `main.py`'s `worker_status()`. It is a contract, so it is now a module with tests. |
| `veda/services/jobs.py` | Part II §23. Did not exist; Streamlit used bare threads and a status file. |
| `veda/api/**` | The whole HTTP layer. |
| `veda/steps.py` | What a step *is*, as data. Streamlit held a step's identity in three places: a `ToolStep` dataclass, a hand-written page per step, and per-page path rebuilding. Two clients are impossible that way. |
| `veda/services/step1.py` | Step 1's page logic, which was inline in `main.py`. |
| `veda/services/resultsdb.py` | The SQLite index over `netmhc_results.json`. Streamlit read the whole 26 MB file into a DataFrame per rerun. |
| `veda/services/mhcsummary.py` | The counts above an MHC table, and which of three sources answered. |
| `veda/services/gibbs.py` | Reading a GibbsCluster run: its solutions, its `.ds.out` tables, its logos. The parse here is *not* the one in `ui_logic.render_gibbs_results` — see below. |
| `veda/services/mhcfilter.py` | The project-scoped half of `main.generate_mhc_filtered_sets`, plus a preview that writes nothing. |
| `veda/services/vaxign.py` | `main._vaxign_extract_sb` and `_vaxign_summarise`, without the `st.` calls. |
| `veda/services/alleles.py` | The allele tables, read from the installed tools. |
| `web/**` | The React client. The Streamlit app had no client code to port: its markup was generated per rerun from Python, and the design tokens in `web/src/styles/theme.css` were lifted from the CSS strings `src/main.py` injected, not from a stylesheet. |

## One Streamlit behaviour deliberately not reproduced

`ui_logic.render_gibbs_results` parsed `.ds.out` by trying fourteen columns,
then thirteen, and otherwise leaving pandas' integer headers in place. A real
`.ds.out` row has **twenty-four** whitespace-separated fields: ten of them
are literal labels printed in front of the value they name (`sS 2.615`,
`bgG 2`), and the header line is not commented, so `comment="#"` does not
remove it. Neither branch ever matched, so the page always showed
`0 1 2 … 23` with the header line as its first row of data.

`veda/services/gibbs.py` drops the label columns — a column whose header is
also every one of its values — and exactly the documented fourteen are left.
This is a display fix: no tool output changes, so run outputs still compare
byte for byte.

## A divergence from the spec worth knowing

Part II §23 writes the JobManager's path as `src/backend/services/jobs.py` —
the blueprint assumed the API would be built inside the Streamlit repo and
cut over in Phase 5. It is here instead, because the rebuild was given a
tree of its own. Nothing else about the brief changed.


## The design tokens are a port, even though no file moved

`web/src/styles/theme.css` is the one place where something real crossed
over without a file to copy. The Streamlit app's colours, gradients, shadows
and radii lived in `st.markdown("<style>...")` strings scattered through
`src/main.py` and `src/dashboard.py`. They are now named tokens in one file.

Two things that came with them, because they are decisions and not styling:

* **Per-metric gauge scales.** CPU temperature is drawn over 30–95 °C, not
  0–100. On a 0–100 scale an idle CPU's bar never leaves the first third and
  the gauge reads as broken. `web/src/lib/thresholds.ts`.
* **Per-metric thresholds.** 70/90 for CPU, but 50/75 for VEDA's own share
  of memory — a process using half the machine's RAM is already worth
  knowing about. Part II §21.2.

Neither is in any API payload. The server reads sensors; the client decides
what counts as hot.
