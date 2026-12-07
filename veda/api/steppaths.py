"""Turning a step key in a URL into files on disk.

Three small functions, shared by every router that has to find a step's
output, so that the on-disk layout is read out of `veda.steps` in one place
instead of being re-derived per route. The layout is a contract with every
project folder the Streamlit app ever wrote: the log is `NetMHCpan.log`,
not `netmhcpan.log`, Vaxign writes into `vaxign/`, and AlgPred's results
sit two folders deep with the same name twice.
"""

from pathlib import Path

from fastapi import HTTPException, status

from veda import steps as step_registry


def step_or_404(step_key):
    """The step, or a 404 that lists the ones that exist."""
    step = step_registry.by_key(step_key)
    if step is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"No step named {step_key!r}. This build has: "
                   + ", ".join(s.key for s in step_registry.ALL))
    return step


def project_dir(project):
    return Path(project.get("directory", ""))


def paths(project, step_key):
    """Where this step's files are, from the registry rather than guessed."""
    directory = project_dir(project)
    step = step_registry.by_key(step_key)
    if step is None:
        # An unknown key still needs somewhere to look, because /state and
        # /log are reached before anything validates the key. Guessing the
        # old shape here is harmless: nothing will be there.
        folder = directory / step_key
        return {"folder": folder, "status": folder / "status.txt",
                "stop": folder / "STOP", "log": folder / f"{step_key}.log"}
    return {
        "folder": step_registry.folder(step, directory),
        "status": step_registry.status_path(step, directory),
        "stop": step_registry.stop_path(step, directory),
        "log": step_registry.log_path(step, directory),
    }
