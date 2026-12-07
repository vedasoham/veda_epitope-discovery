"""Health, telemetry and what Docker can do on this machine.

The telemetry WebSocket is the reason this router exists in Phase 1 rather
than later: the Resource Monitor is the one component whose behaviour cannot
be faked convincingly in a scaffold, and it is the thing that proves the
transport works end to end before anything depends on it.

Thresholds are not in any payload here. The client owns them. Which CPU
percentage counts as "hot" is a presentation decision that differs per
metric -- 70/90 for CPU but 50/75 for VEDA's own share, and a temperature
scaled from a 30-95 degree band -- and it belongs with the component that
colours the bar, not with the sensor.
"""

import asyncio
import os
import time

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from veda import __version__, config
from veda.api import schemas
from veda.services import docker_probe, telemetry

router = APIRouter(tags=["system"])

#: How often the WebSocket pushes. Two seconds is what the Streamlit monitor
#: settled on: fast enough that a run looks alive, slow enough that reading
#: the sensors is not itself a measurable load.
TELEMETRY_INTERVAL = 2.0

#: psutil needs a window to measure CPU over. Short enough not to be felt.
SAMPLE_WINDOW = 0.1


def _flatten(reading):
    """telemetry.sample() -> the flat, unit-explicit shape the API promises.

    The sensor module speaks GB and MB because that is what the Streamlit
    tiles displayed. Over the wire everything is bytes and percentages, so
    that no client has to guess which power of 1000 was meant.
    """
    GB = 1024 ** 3
    MB = 1024 ** 2
    memory = reading.get("memory") or {}
    process = reading.get("process") or {}
    gpu = reading.get("gpu") or {}
    disk = reading.get("disk") or {}

    mem_total = int((memory.get("total_gb") or 0) * GB)
    proc_bytes = int((process.get("total_mb") or 0) * MB)

    vram_used = gpu.get("memory_used_mb")
    vram_total = gpu.get("memory_total_mb")
    vram_pct = (100.0 * vram_used / vram_total
                if vram_used is not None and vram_total else None)

    out = {
        "cpu_percent": reading.get("cpu_pct"),
        "memory_percent": memory.get("pct"),
        "memory_used_bytes": int((memory.get("used_gb") or 0) * GB),
        "memory_total_bytes": mem_total,
        "process_memory_bytes": proc_bytes,
        # VEDA's own share of the machine, which is the number the monitor
        # actually wants: "is the app the thing using this memory?"
        "process_percent": (100.0 * proc_bytes / mem_total) if mem_total else None,
        "cpu_temp_c": reading.get("temperature_c"),
        "gpu_percent": gpu.get("util_pct") if gpu.get("present") else None,
        "vram_percent": vram_pct if gpu.get("present") else None,
        "gpu_name": gpu.get("name") if gpu.get("present") else None,
        "sampled_at": time.time(),
        # Always present, null when there is nothing to report. A key that
        # appears on one transport and not the other is a shape the client
        # cannot type, and the client does type it.
        "disk": None,
    }
    if disk:
        total = int((disk.get("total_gb") or 0) * GB)
        free = int((disk.get("free_gb") or 0) * GB)
        out["disk"] = {
            "path": disk.get("path", ""),
            "total_bytes": total,
            "free_bytes": free,
            "used_bytes": max(0, total - free),
            "percent": disk.get("used_pct") or 0.0,
        }
    return out


@router.get("/health", response_model=schemas.HealthResponse)
def health():
    """Is the server up. Cheap enough for a readiness probe to hammer."""
    return {"status": "ok", "version": __version__, "pid": os.getpid(),
            "project_root": str(config.PROJECT_ROOT)}


@router.get("/system/resources", response_model=schemas.ResourceSample)
def resources(path: str | None = Query(None, description="Disk to report on")):
    """One telemetry reading. The polling fallback for the WebSocket."""
    return _flatten(telemetry.sample(path=path, interval=SAMPLE_WINDOW))


@router.get("/system/docker", response_model=schemas.DockerStatus)
def docker(force: bool = Query(False, description="Skip the 30 s cache")):
    """What Docker can do here, and whether it needs a password to do it.

    `needs_sudo` is what decides whether Step 7 shows a password field at
    all. Asking for a sudo password that is not needed is worse than it
    sounds: a user who is asked for one assumes it is required and starts
    looking for it.
    """
    reachable = docker_probe.daemon_reachable(force=force)
    ready = docker_probe.deeptmhmm_readiness(force=force)
    has_image = bool(ready[0]) if isinstance(ready, (list, tuple)) else bool(ready)
    detail = (ready[1] if isinstance(ready, (list, tuple)) and len(ready) > 1
              else None)
    return {"daemon_reachable": bool(reachable),
            "needs_sudo": not bool(reachable),
            "deeptmhmm_image": has_image,
            "detail": detail}


@router.websocket("/ws/resources")
async def resources_socket(websocket: WebSocket,
                           path: str | None = Query(None),
                           interval: float = Query(TELEMETRY_INTERVAL,
                                                   ge=0.5, le=30.0)):
    """Push a reading every `interval` seconds until the client goes away.

    Sampling runs in a thread. `psutil.cpu_percent(interval=...)` sleeps,
    and sleeping on the event loop would stall every other request on the
    server for a tenth of a second, twice a second, forever.
    """
    await websocket.accept()
    try:
        while True:
            reading = await asyncio.to_thread(
                telemetry.sample, path, SAMPLE_WINDOW)
            # Through the same model the HTTP endpoint uses, so the two
            # cannot drift: one of them is typed by FastAPI and the other
            # would otherwise be whatever _flatten happened to return.
            sample = schemas.ResourceSample(**_flatten(reading))
            await websocket.send_json(sample.model_dump(mode="json"))
            await asyncio.sleep(interval)
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    except RuntimeError:
        # The socket closed between the sample and the send. Normal when a
        # tab is closed mid-tick; not worth logging.
        pass
