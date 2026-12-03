"""System telemetry, and the Docker readiness probe.

Both touch the machine, so these assert shapes and contracts rather than
values: that a reading has the fields the UI and the planned WebSocket both
expect, that an absent sensor or an absent GPU is None rather than an
exception, and that the probe's cache actually caches.
"""

import time

import pytest

from backend.services import docker_probe, telemetry


# --- telemetry --------------------------------------------------------------

def test_sample_has_the_fields_the_consumers_expect():
    reading = telemetry.sample(interval=0.0)
    assert set(reading) >= {"cpu_pct", "cpu_count", "memory", "process",
                            "temperature_c", "gpu"}
    assert 0 <= reading["cpu_pct"] <= 100 * (reading["cpu_count"] or 1)
    assert reading["cpu_count"] >= 1


def test_memory_reading_is_coherent():
    mem = telemetry.sample(interval=0.0)["memory"]
    assert mem["total_gb"] > 0
    assert 0 <= mem["used_gb"] <= mem["total_gb"]
    assert 0 <= mem["pct"] <= 100


def test_process_memory_counts_children_separately():
    proc = telemetry.process_memory()
    assert proc["app_mb"] > 0
    assert proc["children_mb"] >= 0
    assert proc["total_mb"] == pytest.approx(
        proc["app_mb"] + proc["children_mb"])


def test_disk_is_only_reported_when_asked(tmp_path):
    assert "disk" not in telemetry.sample(interval=0.0)
    reading = telemetry.sample(path=tmp_path, interval=0.0)
    assert reading["disk"]["total_gb"] > 0
    assert 0 <= reading["disk"]["used_pct"] <= 100


def test_absent_sensors_are_none_not_an_exception(monkeypatch):
    """Laptops, VMs and containers often have no readable sensor."""
    monkeypatch.setattr(telemetry.psutil, "sensors_temperatures",
                        lambda: {})
    assert telemetry.cpu_temperature() is None

    def explode():
        raise RuntimeError("no sensors here")
    monkeypatch.setattr(telemetry.psutil, "sensors_temperatures", explode)
    assert telemetry.cpu_temperature() is None


def test_temperature_prefers_the_die_sensor(monkeypatch):
    class Entry:
        def __init__(self, current):
            self.current = current

    monkeypatch.setattr(telemetry.psutil, "sensors_temperatures",
                        lambda: {"acpitz": [Entry(31.0)],
                                 "coretemp": [Entry(58.0)]})
    assert telemetry.cpu_temperature() == 58.0


def test_zero_readings_are_skipped(monkeypatch):
    """A sensor reporting 0 degrees is a sensor that is not reporting."""
    class Entry:
        def __init__(self, current):
            self.current = current

    monkeypatch.setattr(telemetry.psutil, "sensors_temperatures",
                        lambda: {"coretemp": [Entry(0.0), Entry(47.5)]})
    assert telemetry.cpu_temperature() == 47.5


def test_no_nvidia_smi_means_no_gpu(monkeypatch):
    monkeypatch.setattr(telemetry.shutil, "which", lambda name: None)
    assert telemetry.gpu() is None


