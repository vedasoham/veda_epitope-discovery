# Cutover — replacing the Streamlit app with this one

Phase 5 of the plan in `docs/veda_spec_part2_to_build.html` (§19, §27).
Written for whoever performs the migration on a lab machine; it assumes the
Streamlit tree is installed and working, and that nothing may break while
this one is tried.

Nothing here has been applied to the Streamlit tree. Every change is a file
in this repository, ready to copy or `git apply`, because removing Streamlit
is a sign-off, not a build step.

---

## 1 · What this phase delivers

Four files replace their counterparts outright, at the paths they take in an
installed tree:

| File | Replaces | What changed |
| --- | --- | --- |
| `installer/envs/veda-ui.pip.txt` | same path | Streamlit and watchdog out; fastapi, uvicorn[standard], python-multipart, sse-starlette in, pinned. Also drops plotly, matplotlib-venn and pybiolib, each with the measurement that says why. |
| `installer/envs/veda-ui.yml` | same path | Comments only, plus the reason the conda/pip split survives Streamlit's removal. The dependency list is unchanged. |
| `installer/lib/launcher.sh` | same path | The run command, the readiness precondition, the bind variables, `version` and the usage text. Every environment scrub is carried across byte-for-byte. |
| `tools/capture_screens.py` | same path | Rewritten for an SPA with no router: the step pages are reached by clicking the sidebar inside one session. The Chrome driver and the image trimming carry over. |

Six more are edits, in `installer/cutover.patch`:

```
installer/lib/verify.sh      75 +-   streamlit -> uvicorn, two new checks,
                                     config.py moved into the package
installer/lib/envs.sh         9 +-   the veda-ui import list
installer/lib/preflight.sh   12 +-   src/config.py -> veda/config.py
installer/lib/configure.sh    4 +-   comment, and a home-directory
                                     path out of it (§27.3)
install.sh                    3 +-   the "complete checkout" diagram
veda-doctor                   2 +-   comment
```

`installer/lib/preflight.sh` is the load-bearing one: unpatched, `./install.sh`
stops at preflight in this tree with "src/config.py not found".

And three changes inside this repository itself:

* **`web/dist/` is now tracked** — decision 28.3, below.
* **`veda/config.py` gained `tool_env()`** — the launcher's import isolation,
  applied to every tool subprocess so that a development server is correct
  too. This fixed a real wrong answer; see §4.
* **`veda/config.py` reads `$VEDA_HOME/veda_paths.json`** — so a side-by-side
  trial install (`VEDA_HOME=~/.veda-test`) uses its own environments instead
  of the real install's.

---

## 2 · Order of operations

The installer, the tool payloads and the licence-gated `resources/` are not
in this repository. The cutover moves the application into the tree that has
them, or moves them to this tree; either way the steps are the same.

1. **Keep the old app runnable.** Do not delete `src/`. The point of the
   strangler-fig approach is that the old app is the fallback until the new
   one has been used on real work.

2. **Build the client** (only if it was changed since the last commit):

   ```bash
   cd web && npm ci && npm run build        # needs Node; the install does not
   ```

3. **Put the files in place.** From the tree that holds `install.sh`:

   ```bash
   cp <this>/installer/envs/veda-ui.pip.txt installer/envs/
   cp <this>/installer/envs/veda-ui.yml     installer/envs/
   cp <this>/installer/lib/launcher.sh      installer/lib/
   cp <this>/tools/capture_screens.py       tools/
   git apply --stat <this>/installer/cutover.patch   # read it
   git apply         <this>/installer/cutover.patch
   ```

4. **Rebuild the app environment.** This is the only destructive step, and
   it only touches `veda-ui`:

   ```bash
   ./install.sh --from envs --only-env veda-ui --force
   ```

   The four specialist environments need no changes (§27.1) and should not
   be rebuilt: `veda-tools`, `veda-ifn` and `veda-il2` hold scikit-learn
   pins that exist to keep pickled forests loadable, and rebuilding them is
   the one way to lose that.

