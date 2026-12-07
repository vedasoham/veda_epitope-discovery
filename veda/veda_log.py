"""VEDA activity log -- one durable record of everything the install and the
interface do, from the installer onwards.

Why this exists
---------------
Before this module there were nine independent loggers: a copied `log()` in
each of seven workers, `pipeline._log`, and the installer's own shell logging.
Each wrote a separate text file next to its own output, which made three things
impossible.

  * Nothing recorded a run as an *event*. "Did IL4Pred ever run on this
    project, with what threshold, and did it work?" could only be answered by
    opening per-tool logs and reading prose.
  * Exceptions inside background workers were lost. main.launch_background_worker
    caught them, printed to the server's stdout and wrote "failed" to a status
    file; the step's own log got nothing, so the interface could report failure
    with no recoverable reason anywhere on disk.
  * Installation and use were separate histories. The installer writes
    ~/.veda/logs/install-*.log and the doctor writes doctor-*.log, but the
    running app never referenced them, so a report of "it broke" arrived with
    no way to tell which install produced it.

This module adds the missing layer rather than replacing the per-tool logs,
which stay useful as raw tool transcripts. Each event goes to two places:

  <VEDA_HOME>/logs/session-<stamp>.jsonl   structured, one JSON object a line
  <VEDA_HOME>/logs/veda-activity.log       human-readable, appended across runs

Design rules, all of which are load-bearing
-------------------------------------------
*It must never raise.* Logging sits in the path of every step, so a failure
here must not take a run down with it. Every public function swallows its own
errors; `_emit` is the single place that touches disk and it cannot propagate.

*It must never record a secret.* The interface collects a sudo password for
the Vaxign-ML step and passes it as a worker kwarg, which is exactly the kind
of value that ends up in a log by accident. `_redact` removes any field whose
name looks like a credential, at the point of writing rather than at the call
sites, so a new caller cannot forget.

*It must be safe from threads.* Every step runs in a thread started by
launch_background_worker, so several workers can log at once. A module-level
lock serialises writes; without it, interleaved lines corrupt the JSONL.

*It must not leak identity.* The log records the host and the VEDA revision
because support questions need them, and deliberately records no email,
no account name and no absolute path outside the project and VEDA_HOME.
"""

from __future__ import annotations

import datetime
import json
import os
import platform
import re
import socket
import subprocess
import threading
import traceback
from pathlib import Path

from veda import config

# --- where the log lives ----------------------------------------------------

LOG_DIR = Path(config.VEDA_HOME) / "logs"
ACTIVITY_LOG = LOG_DIR / "veda-activity.log"

_LOCK = threading.Lock()
_SESSION: dict | None = None

# Fields whose *name* marks them as a credential. Matched case-insensitively
# against the whole key, so "sudo_password" and "SUDO_PASSWORD" both go.
_SECRET_KEY = re.compile(
    r"(pass(word|wd)?|secret|token|api[-_]?key|credential|auth)", re.I
)
_REDACTED = "<redacted>"


def _redact(obj):
    """Strip credential-shaped values, however deeply nested.

    Applied when the event is written, not when it is built, so a caller that
    forgets cannot leak. Keys are matched by name because the value of a
    password is indistinguishable from any other short string.
    """
    if isinstance(obj, dict):
        return {
            k: (_REDACTED if isinstance(k, str) and _SECRET_KEY.search(k) else _redact(v))
            for k, v in obj.items()
        }
    if isinstance(obj, (list, tuple)):
        return [_redact(v) for v in obj]
    return obj


def _jsonable(obj):
    """Make a value safe for json.dumps without ever failing.

    Paths, exceptions and arbitrary objects all turn up in event fields; a
    TypeError from the serialiser here would defeat the point of the module.
    """
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    if isinstance(obj, Path):
        return str(obj)
    try:
        return str(obj)
    except Exception:
        # An object whose __str__/__repr__ raises must not be able to break
        # logging. This is not hypothetical: it is what the module's own test
        # for "never raises" found.
        return f"<unrepresentable {type(obj).__name__}>"


def _stamp():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# --- the single write path --------------------------------------------------

