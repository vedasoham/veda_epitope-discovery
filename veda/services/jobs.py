"""The registry of what is running, and the live half of its progress.

A deliberately smaller thing than the original plan. The blueprint specified
a JobManager that would, among other duties, solve process-group
cancellation: launch tools detached, signal the group, wait, escalate. That
work exists already, in `services/cancel.py`, in pure Python, with tests
behind it. Reimplementing it here would mean two pieces of code that both
believe they own a process, and the one that loses is whichever is asked
second.

So the division is:

    cancel.py   owns signalling. How a process dies.
    jobs.py     owns the registry.  What is running and who wants to know.
    runstatus   owns the file.      What survives this process.

DUAL PERSISTENCE, AND WHY BOTH HALVES ARE REQUIRED
--------------------------------------------------
Every job writes its progress twice: to `status.txt` on disk, and to any
asyncio queues currently subscribed.

The file is the durable half. It is what makes a crashed run recoverable,
what lets a page opened tomorrow know what happened, and what a worker
running in a container can write without knowing this process exists. It
keeps the PID so an orphan can be told from a live run.

The queues are the live half. They are what lets a browser see a progress
bar move without polling. They are also entirely disposable: a subscriber
that goes away loses nothing, and a server restart loses only the fact that
anybody was watching.

Neither replaces the other. Dropping the file would make every restart lose
in-flight work; dropping the queues would put the UI back to polling.

CONCURRENCY
-----------
One job per `(project_id, step_key)`. A second launch of the same step in
the same project is a conflict, not a queue -- two NetMHCpan runs writing
into one output folder corrupt each other's batch files.

Different steps and different projects run concurrently, and that is now
safe. It was not always: `run_batched_mhc` used to set NMHOME and the tool
variables on `os.environ`, so class I and class II running together left
whichever started second pointing both tools at its own data directory.
That mutation is gone.
"""

import asyncio
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .. import config, veda_log
from . import cancel, fsinfo, runstatus

#: Keyword arguments that are plumbing rather than parameters, and so are
#: not worth recording as provenance. Carried over verbatim from the
#: Streamlit launcher: recording a file handle or a callback as a run
#: parameter made the metadata unreadable.
RUN_PARAM_NOISE = {"stop_file", "log_file", "progress_callback",
                   "sudo_password", "output_dir",
                   "peptide_file", "fasta_path", "fasta_file"}


def _recordable(kwargs):
    """The run's parameters, with the plumbing left out."""
    return {k: v for k, v in kwargs.items() if k not in RUN_PARAM_NOISE}


class JobConflict(RuntimeError):
    """A second launch of a step that is already running in this project."""

    def __init__(self, project_id, step_key, job_id):
        self.project_id = project_id
        self.step_key = step_key
        self.job_id = job_id
        super().__init__(
            f"{step_key} is already running in this project (job {job_id}). "
            f"Stop it before starting another, or wait for it to finish.")