5. **Re-point the launcher and check the install:**

   ```bash
   ./install.sh --only launcher
   ./veda-doctor
   ```

6. **Try it before trusting it.** `veda` now serves the new app on the old
   port. Open a real project, walk the fourteen steps, and run something.

7. **Only then:** remove `src/`, `dashboard/`, and the Streamlit screenshots.

### Two things the code cannot do for you

* **Move the project registry.** The list of projects used to default into
  the source tree; it now lives at `$VEDA_HOME/.veda_projects.json`. This
  code will adopt a registry it finds in *its own* tree automatically (it
  copies, never moves), but it will not read the other checkout's — on
  purpose: no code here may name or reach into that tree. So, once:

  ```bash
  cp ~/path/to/streamlit-tree/.veda_projects.json ~/.veda/
  ```

  Without it the new app opens with an empty project list while the
  projects sit in the old checkout, which looks like data loss and is not.

* **Decide about the two bugs still in the Streamlit tree.** Both were found
  by Phase 3's real runs and are fixed here only:
  `seq2logo_runner` looked for `Seq2Logo.py` in a folder neither tree has,
  so no sequence logo was ever produced; and `filtering.summary_frame`
  sorted a 1,650-row tie group with an unstable sort. Written up in
  `PORTED.md`.

---

## 3 · Decision 28.3 — `web/dist/`: tracked

**Option A, the blueprint's recommendation: track the built bundle.**

The question is about the install, not the build. VEDA is installed from a
clone by `./install.sh` on a machine that already has conda environments,
multi-gigabyte model caches and licence-gated tool payloads to sort out; it
has no business also needing Node.js, npm and a working network at that
moment. A tracked bundle keeps the zero-Node guarantee literal. Option B —
the installer fetches a release tarball — needs a release process and a
network, and gives nothing back.

What it costs: about 2.3 MB of minified JS per rebuild, which git cannot
delta-compress. So the bundle is committed **deliberately** — at a release,
or when the client changes in a way somebody is meant to see — and not on
every frontend commit.

The one failure this introduces is a half-committed bundle: `index.html`
names hashed assets that are not there. That is a blank page with a 404 in
the browser console and nothing at all in a terminal, so it is checked in
two places — `veda-doctor` ("web client") and `tests/test_cutover.py`.

---

## 4 · The bug this phase found

Phase 4 reported that **IFNEpitope cannot run on this machine in either
tree**, having seen a real run fail with

```
ValueError: node array from the pickle has an incompatible dtype
```

and read it as the bundled forests predating scikit-learn 1.3. That was
wrong, and the correction matters more than the bug.

`installer/envs/veda-ifn.yml` pins `scikit-learn=1.2.*` precisely so those
forests load, and the installed environment has 1.2.2. The run imported
1.7.2 — out of `~/.local/lib/python3.10/site-packages`, which comes *before*
an environment's own site-packages on `sys.path` and holds 659 packages on
this machine:

```
$ $VEDA_HOME/mamba/envs/veda-ifn/bin/python -c "import sklearn; ..."
1.7.2   ~/.local/lib/python3.10/site-packages/sklearn/__init__.py
$ PYTHONNOUSERSITE=1 ...same command
1.2.2   .../envs/veda-ifn/lib/python3.10/site-packages/sklearn/__init__.py
```

The launcher has exported `PYTHONNOUSERSITE=1` for the whole process tree
all along, so an installed VEDA never had the fault. A development server
started by hand does, and that is where the run was made.

Two fixes, because one of them was not enough:

* `veda/config.py:tool_env()` builds the environment for every tool
  subprocess: `PYTHONNOUSERSITE=1`, the launcher's whole `VEDA_SCRUB_VARS`
  list, and the interpreter's own `bin/` first on PATH. Eleven spawn sites
  use it, and `tests/test_tool_env.py` asserts on the syntax tree that each
  one passes `env=` — building the environment and forgetting to pass it
  looks right in a diff.