def _emit(category: str, action: str, fields: dict, level: str = "info"):
    """Write one event. Swallows everything; returns the event for testing.

    Building the event is inside the guard, not just writing it: redaction and
    serialisation both walk caller-supplied objects, so either can fail on a
    value the caller never expected to be logged.
    """
    event = {
        "ts": datetime.datetime.now().isoformat(timespec="seconds"),
        "level": level,
        "category": category,
        "action": action,
        "pid": os.getpid(),
        "thread": threading.current_thread().name,
    }
    try:
        if _SESSION:
            event["session"] = _SESSION.get("id")
        event.update(_jsonable(_redact(fields or {})))
    except Exception as exc:
        event["log_error"] = f"could not record fields: {type(exc).__name__}"

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        line = json.dumps(event, ensure_ascii=False)
        # One lock for both files: a reader comparing them should never see an
        # event in one and not the other.
        with _LOCK:
            if _SESSION and _SESSION.get("jsonl"):
                with open(_SESSION["jsonl"], "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            # The prose log is one line per event, so embedded newlines (a
            # traceback, most often) are flattened. The JSONL keeps the
            # original text; this file is for reading, not for parsing.
            def _flat(v):
                t = v if isinstance(v, str) else repr(v)
                return t.replace("\n", " | ").replace("\r", "")
            detail = " ".join(
                f"{k}={_flat(v)}" for k, v in event.items()
                if k not in ("ts", "level", "category", "action", "pid",
                             "thread", "session")
            )
            marker = {"info": "", "warn": "WARN ", "error": "ERROR "}.get(level, "")
            with open(ACTIVITY_LOG, "a", encoding="utf-8") as f:
                f.write(f"[{_stamp()}] {marker}{category}.{action} {detail}\n".rstrip() + "\n")
    except Exception:
        # Deliberately silent: see the module docstring.
        pass
    return event


# --- public API -------------------------------------------------------------

def event(category: str, action: str, **fields):
    """Record an arbitrary event."""
    return _emit(category, action, fields)


def warn(category: str, action: str, **fields):
    return _emit(category, action, fields, level="warn")


def error(category: str, action: str, **fields):
    return _emit(category, action, fields, level="error")


def exception(category: str, action: str, exc: BaseException, **fields):
    """Record an exception with its traceback.

    This is the hole the module was written to close: background worker
    exceptions previously reached only the server's stdout.
    """
    fields = dict(fields)
    fields["error"] = f"{type(exc).__name__}: {exc}"
    fields["traceback"] = "".join(
        traceback.format_exception(type(exc), exc, exc.__traceback__)
    )[-4000:]
    return _emit(category, action, fields, level="error")


def step_start(step: str, **fields):
    """A pipeline step was launched."""
    return _emit("step", "start", {"step": step, **fields})


def step_end(step: str, ok: bool, elapsed: float | None = None, **fields):
    """A pipeline step finished. `ok` is the worker's own return value."""
    f = {"step": step, "ok": bool(ok)}
    if elapsed is not None:
        f["elapsed_s"] = round(float(elapsed), 2)
    f.update(fields)
    return _emit("step", "end" if ok else "fail", f,
                 level="info" if ok else "error")


def step_stopped(step: str, elapsed: float | None = None, **fields):
    f = {"step": step}
    if elapsed is not None:
        f["elapsed_s"] = round(float(elapsed), 2)
    f.update(fields)
    return _emit("step", "stopped", f, level="warn")


def tool_exec(tool: str, cmd, **fields):
    """A subprocess was launched on a tool's behalf.

    `cmd` is logged as a list, not a joined string, so an argument containing
    a space cannot be misread as two arguments when the log is read back.
    """
    if isinstance(cmd, (list, tuple)):
        cmd = [str(c) for c in cmd]
    return _emit("tool", "exec", {"tool": tool, "cmd": cmd, **fields})


def data_event(action: str, **fields):
    """Something entered or left the machine, or was written outside a project.

    Uploads and the DeepTMHMM cloud submission go here, so "what left this
    machine, and when" is answerable from one file.
    """
    return _emit("data", action, fields)


# --- session provenance -----------------------------------------------------

def _git_revision() -> str | None:
    try:
        out = subprocess.run(
            ["git", "-C", str(config.PROJECT_ROOT), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=10,
        )
        if out.returncode == 0:
            return out.stdout.strip() or None
    except Exception:
        pass
    return None


def install_history() -> list[dict]:
    """Index the installer's and doctor's own logs.

    The point of the module is a record that starts at installation, and the
    installer already writes its own logs. Rather than duplicate them, record
    which ones exist and when, so a session can be tied to the install that
    produced it.
    """
    out = []
    try:
        for p in sorted(LOG_DIR.glob("install-*.log")) + sorted(LOG_DIR.glob("doctor-*.log")):
            if p.is_symlink():
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            out.append({
                "file": p.name,
                "kind": "install" if p.name.startswith("install") else "doctor",
                "when": datetime.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                "bytes": st.st_size,
            })
    except Exception:
        pass
    return out


def _tool_inventory() -> dict:
    """Which tools are actually present, by the same paths config resolves.

    Recorded once per session because the commonest cause of a confusing
    failure is a tool that is simply not installed -- and because that can
    change between sessions without anything in the project changing.
    """
    checks = {
        "netmhcpan": getattr(config, "NETMHCPAN_DIR", None),
        "netmhciipan": getattr(config, "NETMHCIIPAN_DIR", None),
        "gibbscluster": getattr(config, "GIBBSCLUSTER_DIR", None),
        "seq2logo": getattr(config, "SEQ2LOGO_SCRIPT", None),
        "algpred": getattr(config, "ALGPRED_DIR", None),
        "toxinpred": getattr(config, "TOXINPRED_DIR", None),
        "il2pred": getattr(config, "IL2PRED_DIR", None),
        "il4pred": getattr(config, "IL4PRED_SCRIPT", None),
        "ifnepitope": getattr(config, "IFNEPITOPE_DIR", None),
        "vaxign": getattr(config, "VAXIGN_DIR", None),
    }
    out = {}
    for name, path in checks.items():
        try:
            out[name] = bool(path) and Path(path).exists()
        except Exception:
            out[name] = False
    return out


def _interpreters() -> dict:
    out = {}
    for name, attr in (("ui", "UI_PYTHON"), ("tools", "TOOL_PYTHON"),
                       ("tmhmm", "TMHMM_PYTHON"),
                       ("ifn", "IFNEPITOPE_PYTHON"), ("il2", "IL2PRED_PYTHON")):
        p = getattr(config, attr, None)
        try:
            out[name] = "ok" if p and Path(p).exists() else "missing"
        except Exception:
            out[name] = "missing"
    return out


def init_session(source: str = "app") -> dict:
    """Open a session and record what this machine looks like right now.

    Idempotent: a Streamlit script runs top-to-bottom on every interaction, so
    this must not start a new session each rerun. The returned dict is the live
    session record.
    """
    global _SESSION
    with _LOCK:
        if _SESSION is not None:
            return _SESSION
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        _SESSION = {
            "id": f"{stamp}-{os.getpid()}",
            "jsonl": LOG_DIR / f"session-{stamp}.jsonl",
            "started": datetime.datetime.now().isoformat(timespec="seconds"),
        }

    installs = install_history()
    _emit("session", "start", {
        "source": source,
        "veda_revision": _git_revision(),
        # Host, not user: support needs to know the machine, never who it is.
        "host": socket.gethostname(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "project_root": config.PROJECT_ROOT,
        "veda_home": config.VEDA_HOME,
        "paths_json_loaded": bool(getattr(config, "VEDA_PATHS", {})),
        "interpreters": _interpreters(),
        "tools_present": _tool_inventory(),
        "install_logs": len([i for i in installs if i["kind"] == "install"]),
        "last_install": next((i["when"] for i in reversed(installs)
                              if i["kind"] == "install"), None),
        "last_doctor": next((i["when"] for i in reversed(installs)
                             if i["kind"] == "doctor"), None),
    })
    return _SESSION


def session_id() -> str | None:
    return _SESSION.get("id") if _SESSION else None


def current_log_files() -> dict:
    """Where this session is writing, for the interface to show and offer."""
    return {
        "jsonl": _SESSION["jsonl"] if _SESSION else None,
        "activity": ACTIVITY_LOG,
        "dir": LOG_DIR,
    }


# --- reading it back --------------------------------------------------------

def read_events(limit: int = 500, category: str | None = None,
                level: str | None = None, session_only: bool = True) -> list[dict]:
    """Return recent events, newest last.

    Reads the JSONL rather than the prose log so the interface can filter. A
    malformed line is skipped rather than fatal: the log is appended to from
    several threads and a truncated final line is normal after a hard kill.
    """
    out: list[dict] = []
    try:
        if session_only and _SESSION and Path(_SESSION["jsonl"]).exists():
            files = [Path(_SESSION["jsonl"])]
        else:
            files = sorted(LOG_DIR.glob("session-*.jsonl"))[-5:]
        for p in files:
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            ev = json.loads(line)
                        except Exception:
                            continue
                        if category and ev.get("category") != category:
                            continue
                        if level and ev.get("level") != level:
                            continue
                        out.append(ev)
            except OSError:
                continue
    except Exception:
        return out
    return out[-limit:]


def summarise_runs() -> list[dict]:
    """Pair step starts with their ends, for a run history table."""
    runs: dict[tuple, dict] = {}
    order: list[tuple] = []
    for ev in read_events(limit=5000, category="step", session_only=False):
        step = ev.get("step")
        if not step:
            continue
        key = (ev.get("session"), step, ev.get("ts") if ev.get("action") == "start" else None)
        if ev.get("action") == "start":
            runs[(ev.get("session"), step)] = {
                "step": step, "started": ev.get("ts"), "status": "running",
                "session": ev.get("session"),
            }
            order.append((ev.get("session"), step))
        else:
            r = runs.get((ev.get("session"), step))
            if r is None:
                r = {"step": step, "started": None, "session": ev.get("session")}
                runs[(ev.get("session"), step)] = r
                order.append((ev.get("session"), step))
            r["status"] = {"end": "completed", "fail": "failed",
                           "stopped": "stopped"}.get(ev.get("action"), ev.get("action"))
            r["finished"] = ev.get("ts")
            if "elapsed_s" in ev:
                r["elapsed_s"] = ev["elapsed_s"]
            if "error" in ev:
                r["error"] = ev["error"]
    seen = set()
    out = []
    for k in order:
        if k in seen:
            continue
        seen.add(k)
        out.append(runs[k])
    return out
