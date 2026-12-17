"""The live transports: SSE for a step, WebSocket for telemetry.

These are the parts that cannot be proved by a unit test of the thing
underneath, because what they are for is the wire. A JobManager that
publishes correctly and an endpoint that never flushes look identical until
somebody opens a browser.
"""

import asyncio
import json
import time

import pytest
from starlette.testclient import TestClient

from veda.services import cancel, runstatus


def sse_events(text):
    """Parse an SSE body into [(event, data), ...].

    Written out rather than pulled from a library on purpose: the framing is
    part of the contract being tested, and a parser that shares code with
    the producer would agree with it whatever it emitted.
    """
    out = []
    event, data = None, []
    for line in text.split("\n"):
        line = line.rstrip("\r")
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].strip())
        elif not line:
            if event or data:
                out.append((event, "\n".join(data)))
            event, data = None, []
    if event or data:
        out.append((event, "\n".join(data)))
    return out


async def make_project(client, directory, name="Streamed"):
    r = await client.post("/api/projects",
                          json={"name": name, "directory": str(directory)})
    assert r.status_code == 201, r.text
    return r.json()


# --- step state ---------------------------------------------------------------

async def test_a_step_that_never_ran_is_idle(client, project_dir):
    created = await make_project(client, project_dir)
    r = await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan/state")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "idle"
    assert body["progress"]["pct"] is None


