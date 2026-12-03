"""What the machine is doing: CPU, memory, temperature, GPU, disk.

Lifted out of `render_resource_monitor()` in main.py, which interleaved the
measuring with `st.metric` calls and then, on "Live Monitor", blocked the
whole server in `for _ in range(5): ...; time.sleep(1)` -- five seconds in
which no other click was served.

`sample()` measures and returns; it does not sleep, format, or draw. That is
what lets the same numbers feed a Streamlit expander now and a WebSocket
push later.
"""

import os
import shutil
import subprocess

import psutil

#: Sensor names to believe first. The order matters: a machine often reports
#: several, and `acpitz` is frequently the case temperature rather than the
#: die, so it comes last of the known ones.
TEMP_SENSORS = ("coretemp", "k10temp", "zenpower", "acpitz")

GB = 1024 ** 3
MB = 1024 ** 2


def cpu_temperature():
    """Degrees Celsius, or None where the machine will not say.

    Laptops, virtual machines and most containers have no readable sensor,
    which is not an error and should not look like one.
    """
    try:
        temps = psutil.sensors_temperatures()
    except Exception:
        return None
    if not temps:
        return None

    for name in TEMP_SENSORS:
        for entry in temps.get(name, ()):
            if entry.current and entry.current > 0:
                return entry.current
    for entries in temps.values():
        for entry in entries:
            if entry.current and entry.current > 0:
                return entry.current
    return None


def gpu():
    """The first NVIDIA GPU's name, utilisation, memory and temperature.

    Returns None when there is no `nvidia-smi`, which is the usual case and
    not a failure. A timeout is set because nvidia-smi can hang for tens of
    seconds against a wedged driver, and this runs on a timer.
    """
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.run(
            ["nvidia-smi",
             "--query-gpu=name,utilization.gpu,memory.used,memory.total,"
             "temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5)
    except Exception:
        return None
    if out.returncode != 0 or not out.stdout.strip():
        return {"present": True, "name": None}

    fields = [f.strip() for f in out.stdout.strip().splitlines()[0].split(",")]
    if len(fields) < 5:
        return {"present": True, "name": fields[0] if fields else None}

    def number(text):
        try:
            return float(text)
        except ValueError:
            return None

    return {
        "present": True,
        "name": fields[0],
        "util_pct": number(fields[1]),
        "memory_used_mb": number(fields[2]),
        "memory_total_mb": number(fields[3]),
        "temperature_c": number(fields[4]),
    }


def process_memory(pid=None):
    """Resident memory of this process and its children, in MB.

    The children matter: a NetMHCpan run is several subprocesses, and the
    server's own RSS says nothing about them.
    """
    try:
        proc = psutil.Process(pid or os.getpid())
        own = proc.memory_info().rss
        children = 0
        for child in proc.children(recursive=True):
            try:
                children += child.memory_info().rss
            except psutil.Error:
                continue
        return {"app_mb": own / MB, "children_mb": children / MB,
                "total_mb": (own + children) / MB}
    except psutil.Error:
        return {"app_mb": None, "children_mb": None, "total_mb": None}


def sample(path=None, interval=0.1):
    """One reading of everything. No sleeping beyond `interval`.

    `interval` is passed to psutil for the CPU percentage, which needs a
    window to measure over; 0.1s is short enough not to be felt and long
    enough not to report the 0.0% that an interval of None gives on a first
    call.
    """
    memory = psutil.virtual_memory()
    reading = {
        "cpu_pct": psutil.cpu_percent(interval=interval),
        "cpu_count": psutil.cpu_count(logical=True),
        "cpu_count_physical": psutil.cpu_count(logical=False),
        "memory": {
            "used_gb": memory.used / GB,
            "total_gb": memory.total / GB,
            "pct": memory.percent,
        },
        "process": process_memory(),
        "temperature_c": cpu_temperature(),
        "gpu": gpu(),
    }
    if path:
        usage = shutil.disk_usage(path)
        reading["disk"] = {
            "path": str(path),
            "free_gb": usage.free / GB,
            "total_gb": usage.total / GB,
            "used_pct": round(100 * usage.used / usage.total, 1)
            if usage.total else 0.0,
        }
    return reading
