# VEDA

**V**accine **E**pitope **D**iscovery and **A**nalysis — a pipeline for
prioritising candidate epitopes from immunopeptidomics data.

VEDA takes a peptide list (for example FragPipe output), filters it, and runs
it through eleven established prediction tools, keeping the intermediate
results so you can see why a candidate survived or was dropped. It is a
Streamlit application with a browser interface; the prediction tools run as
separate processes in their own pinned environments.

```bash
git clone https://github.com/vedasoham/veda_epitope-discovery.git
cd veda_epitope-discovery
./install.sh
veda
```

> **Status.** VEDA is research software developed for our own work and opened
> up in case it is useful. It is tested on Ubuntu with an x86-64 CPU. Expect
> rough edges, and please open an issue rather than assuming it is you.

## What it does

| Step | Uses | Question it answers |
|:---:|:---:|:---:|
| Upload & filter | — | which peptides and source proteins are worth carrying forward? |
| MHC class-I binding | NetMHCpan 4.2 | will this peptide be presented on class I? |
| MHC class-II binding | NetMHCIIpan 4.3 | and on class II? |
| Motif clustering | GibbsCluster 2.0, Seq2Logo 2.2 | what binding motifs are present? |
| Subcellular localisation | DeepLoc 2.1 | is the source protein surface-exposed or secreted? |
| Protegenicity | Vaxign-ML | does the protein look like a protective antigen? |
| Allergenicity | AlgPred 2.0 | would this peptide risk an allergic response? |
| Toxicity | ToxinPred 2.0 | is it predicted toxic? |
| Cytokine induction | IL2Pred, IL4Pred 2.0, IFNEpitope 2.0 | does it induce IL-2, IL-4 or IFN-γ? |
| Figures | — | publication-ready summaries |

