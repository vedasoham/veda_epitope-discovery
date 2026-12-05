"""Every step's Stop button reaches the tool it is stopping.

The Stop button writes a `STOP` file into the step's working directory and
the worker is what has to notice. Six of the seven tool steps never passed
that path to their worker at all, and the workers would not have looked at
it if they had: each ran its tool with one blocking `subprocess.run()`.
The button therefore did nothing visible, the run finished normally, and
the status flipped to "stopped" afterwards.

These tests are about the plumbing -- that the path arrives at the place
that can act on it. `test_cancel.py` covers whether acting on it works.
"""

import inspect

import pytest

from backend import pipeline
from backend.services import cancel
from backend.workers import (algpred_worker, deeploc_worker,
                             gibbscluster_worker, ifnepitope_worker,
                             il2pred_worker, il4pred_worker, netmhc_worker,
                             toxinpred_worker, vaxign_worker)

#: Everything a pipeline step can be told to run. `main.render_tool_step`
#: passes `stop_file` to whichever of these a step names, so a runner that
#: does not accept it is a TypeError at launch rather than a silent miss.
RUNNERS = {
    "pipeline.run_mhc": pipeline.run_mhc,
    "pipeline.run_deeptmhmm": pipeline.run_deeptmhmm,
    "pipeline.run_algpred": pipeline.run_algpred,
    "pipeline.run_toxinpred": pipeline.run_toxinpred,
    "pipeline.run_il2pred": pipeline.run_il2pred,
    "pipeline.run_il4pred": pipeline.run_il4pred,
    "pipeline.run_ifnepitope": pipeline.run_ifnepitope,
    "netmhc_worker.run": netmhc_worker.run,
    "algpred_worker.run": algpred_worker.run,
    "toxinpred_worker.run": toxinpred_worker.run,
    "il2pred_worker.run": il2pred_worker.run,
    "il4pred_worker.run": il4pred_worker.run,
    "ifnepitope_worker.run": ifnepitope_worker.run,
    "deeploc_worker.run": deeploc_worker.run,
    "gibbscluster_worker.run": gibbscluster_worker.run,
    "vaxign_worker.run": vaxign_worker.run,
}


@pytest.mark.parametrize("name", sorted(RUNNERS))
def test_every_runner_accepts_a_stop_file(name):
    assert "stop_file" in inspect.signature(RUNNERS[name]).parameters


# --- the path reaches the subprocess ----------------------------------------

#: The five tools that are one blocking call to a Raghava script. Each entry
#: is the worker module and the keyword arguments its `run` needs beyond the
#: input and output paths.
SIMPLE_WORKERS = [
    ("algpred", algpred_worker, {}),
    ("toxinpred", toxinpred_worker, {}),
    ("il2pred", il2pred_worker, {}),
    ("il4pred", il4pred_worker, {}),
    ("ifnepitope", ifnepitope_worker, {}),
    ("deeploc", deeploc_worker, {}),
]


class FakeResult:
    """What cancel.run returns, for a tool that was not really run."""

    def __init__(self):
        self.returncode = 0
        self.stdout = ""
        self.stderr = ""
        self.cancelled = False


@pytest.mark.parametrize("label,module,extra", SIMPLE_WORKERS,
                         ids=[s[0] for s in SIMPLE_WORKERS])
def test_the_worker_hands_the_stop_file_to_the_subprocess(
        label, module, extra, tmp_path, monkeypatch):
    """The regression this guards: a worker that ignores its own argument."""
    seen = {}

    def fake_run(cmd, stop_file=None, **kwargs):
        seen["stop_file"] = stop_file
        return FakeResult()

    monkeypatch.setattr(module.cancel, "run", fake_run)

    fasta = tmp_path / "in.fasta"
    fasta.write_text(">p1\nKLVAFSMTY\n")
    stop = tmp_path / "STOP"

    module.run(fasta_path=fasta, output_dir=tmp_path,
               log_file=tmp_path / f"{label}.log", stop_file=stop, **extra)

    assert seen.get("stop_file") == stop, (
        f"{label} never passed its stop file to the subprocess")


def test_a_worker_told_to_stop_reports_failure_not_success(
        tmp_path, monkeypatch):
    """A stopped run is not a finished one.

    The distinction matters because a killed tool exits non-zero with
    partial output. Reporting that as a failure would put a red error on the
    page for something the user asked for, and reporting it as success would
    claim results that are not there.
    """
    cancelled = FakeResult()
    cancelled.cancelled = True
    cancelled.returncode = -15
    monkeypatch.setattr(algpred_worker.cancel, "run",
                        lambda *a, **k: cancelled)

    fasta = tmp_path / "in.fasta"
    fasta.write_text(">p1\nKLVAFSMTY\n")
    result = algpred_worker.run(fasta_path=fasta, output_dir=tmp_path,
                                log_file=tmp_path / "a.log",
                                stop_file=tmp_path / "STOP")
    assert result is False


# --- the batched MHC runner -------------------------------------------------

def test_netmhc_worker_does_not_start_a_chunk_once_stopped(
        tmp_path, monkeypatch):
    """Queued work is abandoned, not merely interrupted.

    One batch is a whole pass over every selected allele, so a stop that
    only took effect between batches could sit for minutes. The worker runs
    the alleles in chunks; none of them may start after the file appears.
    """
    started = []

    def fake_run(cmd, stop_file=None, **kwargs):
        started.append(cmd)
        return FakeResult()

    monkeypatch.setattr(netmhc_worker.cancel, "run", fake_run)

    pep = tmp_path / "in_pep.txt"
    pep.write_text("KLVAFSMTY\nGILGFVFTL\n")
    tool = tmp_path / "netMHCpan"
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)
    stop = tmp_path / "STOP"
    stop.write_text("stop")               # stopped before it begins

    result = netmhc_worker.run(
        fasta_path=pep, output_dir=tmp_path,
        alleles="HLA-A02:01,HLA-B07:02", tool_path=tool,
        tool_home=tmp_path, max_jobs=2,
        log_file=tmp_path / "netmhc.log", stop_file=stop)

    assert result is False
    assert started == [], "a chunk was launched after Stop was pressed"
