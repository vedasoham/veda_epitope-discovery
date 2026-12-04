"""What project_data.json is allowed to say about a run.

The file is the record of what was done to a dataset, so the property that
matters is not that it is written but that it cannot be rewritten by looking
at it. These tests pin that: a launch record survives any number of redraws,
and the completion path never invents an input it did not see.
"""

import json
from pathlib import Path

import config


def read(project):
    return json.loads((project / config.PROJECT_METADATA_FILENAME).read_text())


def test_launch_records_what_the_run_was_given(tmp_path):
    config.record_run_start(
        tmp_path, "gibbscluster",
        inputs={"input_file": "/data/peptide.fasta"},
        parameters={"clusters": 7, "motif_len": 11})

    entry = read(tmp_path)["gibbscluster"]
    assert entry["inputs"] == {"input_file": "/data/peptide.fasta"}
    assert entry["parameters"] == {"clusters": 7, "motif_len": 11}
    assert entry["state"] == "running"
    assert entry["started"] == entry["timestamp"]
    assert entry["outputs"] == {}


def test_finishing_keeps_the_launch_record(tmp_path):
    """The whole point: completion adds, it does not revise."""
    config.record_run_start(
        tmp_path, "gibbscluster",
        inputs={"input_file": "/data/peptide.fasta"},
        parameters={"clusters": 7, "motif_len": 11})
    config.record_run_finish(
        tmp_path, "gibbscluster",
        outputs={"output_dir": "/data/gibbscluster"},
        parameters={"elapsed_seconds": "2.83"})

    entry = read(tmp_path)["gibbscluster"]
    assert entry["inputs"] == {"input_file": "/data/peptide.fasta"}
    assert entry["parameters"]["clusters"] == 7        # not clobbered
    assert entry["parameters"]["elapsed_seconds"] == "2.83"
    assert entry["outputs"] == {"output_dir": "/data/gibbscluster"}
    assert entry["state"] == "completed"


def test_redrawing_a_finished_step_changes_nothing(tmp_path):
    """Viewing a completed step used to move its timestamp every draw.

    The old code called update_project_metadata from the branch that renders
    results, so each page draw rewrote the record with the widgets' current
    values. This is the regression test for that.
    """
    config.record_run_start(tmp_path, "gibbscluster",
                            inputs={"input_file": "/data/peptide.fasta"},
                            parameters={"clusters": 7})
    config.record_run_finish(tmp_path, "gibbscluster",
                             outputs={"output_dir": "/data/out"})
    after_first = read(tmp_path)

    for _ in range(5):                       # five more page draws
        config.record_run_finish(
            tmp_path, "gibbscluster",
            outputs={"output_dir": "/somewhere/else"},
            parameters={"clusters": 5})      # the slider's default

    assert read(tmp_path) == after_first


def test_a_rerun_supersedes_the_old_record(tmp_path):
    config.record_run_start(tmp_path, "gibbscluster",
                            inputs={"input_file": "/data/peptide.fasta"},
                            parameters={"clusters": 7})
    config.record_run_finish(tmp_path, "gibbscluster",
                             outputs={"output_dir": "/data/out"})

    config.record_run_start(tmp_path, "gibbscluster",
                            inputs={"input_file": "/data/SB_peptides.fasta"},
                            parameters={"clusters": 3})
    entry = read(tmp_path)["gibbscluster"]
    assert entry["inputs"] == {"input_file": "/data/SB_peptides.fasta"}
    assert entry["parameters"] == {"clusters": 3}
    assert entry["state"] == "running"
    assert entry["outputs"] == {}            # the old run's outputs are gone
    assert "finished" not in entry or entry.get("state") == "running"