async def test_state_reads_a_status_file_left_by_a_previous_server(
        client, project_dir):
    """The whole point of writing the file: a restart does not lose the run."""
    created = await make_project(client, project_dir)
    step = project_dir / "netmhcpan"
    step.mkdir()
    (step / "status.txt").write_text(runstatus.completed_line(42.5))

    body = (await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan/state")).json()
    assert body["status"] == "completed"
    assert body["elapsed"] == 42.5
    assert body["source"] == "file"


async def test_an_orphaned_run_is_healed_on_being_asked_about(
        client, project_dir):
    """Otherwise the step shows an in-progress view that can never finish."""
    created = await make_project(client, project_dir)
    step = project_dir / "netmhcpan"
    step.mkdir()
    (step / "status.txt").write_text("running:999999:3:10:2")

    body = (await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan/state")).json()
    assert body["status"] == "stopped"
    assert body["source"] == "healed"
    assert (step / "status.txt").read_text() == "stopped"


async def test_a_missing_project_gates_the_run_button_with_a_sentence(
        client, tmp_path):
    """The client shows the server's words, not its own paraphrase."""
    directory = tmp_path / "gone" / "run"
    directory.mkdir(parents=True)
    (directory / "peptide.fasta").write_text(">S\nMKTAYIAKQR\n")
    created = await make_project(client, directory)

    import shutil
    shutil.rmtree(tmp_path / "gone")

    body = (await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan/state")).json()
    assert body["gate_reason"]
    assert "Locate" in body["gate_reason"]


async def test_a_fresh_project_is_gated_on_its_missing_input(client, project_dir):
    """The gate names the file, because that is the part a user can act on."""
    created = await make_project(client, project_dir)
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan/state")).json()
    assert "peptide.fasta is not in this project yet" in body["gate_reason"]


async def test_the_gate_clears_once_the_input_is_there(client, project_dir):
    """And does not then invent a reason about a parameter nobody sent.

    This asserted the opposite until 2026-12-10, and the assertion was the
    bug: `/state` is asked without parameters -- they are held in the
    client until Run -- so a gate that judged them reported "Choose at
    least one allele." however many were chosen. Both MHC steps and
    DeepTMHMM had a Run button that could never enable.
    """
    created = await make_project(client, project_dir)
    (project_dir / "peptide.fasta").write_text(">p1\nSIINFEKLGG\n")
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan/state")).json()
    assert body["gate_reason"] is None


async def test_the_state_never_guesses_at_a_parameter(client, project_dir):
    """DeepTMHMM had the same dead button, for the same reason.

    This asserts the symptom is gone, not the mechanism: the state is
    answered without parameters, so neither the consent box nor the mode it
    depends on is known and nothing about either is reported.
    """
    created = await make_project(client, project_dir)
    (project_dir / "master_proteins.fasta").write_text(">p1\n" + "A" * 40 + "\n")
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/deeptmhmm/state")).json()
    assert body["gate_reason"] is None


async def test_a_cloud_run_is_refused_without_consent_even_if_unasked(
        client, project_dir):
    """The one gate that protects something other than a wasted run.

    Cloud mode uploads the sequences to BioLib. Consent is now declared on
    the parameter rather than hand-written into the gate, and it only
    applies in cloud mode -- so this runs the case where a caller sends no
    parameters at all and relies on `coerce` filling `machine` with its
    "cloud" default. If that ever stopped happening, the consent check
    would be skipped rather than failed, which is the quiet direction.
    """
    created = await make_project(client, project_dir)
    (project_dir / "master_proteins.fasta").write_text(">p1\n" + "A" * 40 + "\n")
    r = await client.post(
        f"/api/projects/{created['id']}/steps/deeptmhmm/run",
        json={"input": "master_proteins.fasta", "params": {}})
    assert r.status_code == 422
    assert "sends these sequences to BioLib" in r.json()["detail"]


async def test_a_run_without_its_required_parameter_is_still_refused(
        client, project_dir):
    """The half that matters. The button is a courtesy; this is the rule."""
    created = await make_project(client, project_dir)
    (project_dir / "peptide.fasta").write_text(">p1\nSIINFEKLGG\n")
    r = await client.post(
        f"/api/projects/{created['id']}/steps/netmhcpan/run",
        json={"input": "peptide.fasta", "params": {"alleles": []}})
    assert r.status_code == 422
    assert "Choose at least one allele." in r.json()["detail"]


async def test_the_sentence_the_button_uses_is_the_one_the_run_refuses_with(
        client):
    """One string, not two that drifted.

    The client cannot ask the server to judge its parameters, so it shows
    `required_reason` itself. That only stays honest while the refusal
    quotes the same object.
    """
    body = (await client.get("/api/steps")).json()
    step = next(s for s in body if s["key"] == "netmhcpan")
    alleles = next(p for p in step["params"] if p["name"] == "alleles")
    assert alleles["required_reason"] == "Choose at least one allele."


async def test_stopping_a_step_that_is_not_running_is_not_an_error(
        client, project_dir):
    created = await make_project(client, project_dir)
    r = await client.post(
        f"/api/projects/{created['id']}/steps/netmhcpan/stop")
    assert r.status_code == 200


# --- the log drawer -----------------------------------------------------------

async def test_the_log_is_served_for_a_finished_run(client, project_dir):
    """The rule that matters: the log exists, so it is shown.

    This is exactly when somebody who has just been told "the run failed,
    check the logs" needs it. A drawer that empties when the job ends is
    useless to them.
    """
    created = await make_project(client, project_dir)
    step = project_dir / "netmhcpan"
    step.mkdir()
    (step / "NetMHCpan.log").write_text(
        "Starting batched NetMHCpan\nTotal batches: 3\n[OK] Finished\n")

    r = await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan/log",
        params={"follow": False})
    assert r.status_code == 200
    lines = [d for e, d in sse_events(r.text) if e == "line"]
    assert "Total batches: 3" in lines
    assert "[OK] Finished" in lines


async def test_the_log_of_a_step_that_never_ran_is_empty_not_a_404(
        client, project_dir):
    created = await make_project(client, project_dir)
    r = await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan/log",
        params={"follow": False})
    assert r.status_code == 200
    assert [d for e, d in sse_events(r.text) if e == "line"] == []


async def test_the_log_tails_the_end_not_the_beginning(client, project_dir):
    """A NetMHC log runs to tens of megabytes and nobody reads line one."""
    created = await make_project(client, project_dir)
    step = project_dir / "netmhcpan"
    step.mkdir()
    body = "\n".join(f"line {i}" for i in range(5000))
    (step / "NetMHCpan.log").write_text(body)

    r = await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan/log",
        params={"follow": False, "tail_bytes": 200})
    lines = [d for e, d in sse_events(r.text) if e == "line"]
    assert lines, "nothing came back"
    assert "line 4999" in lines
    assert "line 0" not in lines


# --- step events --------------------------------------------------------------

async def test_events_send_the_current_state_immediately(client, project_dir):
    """A client subscribing mid-run must not sit blank until the next tick."""
    created = await make_project(client, project_dir)
    r = await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan/events")
    assert r.status_code == 200
    events = sse_events(r.text)
    assert events[0][0] == "state"
    assert json.loads(events[0][1])["status"] == "idle"


async def test_events_close_when_there_is_nothing_running(client, project_dir):
    """Holding the connection open would read as a stall."""
    created = await make_project(client, project_dir)
    r = await asyncio.wait_for(
        client.get(f"/api/projects/{created['id']}/steps/netmhcpan/events"),
        timeout=5)
    assert r.status_code == 200


async def test_a_live_job_streams_progress(client, app, project_dir):
    """The gate's "stream live telemetry", for a step."""
    created = await make_project(client, project_dir)
    step = project_dir / "netmhcpan"
    step.mkdir()
    gate = {"go": False}

    def work(progress_callback, stop_file):
        progress_callback("running", 1, 4, 1)
        while not gate["go"]:
            time.sleep(0.01)
        return True

    app.state.jobs.bind_loop(asyncio.get_running_loop())
    app.state.jobs.start(
        created["id"], "netmhcpan", work,
        log_path=step / "netmhcpan.log",
        status_path=step / "status.txt",
        stop_file=step / "STOP")
    try:
        await asyncio.sleep(0.1)
        body = (await client.get(
            f"/api/projects/{created['id']}/steps/netmhcpan/state")).json()
        assert body["source"] == "live"
        assert body["status"] == "running"
        assert body["progress"]["pct"] == 25.0
    finally:
        gate["go"] = True