* `veda/config.py:DEEPLOC_BIN` now looks for the console script beside the
  UI interpreter before falling back to the bare name `deeploc2`. This is
  why Phase 3 recorded step 5 as "could not be run here": `veda_paths.json`
  records `"deeploc2": ""`, the worker used the bare name, and the bare name
  resolves only when something has already put `veda-ui/bin` on PATH — which
  the launcher does and a development server does not.

  The empty entry has a mundane cause worth writing down, because it will
  recur: `installer/lib/configure.sh` probes
  `$VEDA_MAMBA_ROOT/envs/veda-ui/bin/deeploc2` and falls back to a PATH
  lookup, and on this machine it ran **45 minutes before DeepLoc2 was
  installed** — `veda_paths.json` is stamped `2026-12-01T15:30:10` and the
  console script `16:14:57`. So the probe was right and the answer was
  stale. `./install.sh --only configure` re-records it; the fallback above
  means nothing depends on somebody remembering to.

With both in place, in a development server with no launcher involved:
IFNEpitope predicted 3 of 3 peptides in 0.73 s, and DeepLoc2 localised two
proteins in 15.9 s. Step 5 and step 12 are no longer open.

---

## 5 · What was verified, and what was not

The gate (§19) reads: *`./install.sh --only envs`, `./veda-doctor`,
`veda launch` and `capture_screens.py` all pass on a clean test user with no
Node.js installed.*

**A clean test user was not created.** That needs `useradd` and sudo on
somebody else's workstation, and it is not mine to do. So the gate was run a
different way, and the difference is stated rather than papered over: a
*shadow install* — a `VEDA_HOME` of its own, with the four specialist
environments symlinked to the real ones (read-only) and a **new** `veda-ui`
built from the pinned list. Everything the cutover changes is real in that
run; what is shared is what the cutover does not touch.

| Gate clause | How it was run | Result |
| --- | --- | --- |
| `install.sh --only envs` | Not run: it was declined earlier in the session, and a full `veda-ui` rebuild downloads torch and transformers. **Substitute:** the pinned set installed into a fresh environment on the target interpreter (python 3.10.22, the same one the installer builds), with numpy 1.26.4, pandas 2.3.3 and biopython 1.88 coming from the real `veda-ui`. | All 676 Python tests pass there. The production numpy pin is 1.26 while the development virtualenv has 2.2.6, so this is the first time the suite has run on the version that ships. |
| `./veda-doctor` | The real doctor, patched by `installer/cutover.patch`, against this tree as the application. | **29 passed, 0 failed, 1 unavailable; exit 0, "Installation is healthy."** All five Raghava-lab predictors, NetMHCpan, NetMHCIIpan, GibbsCluster and Seq2Logo ran real predictions on real fixtures. **IFNEpitope 2.0: 3 predictions on scikit-learn 1.2.2** — see §4. The unavailable one is DeepLoc2, which the shadow environment does not have a console script for; it runs in the real one (§4). |
| `veda launch` | The generated launcher, started as `VEDA_PORT=8599 VEDA_OPEN=0 veda-next`. | Serves the SPA at `/` and the API at `/api`: 58 endpoints over 53 paths, the project list, and the client's HTML. |
| `capture_screens.py` | Against that server, driving Chrome over the DevTools Protocol, on the real lab project (6 GB of real output, read in place through a directory of symlinks; nothing copied, nothing written back). | See the run log. The home page, the directory picker, all fourteen step pages and the figure customizer. |
| no Node.js | Not provable without a clean user. What **is** checked: nothing in `install.sh`, `installer/lib/*.sh`, `veda-doctor` or the launcher *invokes* `npm`, `node` or `npx` — the three mentions left are text in a failure hint and a comment — and `web/dist/` is tracked, so a clone has the bundle. | The claim is "nothing in the install path runs Node", which is checkable, rather than "it works on a machine without Node", which is not checkable here. |

Also unchanged and therefore unverified by this phase: the tool payloads,
`install.sh`'s own stages other than preflight, and the four specialist
environments.
