"""The tool invocation layer: one module per external tool.

A worker builds a command line, runs it, writes a log, and watches a stop
file. It knows nothing about HTTP, jobs or projects -- it is handed paths and
returns a boolean -- which is what makes it the same code under Streamlit and
under FastAPI.

Workers run in a process group of their own (see services/cancel.py). Several
of these tools are not the program they appear to be: NetMHCpan is a tcsh
wrapper, Vaxign-ML a shell script that runs Docker, GibbsCluster a Perl
script that forks. Signalling the group rather than the child is the only
thing that actually stops them.
"""


def installed(log, **required):
    """True when every named path is present; logs what is not and returns
    False when something is missing.

    The five Raghava tools are each an interpreter plus a script in a
    directory the installer fetches, and four of the five checked for
    neither. A missing install then surfaced as whatever the interpreter
    said about a path it could not open -- "can't open file", or nothing
    at all when the run died before writing anything -- which reads like a
    bug in the tool rather than a step of the install that did not happen.
    IL4Pred checked, and its message is the one worth having everywhere.

    Keyword arguments so the log can name the thing rather than the path:
    `installed(log, interpreter=..., script=...)`.
    """
    from pathlib import Path

    missing = [(name, path) for name, path in required.items()
               if not Path(path).exists()]
    if not missing:
        return True
    for name, path in missing:
        log(f"❌ Not installed: {name} is missing at {path}")
    log("   Re-run the tools stage and watch for a download that failed:")
    log("     ./install.sh --only tools")
    return False