@dataclass
class JobHandle:
    """One run of one step, and everyone currently watching it."""

    job_id: str
    project_id: str
    step_key: str
    log_path: Path
    status_path: Path
    stop_file: Path
    started_at: float = field(default_factory=time.time)
    status: str = runstatus.RUNNING
    #: Processes this job has launched. Handed to `cancel.terminate()`; never
    #: signalled here. See the module docstring.
    active_procs: set = field(default_factory=set)
    subscribers: set = field(default_factory=set)
    progress: dict = field(default_factory=dict)
    error: Optional[str] = None
    elapsed: Optional[float] = None
    #: True from the moment Stop is asked for until the worker notices. The
    #: UI needs this state: a Run button that re-enables while the tool is
    #: still dying invites a second run into the same folder.
    stopping: bool = False
    #: What veda_log calls this run. The worker function's name, so a log
    #: line can be traced back to the code that produced it.
    log_name: str = ""
    #: The project folder, for provenance. None means do not record.
    project_dir: Optional[Path] = None
    #: The step's key in project_data.json. None means record nothing.
    record_as: Optional[str] = None
    #: Called with no arguments once the run has completed, to produce
    #: `(outputs, parameters)` for the provenance entry -- the half that is
    #: only knowable afterwards. Supplied by the caller rather than computed
    #: here, because naming a step's result file is the registry's job and
    #: this module deliberately knows nothing about steps.
    record_outcome: Optional[Callable] = None

    @property
    def key(self):
        return (self.project_id, self.step_key)

    def snapshot(self):
        """What a client is told. JSON-safe, and the same shape over SSE."""
        return {
            "job_id": self.job_id,
            "project_id": self.project_id,
            "step_key": self.step_key,
            "status": self.status,
            "stopping": self.stopping,
            "started_at": self.started_at,
            "elapsed": (self.elapsed if self.elapsed is not None
                        else time.time() - self.started_at),
            "error": self.error,
            "progress": dict(self.progress),
        }


