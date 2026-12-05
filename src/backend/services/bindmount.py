"""Can a Docker-based tool work on this folder?

Three of VEDA's tools run inside containers -- Vaxign-ML, DeepTMHMM in
local mode, and the Vaxign path in `proteins.py` -- and all of them reach
the data by bind-mounting the project folder. The folder browser offers
mounted network shares by name, because that is how people think of their
data ("the share on 10.0.0.5"), and a project pointed at one works
perfectly well for every tool that is a plain subprocess. The container
ones then fail, in two ways that look nothing like the real cause:

    docker: invalid spec: /run/user/1000/gvfs/sftp:host=10.0.0.5/...:
    /run/user/1000/gvfs/sftp:host=10.0.0.5/...: too many colons

A GNOME "Connect to Server" mount is named after the connection --
`sftp:host=10.0.0.5` -- so the path contains a colon, and `docker -v`
separates source from destination on colons. The run dies in under a
second with exit 125, before the container starts, and the log blames
Docker.

Quoting it would not help. That mount is `fuse.gvfsd-fuse` with
`user_id=1000` and no `allow_other`, so only that user can traverse it,
while a bind-mount source is resolved by dockerd -- running as root.
Root gets EACCES, and the container sees an empty directory, which
surfaces much later as "No of seq in the filtered file : 0".

So this module answers the question before the run, and the step says so
instead of the tool failing strangely several minutes in.
"""

import os
from pathlib import Path

#: Filesystem types where the mount is served by a user-space daemon
#: running as the user. Root cannot read these unless the mount was made
#: with `allow_other`, and dockerd runs as root.
FUSE_PREFIX = "fuse."

#: The option that lets users other than the mounter -- root included --
#: traverse a FUSE mount.
ALLOW_OTHER = "allow_other"


def _mount_entries(proc_mounts="/proc/mounts"):
    """[(mountpoint, fstype, options)] from /proc/mounts, newest last."""
    out = []
    try:
        with open(proc_mounts, "r") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) < 4:
                    continue
                # Mount points are escaped in /proc/mounts: a space is \040.
                point = parts[1].replace("\\040", " ")
                out.append((point, parts[2], parts[3].split(",")))
    except OSError:
        return []
    return out


def mount_for(path, proc_mounts="/proc/mounts"):
    """The (mountpoint, fstype, options) `path` sits on, or None.

    Longest matching mountpoint wins, so a mount inside another mount is
    reported rather than its parent.
    """
    try:
        target = Path(path).expanduser().absolute()
    except (OSError, RuntimeError, ValueError):
        return None
    best = None
    for point, fstype, options in _mount_entries(proc_mounts):
        mount = Path(point)
        if target == mount or mount in target.parents:
            if best is None or len(point) > len(best[0]):
                best = (point, fstype, options)
    return best


def docker_problem(path, proc_mounts="/proc/mounts"):
    """Why a container cannot be given this folder, or None if it can.

    The message is written for the person who chose the folder, so it says
    what is wrong with *the folder* and what to do, not what Docker
    printed.
    """
    text = str(path)

    # Checked first: it is the one that fails outright, and it fails the
    # same way whoever is running dockerd.
    if ":" in text:
        return (
            "This folder's path contains a colon, and Docker separates a "
            "bind mount's source from its destination on colons -- so a "
            "container cannot be given it at all. The tools that run in "
            "containers (Vaxign-ML, and DeepTMHMM in local mode) will fail "
            "immediately with `invalid spec ... too many colons`. A desktop "
            "\"Connect to Server\" mount is named after the connection, "
            "which is where the colon usually comes from. Copy the project "
            "to a folder on this machine and point the run at that.")

    found = mount_for(text, proc_mounts=proc_mounts)
    if found is None:
        return None
    point, fstype, options = found
    if fstype.startswith(FUSE_PREFIX) and ALLOW_OTHER not in options:
        return (
            f"This folder is on a {fstype} mount ({point}) that only your "
            "own user can read. Docker resolves a bind mount as root, so a "
            "container would be handed an empty directory -- which shows up "
            "as a tool finding no sequences rather than as a permissions "
            "error. Copy the project to a folder on this machine, or "
            "remount the share with the `allow_other` option.")
    return None


def usable_by_docker(path, proc_mounts="/proc/mounts"):
    """True when a container can be given this folder."""
    return docker_problem(path, proc_mounts=proc_mounts) is None