def test_finishing_without_a_launch_invents_no_inputs(tmp_path):
    """A result from before this was tracked, or from another process.

    Saying nothing about the inputs is correct; guessing them from whatever
    the page currently shows is how the old code produced a NetMHCpan run
    recorded as using no alleles.
    """
    config.record_run_finish(tmp_path, "deeploc2",
                             outputs={"output_csv": "/data/results.csv"})
    entry = read(tmp_path)["deeploc2"]
    assert entry["inputs"] == {}
    assert entry["started"] is None
    assert entry["outputs"] == {"output_csv": "/data/results.csv"}
    assert entry["state"] == "completed"


def test_other_steps_are_untouched(tmp_path):
    config.record_run_start(tmp_path, "netmhcpan", inputs={"a": 1})
    config.record_run_start(tmp_path, "deeploc2", inputs={"b": 2})
    config.record_run_finish(tmp_path, "deeploc2", outputs={"c": 3})

    data = read(tmp_path)
    assert data["netmhcpan"]["inputs"] == {"a": 1}
    assert data["netmhcpan"]["state"] == "running"
    assert set(data) == {"netmhcpan", "deeploc2"}


def test_paths_and_sets_survive_the_json_round_trip(tmp_path):
    """Workers are launched with Path objects and allele sets."""
    config.record_run_start(
        tmp_path, "netmhcpan",
        inputs={"input_file": Path("/data/input_clean.fasta")},
        parameters={"alleles": {"HLA-B*07:02", "HLA-A*02:01"}, "threads": 4})

    entry = read(tmp_path)["netmhcpan"]
    assert entry["inputs"]["input_file"] == "/data/input_clean.fasta"
    assert entry["parameters"]["alleles"] == ["HLA-A*02:01", "HLA-B*07:02"]
    assert entry["parameters"]["threads"] == 4


def test_a_corrupt_file_does_not_lose_the_new_record(tmp_path):
    (tmp_path / config.PROJECT_METADATA_FILENAME).write_text("{not json")
    config.record_run_start(tmp_path, "netmhcpan", inputs={"a": 1})
    assert read(tmp_path)["netmhcpan"]["inputs"] == {"a": 1}


def test_existing_records_keep_working(tmp_path):
    """Projects written before this change have no `state` key."""
    legacy = {"gibbscluster": {"timestamp": "2026-08-29T15:03:44",
                               "inputs": {"input_file": "/old/peptide.fasta"},
                               "outputs": {}, "parameters": {"clusters": 5}}}
    (tmp_path / config.PROJECT_METADATA_FILENAME).write_text(json.dumps(legacy))

    config.record_run_finish(tmp_path, "gibbscluster",
                             outputs={"output_dir": "/old/gibbscluster"})
    entry = read(tmp_path)["gibbscluster"]
    # The legacy inputs are left as they were -- wrong or not, this is not
    # the code that gets to decide they changed.
    assert entry["inputs"] == {"input_file": "/old/peptide.fasta"}
    assert entry["state"] == "completed"


# --- where the licensed tools are found --------------------------------------

def test_tools_root_prefers_the_installer_record(tmp_path, monkeypatch):
    """The payloads are gitignored, so they are not in whichever checkout runs.

    Building the paths from PROJECT_ROOT meant only the one checkout the
    installer had been pointed at could run anything; a second clone found
    no tools while `veda doctor` still called them installed.
    """
    recorded = tmp_path / "elsewhere" / "tools"
    recorded.mkdir(parents=True)
    monkeypatch.setattr(config, "VEDA_PATHS", {"tools_dir": str(recorded)})
    assert config._resolve_tools_root() == recorded


def test_tools_root_falls_back_to_the_checkout(monkeypatch):
    """A hand-made layout really does keep the tools beside the code."""
    monkeypatch.setattr(config, "VEDA_PATHS", {})
    assert config._resolve_tools_root() == config.PROJECT_ROOT / "resources/tools"


def test_a_stale_tools_dir_is_ignored(monkeypatch):
    """Pointing at a directory that no longer exists must not win."""
    monkeypatch.setattr(config, "VEDA_PATHS",
                        {"tools_dir": "/nonexistent/veda/tools"})
    assert config._resolve_tools_root() == config.PROJECT_ROOT / "resources/tools"