class JobManager:
    """Which jobs are running, and how anybody finds out about them."""

    def __init__(self, loop=None):
        self._jobs = {}
        self._by_id = {}
        self._lock = threading.Lock()
        self._loop = loop

    # --- the event loop ----------------------------------------------------
    # Workers run in threads, because every service function they call is
    # synchronous and making them async would mean rewriting all of them.
    # Publishing from a thread into an asyncio queue therefore has to go
    # through the loop, which is why it is captured once at startup.

    def bind_loop(self, loop):
        self._loop = loop

    def _publish(self, handle, event):
        payload = {**handle.snapshot(), **event}
        loop = self._loop
        for queue in list(handle.subscribers):
            if loop is not None and loop.is_running():
                loop.call_soon_threadsafe(self._offer, queue, payload)
            else:
                self._offer(queue, payload)

    @staticmethod
    def _offer(queue, payload):
        """Never block a worker thread on a subscriber that stopped reading.

        A browser tab that is open but suspended, or a connection that died
        without closing, must not be able to stall a NetMHC run. A full queue
        means that subscriber is not keeping up; it loses the event.
        """
        try:
            queue.put_nowait(payload)
        except asyncio.QueueFull:
            pass

    # --- starting ----------------------------------------------------------

    def start(self, project_id, step_key, fn, *, log_path, status_path,
              stop_file, project_dir=None, record_as=None, record_inputs=None,
              record_outcome=None, **kwargs):
        """Run `fn` in the background and return its handle.

        `fn` is called with `progress_callback=` and `stop_file=` added to
        `kwargs` -- the same contract `mhc_runner.run_batched` already
        speaks, so a step that was written for the Streamlit app needs no
        adapter.

        THE AUDIT TRAIL, which is why this takes `project_dir` at all.

        Every step goes through here, so this is the one place that can
        guarantee three things for all twelve. Two of them were learned the
        hard way in the Streamlit app:

        * **veda_log gets every outcome, including the crash path.** A step
          that failed used to print its traceback to the server's stdout and
          nowhere else, so "failed" was all anybody could recover from disk.

        * **Provenance is written at launch, not at render.** It used to be
          written by the code that *draws* a finished step, which runs on
          every page draw with only the widgets' current values to hand.
          Merely opening a step's page rewrote its record: a NetMHCpan run
          over 2,915 alleles was recorded as using none, because a freshly
          loaded multiselect is empty. Written here, the inputs and
          parameters are the ones actually handed to the worker.

        * **The filesystem cache is invalidated.** Starting a run is this
          server changing the folder, so the cache goes rather than being
          waited out.

        `record_as` is the step's key in project_data.json; pass None to
        record nothing, which is right for a dry run or a retry of a merge.

        Raises `JobConflict` if this step is already running in this project.
        """
        log_path, status_path = Path(log_path), Path(status_path)
        stop_file = Path(stop_file)
        project_dir = Path(project_dir) if project_dir else None

        with self._lock:
            existing = self._jobs.get((project_id, step_key))
            if existing is not None:
                raise JobConflict(project_id, step_key, existing.job_id)
            handle = JobHandle(
                job_id=uuid.uuid4().hex[:12],
                project_id=project_id, step_key=step_key,
                log_path=log_path, status_path=status_path,
                stop_file=stop_file, project_dir=project_dir,
                record_as=record_as, record_outcome=record_outcome,
                log_name=getattr(fn, "__name__", str(fn)))
            self._jobs[handle.key] = handle
            self._by_id[handle.job_id] = handle

        # A stale marker from a previous run would stop this one instantly,
        # which reads to a user as "the Run button does nothing".
        cancel.clear(stop_file)
        status_path.parent.mkdir(parents=True, exist_ok=True)
        runstatus.write(status_path, runstatus.running_line())
        handle.progress = {"phase": runstatus.RUNNING, "completed": None,
                           "total": None, "parts": None, "pct": None,
                           "detail": None}

        veda_log.step_start(handle.log_name, job_id=handle.job_id,
                            project=project_id, step_key=step_key,
                            params=_recordable(kwargs))
        if record_as and project_dir is not None:
            config.record_run_start(
                project_dir, record_as,
                inputs=record_inputs or {},
                parameters=_recordable(kwargs))
        # Starting a run changes the folder. See the docstring.
        fsinfo.invalidate()

        thread = threading.Thread(
            target=self._run, args=(handle, fn, kwargs),
            name=f"veda-job-{step_key}-{handle.job_id}", daemon=True)
        thread.start()
        self._publish(handle, {"event": "started"})
        return handle

    def _progress(self, handle, phase, completed=None, total=None, parts=None,
                  detail=None):
        """The callback handed to the worker. Writes both halves.

        `detail` is an optional dict that rides on the SSE event and **does
        not** go into status.txt. That file's format is a contract with every
        project folder the Streamlit app wrote -- `running:<pid>:<done>:
        <total>:<parts>` -- so anything richer than those numbers has to
        travel the live channel instead. Step 1 uses it for the accession it
        is fetching and the network speed, which a user watching a
        twenty-minute UniProt fetch needs and which nothing on disk should
        try to remember.
        """
        # Checked, and named, because the two protocols look alike enough
        # to swap by accident. Streamlit's was (percent, message); this one
        # is (phase, completed, total, parts, detail). Vaxign-ML's worker
        # was still calling the old one, so a float arrived here as the
        # phase, travelled into the status-file writer, and surfaced as
        # "data must be str, not float" -- from a tool that had finished
        # and written its predictions. A step marked failed on its way out
        # of a successful run is the worst reading this file can produce,
        # so the mistake is refused here, where the message can name the
        # step that made it.
        if not isinstance(phase, str):
            raise TypeError(
                f"{handle.step_key} reported progress with "
                f"{phase!r} as the phase. The callback is "
                "(phase, completed, total, parts, detail); a number here "
                "means the runner is calling Streamlit's (percent, "
                "message) instead.")
        handle.status = phase if phase in runstatus.ACTIVE_PHASES else handle.status
        pct = runstatus.percent({"done": completed, "total": total})
        handle.progress = {"phase": phase, "completed": completed,
                           "total": total, "parts": parts, "pct": pct,
                           "detail": dict(detail) if detail else None}

        if phase == runstatus.RUNNING:
            line = runstatus.running_line(None, completed, total, parts)
        elif phase == runstatus.FINALIZING:
            line = runstatus.finalizing_line(None, completed, total)
        elif phase == runstatus.COMPLETED:
            line = runstatus.completed_line(time.time() - handle.started_at)
        else:
            line = phase
        runstatus.write(handle.status_path, line)
        self._publish(handle, {"event": "progress"})

    def _run(self, handle, fn, kwargs):
        """The worker thread. Everything it can raise ends up on the handle.

        THE FILE SETTLES BEFORE THE HANDLE
        ----------------------------------
        The terminal line reaches `status.txt` *before* `handle.status` is
        moved off `running`, and before anything is logged. The order is
        load-bearing: the file is the part that outlives this process and
        the handle is not, so the handle must never claim a job is finished
        while the file still says it is running. Clients poll the file.

        It used to run the other way. The handle was set to `failed`, a
        traceback and an end line went to the log, and only then did the
        file stop saying `running` -- a window a millisecond or two wide,
        held open by log I/O, in which the two disagreed. It surfaced as a
        10% flake in the test that pins them together; the same window on
        a real run is a client that reads `running:<pid>` for a step that
        has already failed, and, if the process dies inside it, a status
        file left saying `running` with a dead pid in it.
        """
        kwargs.setdefault("stop_file", handle.stop_file)
        kwargs.setdefault(
            "progress_callback",
            lambda phase, completed=None, total=None, parts=None, detail=None:
                self._progress(handle, phase, completed, total, parts, detail))
        # Bound before the try: a BaseException -- KeyboardInterrupt, a
        # SystemExit from inside a tool wrapper -- is not caught below, and
        # `finally` still has to write something true. "failed" is true;
        # leaving the file on `running` forever, which is what writing
        # `handle.status` did, is not.
        final = runstatus.FAILED
        crash = None
        try:
            ok = fn(**kwargs)
            if handle.stopping or cancel.stopped(handle.stop_file):
                final = runstatus.STOPPED
            elif ok is False:
                final = runstatus.FAILED
            else:
                final = runstatus.COMPLETED
        except Exception as exc:
            final = runstatus.FAILED
            handle.error = f"{type(exc).__name__}: {exc}"
            crash = exc
        finally:
            elapsed = time.time() - handle.started_at
            runstatus.write(handle.status_path,
                            runstatus.completed_line(elapsed)
                            if final == runstatus.COMPLETED else final)
            handle.elapsed = elapsed
            handle.status = final
            # Recorded, not merely raised into a dead thread. Without this
            # line the only trace a crash leaves is the word "failed".
            if crash is not None:
                veda_log.exception("step", "crash", crash,
                                   step_key=handle.step_key,
                                   job_id=handle.job_id)
            if final == runstatus.STOPPED:
                veda_log.step_stopped(handle.log_name, elapsed,
                                      step_key=handle.step_key,
                                      job_id=handle.job_id)
            else:
                veda_log.step_end(
                    handle.log_name, final == runstatus.COMPLETED,
                    elapsed, step_key=handle.step_key,
                    job_id=handle.job_id,
                    reason=handle.error or None)
            # The other half of the provenance entry. `record_run_start`
            # wrote the inputs at launch; without this the record stays
            # `state: "running"` with empty outputs for ever, which is a
            # worse lie than no record at all -- it says the run never
            # ended. Only on success: a failed or stopped run has no
            # outputs to name, and overwriting the launch entry would lose
            # the inputs it holds.
            if (final == runstatus.COMPLETED and handle.record_as
                    and handle.project_dir is not None):
                outputs, extra = {}, {}
                if handle.record_outcome is not None:
                    try:
                        outputs, extra = handle.record_outcome()
                    except Exception as exc:
                        # Provenance is a record of the run, not part of it.
                        # A summary that cannot be computed must not turn a
                        # finished run into a failed one.
                        veda_log.exception("step", "provenance", exc,
                                           step_key=handle.step_key,
                                           job_id=handle.job_id)
                try:
                    config.record_run_finish(
                        handle.project_dir, handle.record_as,
                        outputs=outputs,
                        parameters={"elapsed_seconds": elapsed, **(extra or {})})
                except Exception as exc:
                    veda_log.exception("step", "provenance", exc,
                                       step_key=handle.step_key,
                                       job_id=handle.job_id)

            # Anything that changed a project folder has to invalidate the
            # filesystem cache, or a freshly finished run reads as unfinished
            # for up to ten seconds.
            fsinfo.invalidate()
            with self._lock:
                self._jobs.pop(handle.key, None)
            self._publish(handle, {"event": "finished"})
            for queue in list(handle.subscribers):
                self._offer(queue, {"event": "close"})

    # --- stopping ----------------------------------------------------------

    def stop(self, project_id, step_key):
        """Ask a job to stop. True if there was one to ask.

        Writes the marker first and signals second, and that order matters:
        the marker is what a tool running in another process or a container
        observes, and the signal only reaches processes this server launched.
        A worker between two chunks will see the file before anything is
        signalled at all, which is the cheapest possible stop.
        """
        handle = self.get_active(project_id, step_key)
        if handle is None:
            return False
        handle.stopping = True
        try:
            handle.stop_file.parent.mkdir(parents=True, exist_ok=True)
            handle.stop_file.write_text("stop")
        except OSError:
            pass
        self._publish(handle, {"event": "stopping"})
        for proc in list(handle.active_procs):
            try:
                cancel.terminate(proc)
            except Exception:
                pass
        return True

    def stop_all(self):
        """Stop everything. Called from the server's shutdown hook."""
        stopped = []
        for handle in self.active_jobs():
            if self.stop(handle.project_id, handle.step_key):
                stopped.append(handle)
        return stopped

    # --- looking ------------------------------------------------------------

    def get_active(self, project_id, step_key):
        with self._lock:
            return self._jobs.get((project_id, step_key))

    def get(self, job_id):
        with self._lock:
            return self._by_id.get(job_id)

    def active_jobs(self, project_id=None):
        with self._lock:
            jobs = list(self._jobs.values())
        if project_id is None:
            return jobs
        return [j for j in jobs if j.project_id == project_id]

    def state_of(self, project_id, step_key, status_path):
        """What a step page shows, whether or not this server started the run.

        Falls back to the file, which is the whole point of writing it: a run
        started by a server that has since been restarted is still reported
        accurately, as `stopped` rather than as an in-progress view that can
        never complete.
        """
        handle = self.get_active(project_id, step_key)
        if handle is not None:
            return {**handle.snapshot(), "source": "live"}

        healed = runstatus.heal(status_path)
        parsed = runstatus.read(status_path)
        return {
            "job_id": None, "project_id": project_id, "step_key": step_key,
            "status": parsed["phase"], "stopping": False,
            "started_at": None, "elapsed": parsed["elapsed"], "error": None,
            "progress": {"phase": parsed["phase"], "completed": parsed["done"],
                         "total": parsed["total"], "parts": parsed["parts"],
                         "pct": runstatus.percent(parsed)},
            "source": "healed" if healed else "file",
        }

    # --- recovery -----------------------------------------------------------

    def recover(self, status_paths):
        """Heal status files left behind by a server that is gone.

        Run once at startup. Without it, every run that was in flight when
        the process died renders forever as in progress, with no Run button
        and no way out but deleting the file by hand.
        """
        healed = []
        for path in status_paths:
            if runstatus.heal(path):
                healed.append(Path(path))
        if healed:
            fsinfo.invalidate()
        return healed

    # --- watching -----------------------------------------------------------

    def subscribe(self, project_id, step_key, maxsize=64):
        """A queue of this job's events, and the function that unsubscribes.

        Bounded on purpose: see `_offer`. A client that cannot keep up with
        64 queued events is not going to be helped by queueing a 65th.
        """
        handle = self.get_active(project_id, step_key)
        if handle is None:
            return None, (lambda: None)
        queue = asyncio.Queue(maxsize=maxsize)
        handle.subscribers.add(queue)

        def unsubscribe():
            handle.subscribers.discard(queue)

        return queue, unsubscribe