def test_gpu_fields_are_parsed(monkeypatch):
    class Result:
        returncode = 0
        stdout = "NVIDIA GeForce RTX 3090, 37, 2048, 24576, 54\n"

    monkeypatch.setattr(telemetry.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(telemetry.subprocess, "run",
                        lambda *a, **k: Result())
    gpu = telemetry.gpu()
    assert gpu["name"] == "NVIDIA GeForce RTX 3090"
    assert gpu["util_pct"] == 37
    assert gpu["memory_total_mb"] == 24576
    assert gpu["temperature_c"] == 54


def test_a_wedged_nvidia_smi_does_not_propagate(monkeypatch):
    monkeypatch.setattr(telemetry.shutil, "which", lambda name: "/usr/bin/" + name)

    def timeout(*a, **k):
        raise TimeoutError("nvidia-smi hung")
    monkeypatch.setattr(telemetry.subprocess, "run", timeout)
    assert telemetry.gpu() is None


# --- docker probe -----------------------------------------------------------

def test_missing_docker_binary(monkeypatch):
    docker_probe.clear_cache()
    monkeypatch.setattr(docker_probe.shutil, "which", lambda name: None)

    readiness = docker_probe.deeptmhmm_readiness("example/image")
    assert readiness.ok is False
    assert "docker" in readiness.reason.lower()
    assert readiness.image_present is False


def test_unpacks_as_the_old_four_tuple(monkeypatch):
    """Step 6 still writes `ok, reason, present, size = ...`."""
    docker_probe.clear_cache()
    monkeypatch.setattr(docker_probe.shutil, "which", lambda name: None)

    ok, reason, present, size = docker_probe.deeptmhmm_readiness("example/image")
    assert (ok, present, size) == (False, False, None)
    assert isinstance(reason, str)


def test_daemon_down_reports_its_last_line(monkeypatch):
    docker_probe.clear_cache()
    monkeypatch.setattr(docker_probe.shutil, "which", lambda n: "/usr/bin/docker")

    class Down:
        returncode = 1
        stdout = ""
        stderr = ("Client: ...\n"
                  "Cannot connect to the Docker daemon at unix:///var/run/docker.sock.\n")

    monkeypatch.setattr(docker_probe.subprocess, "run", lambda *a, **k: Down())
    readiness = docker_probe.deeptmhmm_readiness("example/image")
    assert readiness.ok is False
    assert "Cannot connect" in readiness.reason


def test_image_presence_and_size_are_read(monkeypatch):
    docker_probe.clear_cache()
    monkeypatch.setattr(docker_probe.shutil, "which", lambda n: "/usr/bin/docker")

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)

        class Out:
            returncode = 0
            stderr = ""
            stdout = ("27.3.1\n" if "info" in cmd
                      else "biolib/dtu-deeptmhmm\t7.72GB\n")
        return Out()

    monkeypatch.setattr(docker_probe.subprocess, "run", fake_run)
    readiness = docker_probe.deeptmhmm_readiness("biolib/dtu-deeptmhmm")

    assert readiness.ok is True
    assert readiness.reason == "Docker 27.3.1"
    assert readiness.image_present is True
    assert readiness.image_size == "7.72GB"
    assert len(calls) == 2


def test_the_cache_stops_it_shelling_out_every_draw(monkeypatch):
    docker_probe.clear_cache()
    monkeypatch.setattr(docker_probe.shutil, "which", lambda n: None)

    probes = []
    real = docker_probe._probe
    monkeypatch.setattr(docker_probe, "_probe",
                        lambda prefix: probes.append(prefix) or real(prefix))

    for _ in range(5):
        docker_probe.deeptmhmm_readiness("example/image")
    assert len(probes) == 1

    docker_probe.deeptmhmm_readiness("example/image", force=True)
    assert len(probes) == 2


def test_an_expired_entry_is_re_probed(monkeypatch):
    docker_probe.clear_cache()
    monkeypatch.setattr(docker_probe.shutil, "which", lambda n: None)

    first = docker_probe.deeptmhmm_readiness("example/image", ttl=60)
    first.checked_at -= 120                     # pretend two minutes passed
    second = docker_probe.deeptmhmm_readiness("example/image", ttl=60)
    assert second is not first


def test_each_image_is_cached_separately(monkeypatch):
    docker_probe.clear_cache()
    monkeypatch.setattr(docker_probe.shutil, "which", lambda n: None)

    a = docker_probe.deeptmhmm_readiness("image/one")
    b = docker_probe.deeptmhmm_readiness("image/two")
    assert a is not b
    assert docker_probe.deeptmhmm_readiness("image/one") is a
