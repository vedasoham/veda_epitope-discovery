"""Catching the folders a containerised tool cannot be given.

Both cases here are taken from a real failure: a project pointed at a
GNOME "Connect to Server" share, where Vaxign-ML died in 0.19 s with
`docker: invalid spec: ... too many colons`. The second case is what
would have happened next had the colon been quoted away -- the mount is
readable only by its owner, and dockerd is root.
"""

from pathlib import Path

import pytest

from backend.services import bindmount

#: The mount line the real failure came from, verbatim apart from the
#: field order /proc/mounts uses.
GVFS = ("gvfsd-fuse /run/user/1000/gvfs fuse.gvfsd-fuse "
        "rw,nosuid,nodev,relatime,user_id=1000,group_id=1000 0 0")
ROOT = "/dev/sda2 / ext4 rw,relatime 0 0"
HOME = "/dev/sdb1 /home ext4 rw,relatime 0 0"
SSHFS_OPEN = ("user@host:/data /mnt/share fuse.sshfs "
              "rw,nosuid,nodev,allow_other 0 0")
SSHFS_SHUT = "user@host:/data /mnt/closed fuse.sshfs rw,nosuid,nodev 0 0"


@pytest.fixture
def mounts(tmp_path):
    """Write a /proc/mounts stand-in and return its path."""
    def write(*lines):
        path = tmp_path / "mounts"
        path.write_text("\n".join(lines) + "\n")
        return str(path)
    return write


# --- the colon, which is what actually bit ----------------------------------

def test_a_path_with_a_colon_is_refused(mounts):
    path = ("/run/user/1000/gvfs/sftp:host=10.0.0.5/home/cxbl/Desktop/"
            "soham/veda_pipeline/recheck-pipeline/testing-10")
    problem = bindmount.docker_problem(path, proc_mounts=mounts(ROOT, GVFS))
    assert problem is not None
    assert "colon" in problem


def test_the_colon_is_caught_without_consulting_the_mount_table(tmp_path):
    """It fails the same way wherever the folder is, so say so regardless."""
    missing = str(tmp_path / "no-such-mounts")
    assert bindmount.docker_problem("/data/host:1234/run",
                                    proc_mounts=missing) is not None


def test_the_message_names_the_tools_that_will_fail(mounts):
    problem = bindmount.docker_problem("/mnt/a:b", proc_mounts=mounts(ROOT))
    assert "Vaxign-ML" in problem and "DeepTMHMM" in problem


# --- the FUSE mount root cannot read ----------------------------------------

def test_a_user_only_fuse_mount_is_refused(mounts):
    table = mounts(ROOT, SSHFS_SHUT)
    problem = bindmount.docker_problem("/mnt/closed/project",
                                       proc_mounts=table)
    assert problem is not None
    assert "root" in problem
    assert "fuse.sshfs" in problem and "/mnt/closed" in problem


def test_allow_other_makes_a_fuse_mount_acceptable(mounts):
    table = mounts(ROOT, SSHFS_OPEN)
    assert bindmount.docker_problem("/mnt/share/project",
                                    proc_mounts=table) is None


def test_a_plain_local_folder_is_fine(mounts):
    table = mounts(ROOT, HOME, GVFS)
    path = "/home/someone/Desktop/veda/data"
    assert bindmount.docker_problem(path, proc_mounts=table) is None
    assert bindmount.usable_by_docker(path, proc_mounts=table) is True


def test_this_checkout_is_somewhere_a_container_can_be_given():
    """The real fix, against the running machine's real mount table.

    Asks about wherever this checkout actually sits, rather than about the
    one absolute path it was written on. The property worth holding is that
    a working copy is mountable, and a failure here is worth seeing: it
    means Vaxign-ML and local DeepTMHMM cannot run from this clone either.
    """
    here = Path(__file__).resolve().parent.parent
    problem = bindmount.docker_problem(str(here))
    assert problem is None, problem


# --- picking the right mount ------------------------------------------------

def test_the_longest_matching_mountpoint_wins(mounts):
    """A share mounted inside another filesystem is the one that counts."""
    table = mounts(ROOT, HOME, SSHFS_SHUT)
    point, fstype, _ = bindmount.mount_for("/mnt/closed/deep/inside",
                                           proc_mounts=table)
    assert (point, fstype) == ("/mnt/closed", "fuse.sshfs")


def test_a_path_on_no_listed_mount_has_no_mount(mounts):
    assert bindmount.mount_for("/elsewhere/x", proc_mounts=mounts(HOME)) \
        is None


def test_an_unreadable_mount_table_is_not_an_error(tmp_path):
    missing = str(tmp_path / "nope")
    assert bindmount.mount_for("/anything", proc_mounts=missing) is None
    assert bindmount.docker_problem("/anything", proc_mounts=missing) is None


def test_a_mountpoint_with_a_space_is_parsed(mounts):
    table = mounts(ROOT, "/dev/sdc1 /media/My\\040Disk ext4 rw 0 0")
    point, _, _ = bindmount.mount_for("/media/My Disk/project",
                                      proc_mounts=table)
    assert point == "/media/My Disk"


def test_a_mount_is_its_own_folder(mounts):
    table = mounts(ROOT, SSHFS_SHUT)
    assert bindmount.docker_problem("/mnt/closed", proc_mounts=table) \
        is not None