async def test_the_fetch_detail_reaches_the_browser(client, app, project_dir):
    """Step 1's UniProt fetch rides the same SSE stream as every step.

    A bar reading "431 of 1,815" while the network has stalled looks exactly
    like a bar about to move. The accession in flight and the transfer speed
    are what tell those apart, so they go on the progress event -- and not
    into `status.txt`, which is a fixed five-field contract with every
    project folder the Streamlit app wrote.
    """
    created = await make_project(client, project_dir)
    gate = {"go": False}

    def work(progress_callback, stop_file):
        progress_callback("running", 431, 1815, 1,
                          {"uniprot_id": "P0DQD2", "speed_kbs": 12.5})
        while not gate["go"]:
            time.sleep(0.01)
        return True

    app.state.jobs.bind_loop(asyncio.get_running_loop())
    app.state.jobs.start(
        created["id"], "upload", work,
        log_path=project_dir / "step1.log",
        status_path=project_dir / "status.txt",
        stop_file=project_dir / "STOP")
    try:
        await asyncio.sleep(0.1)
        body = (await client.get(
            f"/api/projects/{created['id']}/steps/upload/state")).json()
        assert body["source"] == "live"
        assert body["progress"]["detail"] == {"uniprot_id": "P0DQD2",
                                              "speed_kbs": 12.5}
        assert body["progress"]["pct"] == pytest.approx(23.7, abs=0.1)
        # The file on disk stays five fields.
        line = (project_dir / "status.txt").read_text().strip()
        assert "P0DQD2" not in line
        assert len(line.split(":")) == 5
    finally:
        gate["go"] = True


async def test_stopping_a_live_job_through_the_api(client, app, project_dir):
    created = await make_project(client, project_dir)
    step = project_dir / "netmhcpan"
    step.mkdir()

    def work(progress_callback, stop_file):
        while not cancel.stopped(stop_file):
            time.sleep(0.02)
        return False

    app.state.jobs.bind_loop(asyncio.get_running_loop())
    app.state.jobs.start(
        created["id"], "netmhcpan", work,
        log_path=step / "netmhcpan.log",
        status_path=step / "status.txt",
        stop_file=step / "STOP")
    await asyncio.sleep(0.1)

    r = await client.post(
        f"/api/projects/{created['id']}/steps/netmhcpan/stop")
    assert r.status_code == 200
    assert r.json()["stopping"] is True

    for _ in range(200):
        if (step / "status.txt").read_text() == "stopped":
            break
        await asyncio.sleep(0.02)
    assert (step / "status.txt").read_text() == "stopped"


# --- the telemetry socket -----------------------------------------------------

def test_the_resource_socket_pushes_readings(app):
    """Synchronous client: starlette's WebSocket test support is sync only."""
    with TestClient(app) as client:
        with client.websocket_connect(
                "/api/ws/resources?interval=0.5") as ws:
            first = ws.receive_json()
            assert first["memory_total_bytes"] > 0
            assert first["sampled_at"] > 0
            second = ws.receive_json()
            assert second["sampled_at"] >= first["sampled_at"]


def test_the_resource_socket_reports_a_disk_when_given_a_path(app, tmp_path):
    with TestClient(app) as client:
        with client.websocket_connect(
                f"/api/ws/resources?path={tmp_path}&interval=0.5") as ws:
            reading = ws.receive_json()
            assert reading["disk"]["total_bytes"] > 0


def test_the_socket_carries_no_thresholds(app):
    with TestClient(app) as client:
        with client.websocket_connect("/api/ws/resources") as ws:
            reading = ws.receive_json()
            assert not any("warn" in k or "hot" in k for k in reading)


def test_the_socket_and_the_http_endpoint_send_the_same_shape(app):
    """One transport, one shape.

    The polling endpoint is the WebSocket's fallback, so a field that only
    one of them sends is a field the client has to handle twice -- and the
    one that showed up was `disk`, missing from the socket whenever no path
    was asked for. Both go through ResourceSample now; this pins it.
    """
    with TestClient(app) as client:
        polled = client.get("/api/system/resources").json()
        with client.websocket_connect("/api/ws/resources?interval=0.5") as ws:
            pushed = ws.receive_json()
    assert set(pushed) == set(polled)
    assert "disk" in pushed