Transmembrane topology via DeepTMHMM is step 6, which you can run either way:
on BioLib's servers, which is much faster but uploads your sequences, or
locally under Docker, which uploads nothing. The step asks which, defaults to
cloud, and will not start a cloud run until you confirm the upload. See
[A note on data](#a-note-on-data).

Every step writes its raw tool output alongside the parsed table, so results
are auditable rather than a black box.

## Requirements

- **Ubuntu or Debian**, x86-64. The prediction tools ship as Linux x86-64
  binaries with no ARM build, so Apple Silicon and ARM servers cannot run them.
- **~25 GB free disk**, **8 GB RAM** or more.
- **sudo**, for a handful of apt packages (`tcsh`, `perl`, `git`, build tools).
- **An NVIDIA GPU is optional.** With a driver, DeepLoc runs on the GPU; without
  one it runs on the CPU, slower. The installer picks the right PyTorch build
  from your driver version and **never installs a driver or CUDA itself**.
- **An existing Anaconda or Miniconda is fine and is left completely alone.**
  VEDA installs its own private micromamba under `~/.veda` and does not touch
  your conda, your environments, or your `~/.condarc`.

Check a machine before installing anything:

```bash
./veda-doctor --system
```

That reports your distro, GPU and the PyTorch build it implies, existing conda
installations, Docker, package names resolved for your release, and anything in
your shell environment that would interfere. It installs nothing.

## Installing

```bash
./install.sh
```

Ten stages, each recorded so an interrupted run resumes where it stopped:
system packages, a private micromamba, five pinned Python environments, the
prediction tools, Docker images, configuration, a `veda` launcher, then
verification that runs every tool against a real input.

Useful flags:

| Flag | Effect |
|---|---|
| `--cpu-only` | force CPU PyTorch even if a GPU is present |
| `--skip-docker` | skip Docker (only Vaxign-ML needs it) |
| `--only <stage>` | run one stage, reusing what exists |
| `--only <stage> --force` | rebuild that stage |
| `--dry-run` | show what would happen |
| `--help` | all options |

[INSTALL.md](INSTALL.md) documents every stage, what gets modified, and
troubleshooting.

## The prediction tools

**VEDA does not bundle any of them.** They belong to their authors, and five
are licensed in a way that forbids redistribution. The installer handles this
in two halves.

**Fetched automatically** — cloned from the authors' own repositories:

| Tool | Licence |
|:---:|:---:|
| [AlgPred 2.0](https://github.com/raghavagps/algpred2) | GPL-3.0 |
| [ToxinPred 2.0](https://github.com/raghavagps/toxinpred2) | GPL-3.0 |
| [IL2Pred](https://github.com/raghavagps/il2pred) | see repository |
| [IL4Pred 2.0](https://github.com/raghavagps/il4pred2) | GPL-3.0 |
| [IFNEpitope 2.0](https://github.com/raghavagps/ifnepitope2) | see repository |
| [Vaxign-ML](https://github.com/VIOLINet/Vaxign-ML-docker) | GPL-3.0 |

**You download these five yourself.** They are free for academic use, but DTU
Health Tech issues a personal, single-use download link after a registration
form, and the licence does not allow us to pass the programs on — so no script
can fetch them for you.

Open each page, complete the form, and choose the **Linux x86-64** build:

| Tool | Download page | Unpacks to | Verified working |
|:---|:---:|:---:|:---:|
| NetMHCpan 4.2 | [DTU NetMHCpan 4.2f Download](https://services.healthtech.dtu.dk/cgi-bin/sw_request?software=netMHCpan&version=4.2&packageversion=4.2f&platform=Linux) | `netMHCpan-4.2/` | **4.2f** |
| NetMHCIIpan 4.3 | [DTU NetMHCIIpan 4.3k Download](https://services.healthtech.dtu.dk/cgi-bin/sw_request?software=netMHCIIpan&version=4.3&packageversion=4.3k&platform=Linux) | `netMHCIIpan-4.3/` | **4.3k** |
| GibbsCluster 2.0 | [DTU GibbsCluster 2.0f Download](https://services.healthtech.dtu.dk/cgi-bin/sw_request?software=gibbscluster&version=2.0&packageversion=2.0f&platform=Linux) | `gibbscluster-2.0/` | **2.0f** |
| Seq2Logo 2.2 | [DTU Seq2Logo 2.2b Download](https://services.healthtech.dtu.dk/cgi-bin/sw_request?software=seq2logo&version=2.2&packageversion=2.2b&platform=all) | `seq2logo-2.2/` | **2.2b** |
| DeepLoc 2.1 | [DTU DeepLoc 2.1 Download](https://services.healthtech.dtu.dk/cgi-bin/sw_request?software=deeploc&version=2.1&packageversion=2.1&platform=All) | `deeploc-2.1.All/` | **2.1** |

### Check what you were sent

The links above pin the exact sub-release through the request form's
`packageversion` parameter, so the right-hand column is a shopping list: follow
the link and you get the build VEDA was verified against, not merely whichever
one is current. Each of those builds passes the test suite shipped in its own
`test/` directory on a clean install.

Should DTU retire one, its download page will serve a newer letter instead. That
usually works; the next section covers it when it does not.

After the tools stage, check what arrived:

```bash
cat resources/tools/netMHCpan-4.2/data/version      # NetMHCpan version 4.2f
cat resources/tools/netMHCIIpan-4.3/data/version    # NetMHCIIpan version 4.3k
ls  resources/tools/gibbscluster-2.0/*.pl           # GibbsCluster-2.0e_SA.pl
```

GibbsCluster 2.0**f** still ships a script named `GibbsCluster-2.0e_SA.pl`. That
is DTU's own version skew, not a bad download.

### When a newer sub-release misbehaves

Two failure modes have been seen. The installer handles both; they are
documented here because each one looks like something else.

**Helper binaries the main binary cannot find.** NetMHCpan 4.2f and NetMHCIIpan
4.3k ship their helpers in `<tool>/Linux_x86_64/bin/`, but the compiled main
binary builds the commands it runs from `$NMHOME` directly — visible with
`strings`:

```
%s/bin/estimate_PCC -p %s/data/all.covered.50peps.pseudo ...
```

so it looks in `<tool>/bin/`, which the archive does not contain. The package
contradicts itself; nothing has "moved". The wrapper still starts, so the run
looks healthy until every prediction fails with:

```
sh: 1: .../netMHCIIpan-4.3/bin/estimate_PCC: not found
```

`./install.sh --only tools` creates the missing `bin -> Linux_x86_64/bin`
symlink for you. By hand it is one command:

```bash
cd resources/tools/netMHCIIpan-4.3 && ln -s Linux_x86_64/bin bin
```

If `Linux_x86_64/bin/` is itself empty or missing the helper, the archive is
incomplete and the download has to be repeated.

**A `TMPDIR` longer than the binary's path buffer.** That buffer is sized per
sub-release: NetMHCpan 4.2b accepted a `TMPDIR` of 63 characters, 4.2f only 33.
Past the limit every prediction dies with:

```
*** buffer overflow detected ***: terminated
```

Only `TMPDIR` counts — the input file may sit at any depth. `./install.sh --only
configure` points these two wrappers at `/tmp` whenever `~/.veda/tmp` would be
too long, so this should not reach you; if you set `TMPDIR` yourself, keep it
short.

Please [open an issue](https://github.com/vedasoham/veda_epitope-discovery/issues)
with the version string when a release fails in some way not described here, so
the table above can be updated.

### Where to put them

Leave the archives as they arrived — **do not unpack or rename them** — drop
them into VEDA's staging directory, and re-run the tools stage:

```bash
mkdir -p ~/.veda/staging
mv ~/Downloads/netMHCpan-4.2*.tar.gz ~/.veda/staging/    # and the others

./install.sh --only tools
```

Do not rename or extract them: the installer finds each archive by name,
unpacks it into `resources/tools/`, rewrites the installation paths baked into
its `tcsh` wrappers and `envfile`s, fixes permissions `tar` did not preserve,
and checks that the data payload arrived and not just the launcher script.
Unpacking by hand skips all of that.

Already extracted one elsewhere? Move or symlink the folder into
`resources/tools/` under the directory name in the table above.

NetMHCpan and NetMHCIIpan carry their scoring matrices in a `data/` directory
*inside* the archive — 190 MB and 125 MB respectively. If a download is
interrupted and that directory is short, the tool prints a single
`Unable to open(r) file .../data/version` and then **exits 0 having predicted
nothing**, which looks like success to anything checking only the exit code.
The installer refuses to count such a tool as installed, and `veda doctor`
reports it by name.

**[resources/tools/DTU_TOOLS.md](resources/tools/DTU_TOOLS.md)** has the
step-by-step version, including what to do when one misbehaves. Budget about
ten minutes, plus however long DTU takes to email the links.

**VEDA runs without them.** The steps they power are greyed out and everything
else works. Add them whenever you like and re-run
`./install.sh --only tools`.

## Using it

```bash
veda                   # start the web interface
veda doctor            # check every tool, running each on a real input
veda doctor --system   # profile the machine
veda paths             # show resolved interpreter and tool paths
veda shell             # a shell inside VEDA's main environment
veda --help
```

Start the app with `veda`, not `streamlit run src/main.py`. The launcher sets
`PYTHONNOUSERSITE=1` and cleans `PATH` and `LD_LIBRARY_PATH` for the
subprocesses; without it, packages in your `~/.local` silently override the
versions VEDA pins.

### A note on data

Every step runs on your machine except one: DeepTMHMM (step 6) in **cloud
mode**, which **uploads your sequences to BioLib's servers**. The step says so
in the interface and will not start a cloud run until you tick a box
confirming it; no other step asks, because no other step sends anything
anywhere.

If you work with unpublished or patient-derived sequences, switch step 6 to
**local mode**, where the same prediction runs under your own Docker daemon and
nothing but app metadata leaves the machine. The two modes gave byte-identical
predictions on the same input when we checked. The trade-off, measured rather
than estimated:

| | Cloud | Local |
|---|---|---|
| Sequences leave the machine | **yes** | no |
| Data moved per run | ~1.4 KB down, <1 KB up | none |
| One-time download | none | **~7.7 GB app image** |
| Needs network every run | **yes** | no (app metadata only) |
| Queue wait | 3-8 minutes typical | none |
| Prediction speed | fast | ~150x slower, CPU-only |
| Needs Docker | no | **yes** |

Note which way the network cost falls. Cloud moves kilobytes per run, so a
slow link barely affects it -- the queue wait is latency, not bandwidth. Local
front-loads the entire network cost into one image pull (about 10 minutes on a
100 Mbps link, closer to two hours on 10 Mbps) and then needs no per-run
transfer at all. A poor connection is an argument *for* cloud per run, and
makes local's one-time cost the part that hurts.

DeepTMHMM itself needs no GPU in either mode: a local run sampled 320 times
with `nvidia-smi` never once held a GPU compute process. Cloud is faster
because BioLib's machine has one, not because the tool requires one.

## What installing changes

Only these paths:

```
~/.veda/                        environments, caches, logs, state
~/.local/bin/veda               launcher symlink
~/.local/share/applications/    desktop entry
<repo>/resources/tools/         the tools themselves
<repo>/veda_paths.json          generated machine-local paths
~/.bashrc                       one guarded PATH line, only if you agree
```

Tool files that are rewritten are backed up next to the original as
`*.veda-orig`. `./uninstall.sh` reverses it, and `./uninstall.sh --all` also
removes the downloaded tools.

## Security

VEDA runs third-party scientific tools on your own machine and has no login of
its own. Two consequences are worth knowing before you run it anywhere but a
trusted desktop.

**The interface listens on every network interface.** `veda` runs
`streamlit run main.py` without `--server.address`, and Streamlit's default is
to bind `0.0.0.0` -- verified on this install: the app answered HTTP 200 on the
machine's LAN address as well as on loopback. There is no authentication, so
anyone who can reach that port can browse your projects, upload files, start
tools, read every result and log, and trigger the DeepTMHMM cloud submission of
your sequences. If the machine is on a shared or untrusted network, bind it to
loopback:

    veda --server.address 127.0.0.1

The same flag is worth putting in a shell alias if you never need remote
access. VEDA does not set it by default because doing so would silently break
anyone who deliberately runs it on one machine and uses it from another.

**The Vaxign-ML step asks for your sudo password.** It is needed only where
your user cannot reach the Docker socket, it is passed to `sudo -S` over the
process's stdin rather than on its command line, and it is never written to any
log -- the activity log redacts anything credential-shaped by field name. It is
still held in the server's memory for the lifetime of the session. If your user
is in the `docker` group, leave the field empty; nothing needs it.

Uploaded file names are reduced to a plain base name before anything is
written, so an upload cannot place a file outside the project directory.

## Known gaps

Honest list, so you do not rediscover these:

- **Stopping a cloud DeepTMHMM run does not cancel it at BioLib.** Step 6's
  Stop button ends the local wait; the remote job runs to completion on their
  side. The interface says so when you press it. Local runs stop for real,
  because stopping the worker stops the container.
- **DeepTMHMM's local mode is slow and bulky, not broken.** It runs the same
  `DTU/DeepTMHMM` app image that cloud mode runs, through pybiolib's own
  `machine="local"`, so it needs Docker and a one-time ~7.7 GB pull, and its
  CPU-only prediction is roughly 150x slower than cloud. Both modes work
  without a BioLib account. `tmhmm_local_worker.py`, an older hand-written
  Docker path, is superseded and unreachable from the interface -- not because
  it fails, but because it cannot fetch its own image: it names one published
  version of the app image by ID, and its fallback repository is inaccessible.
  See the note at the top of that file.
- **The activity log records sessions, not keystrokes.** Everything the app
  does lands in `~/.veda/logs/` as both a JSON-lines event stream and a
  readable text log, and the sidebar's "Activity log" expander shows the run
  history, recent errors and where the files are. Credential-shaped fields are
  redacted when written. Installation history is indexed from the installer's
  own `install-*.log` and `doctor-*.log` rather than duplicated.
- **`veda-doctor` reports `veda_paths.json` missing even on a working
  install.** It looks only in the project directory, while `config.py` also
  accepts the mirrored copy in `$VEDA_HOME`, which is what the installer writes
  second and what an install that has been moved relies on. If every other
  check passes, this one failing on its own does not mean the install is
  broken.
- **The doctor says the DeepTMHMM Docker path "will work" whenever that image
  is cached**, which is true of the superseded worker but says nothing about
  whether you can get the image in the first place. Local mode via step 6
  pulls it for you.
- **`$VEDA_HOME` must be shallow.** The DTU binaries hold their scratch path in
  a 64-byte buffer: 63 characters works, 64 aborts with
  `*** buffer overflow detected ***`. The installer refuses to proceed
  otherwise. The default `~/.veda` is 15 characters.
- **x86-64 only**, as above.
- **IL4Pred 2.0 only scores peptides of 9-22 amino acids.** That is the range
  it was trained on, and it enforces it strictly: a single sequence outside the
  range makes it reject the *whole* input file with
  `Invalid sequence length N` and write no results, rather than skipping the
  offending record the way the other predictors do. Step 11 therefore filters
  the input to 9-22 aa before running and reports how many sequences it
  dropped. Feed it peptides, not whole proteins.
- The Vaxign-ML image name is inconsistent in one code path; the installer
  pulls the image the workers use.

### Three different scikit-learn versions, on purpose

If you look inside `~/.veda/mamba/envs` and wonder why the pins disagree: the
bundled model files were pickled across six years of scikit-learn releases,
and version 1.3 changed the decision-tree node struct so that a forest cannot
cross that boundary in either direction.

| Environment | scikit-learn | Tools (and the version that pickled their models) |
|:---|:---:|:---|
| `veda-tools` | 1.2 | AlgPred2 (0.19.2), ToxinPred2 (0.22), IL4Pred2 (0.24.1) |
| `veda-ifn` | 1.2 | IFNEpitope2 (0.24.1) |
| `veda-il2` | 1.5 | IL2Pred (1.5.2) |

Please do not consolidate these onto one version — there is no single version
that works, and the failure mode is quiet. A tool with the wrong scikit-learn
still imports, still prints its banner and still answers `--help`; it fails
only when it tries to load its model:

```
ValueError: node array from the pickle has an incompatible dtype
```

The installer asserts all three versions on every run and repairs them in
place, and verification runs a real prediction through each tool rather than
checking that it responds to `-h`.

## Authors

VEDA was developed at **Gujarat Biotechnology University**.

|AUTHOR|CONTRIBUTION |
|:---|:---|
| Soham Bhatt | Development and Maintenance |
| Arpita Tiwari | Conceptualization and Testing |
| Dr Dhaval Patel | Bioinformatics Expert |
| Dr Ritesh Kumar | Domain Expert |

## Citing

VEDA orchestrates other people's methods. **Please cite the tools you actually
used** alongside VEDA — each has its own paper, linked from its repository or
its DTU service page. A prediction in your figure is their work.

## Licence

[MIT](LICENSE). Copyright © 2026 Soham Bhatt, Arpita Tiwari, Dr Dhaval Patel,
Dr Ritesh Kumar, and Gujarat Biotechnology University.

Use it, change it, build on it, commercially or otherwise; just keep the
copyright notice. There is no warranty.

This covers VEDA's own code only. The prediction tools are separate programs
under their own licences, invoked as subprocesses and never redistributed
here, so their terms do not constrain this one — five of them are licensed by
DTU Health Tech to a named individual and must not be passed on. See
[resources/tools/DTU_TOOLS.md](resources/tools/DTU_TOOLS.md).

## Contributing

Issues and pull requests welcome. Useful things to include in a bug report:

```bash
./veda-doctor --system > system-report.txt
./veda-doctor -v       > doctor.txt
```

Those two files describe the machine and every component, which is usually
enough to tell a VEDA bug from a tool or environment problem. Please do not
attach tool binaries or research data.
