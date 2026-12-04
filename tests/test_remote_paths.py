"""Folders that live on another machine.

A path copied out of a file manager is a URI, and a URI cannot be opened:
every tool this app runs is a separate process that takes a filename. These
tests pin the translation from the one to the other, and the refusal when
there is nothing to translate to.
"""

from pathlib import Path

import pytest

from backend import projects


@pytest.fixture
def mounted(monkeypatch, tmp_path):
    """Pretend an SFTP server is mounted, the way a desktop mounts one."""
    mount = tmp_path / "gvfs" / "sftp:host=10.0.0.5,user=bob"
    mount.mkdir(parents=True)
    monkeypatch.setattr(projects, "remote_mounts",
                        lambda: [("SFTP 10.0.0.5", mount)])
    return mount


# --- reading the URI --------------------------------------------------------

def test_the_form_a_file_manager_puts_on_the_clipboard(mounted):
    """One slash after the scheme, which is what gets copied."""
    assert projects.resolve_uri("sftp:/10.0.0.5/home/bob/data") == \
        mounted / "home/bob/data"


def test_the_two_slash_form(mounted):
    assert projects.resolve_uri("sftp://10.0.0.5/home/bob/data") == \
        mounted / "home/bob/data"


def test_a_user_and_port_are_not_part_of_the_host(mounted):
    assert projects.resolve_uri("sftp://bob@10.0.0.5:22/home/bob") == \
        mounted / "home/bob"


def test_the_server_root(mounted):
    assert projects.resolve_uri("sftp://10.0.0.5") == mounted


def test_an_ordinary_path_is_not_a_uri(mounted):
    assert projects.resolve_uri("/home/bob/data") is None
    assert projects.resolve_uri("relative/path") is None


def test_a_windows_drive_letter_is_not_a_scheme(mounted):
    """`C:/data` must not be read as a mountable "c" scheme."""
    assert projects.resolve_uri("C:/data") is None


def test_an_unmounted_server_resolves_to_nothing(mounted):
    assert projects.resolve_uri("sftp://192.168.1.99/home/bob") is None


def test_the_wrong_scheme_for_that_mount(mounted):
    """The host is mounted over SFTP; an SMB URI for it is not that mount."""
    assert projects.resolve_uri("smb://10.0.0.5/share") is None


# --- what validate_directory does with one ----------------------------------

def test_a_mounted_uri_is_accepted_as_its_real_path(mounted):
    (mounted / "home/bob/data").mkdir(parents=True)
    resolved = projects.validate_directory("sftp:/10.0.0.5/home/bob/data",
                                           expect_existing=True)
    assert resolved == (mounted / "home/bob/data").resolve()


def test_an_unmounted_uri_says_to_mount_it(mounted):
    with pytest.raises(projects.ProjectError) as caught:
        projects.validate_directory("sftp://192.168.1.99/home/bob")
    message = str(caught.value)
    assert "not mounted" in message
    assert "sshfs" in message            # tells them how
    assert "relative path" not in message  # not the wrong advice


def test_a_relative_path_still_gets_the_relative_path_message(mounted):
    with pytest.raises(projects.ProjectError) as caught:
        projects.validate_directory("some/where")
    assert "full path starting with /" in str(caught.value)


# --- knowing a folder is remote ---------------------------------------------

def test_a_folder_under_the_mount_is_reported_as_remote(mounted):
    deep = mounted / "home/bob/data"
    deep.mkdir(parents=True)
    found = projects.remote_mount_for(deep)
    assert found is not None and found[0] == "SFTP 10.0.0.5"


def test_the_mount_point_itself_counts(mounted):
    assert projects.remote_mount_for(mounted) is not None


def test_a_local_folder_is_not_remote(mounted, tmp_path):
    local = tmp_path / "local"
    local.mkdir()
    assert projects.remote_mount_for(local) is None


# --- labelling --------------------------------------------------------------

def test_a_gvfs_name_becomes_something_readable():
    assert projects._gvfs_label("sftp:host=10.0.0.5,user=bob") == "SFTP 10.0.0.5"
    assert projects._gvfs_label("smb-share:server=nas,share=data") \
        .startswith("SMB-SHARE")


def test_an_unparseable_name_is_left_alone():
    assert projects._gvfs_label("something-odd") == "something-odd"


def test_remote_mounts_reads_proc_mounts(monkeypatch, tmp_path):
    share = tmp_path / "lab_share"
    share.mkdir()
    fake = tmp_path / "mounts"
    fake.write_text(
        f"cxbl@10.0.0.5:/home/cxbl/data {share} fuse.sshfs ro,nosuid 0 0\n"
        f"/dev/nvme0n1p1 / ext4 rw,relatime 0 0\n")

    real_open = open

    def fake_open(path, *a, **k):
        if str(path) == "/proc/mounts":
            return real_open(fake, *a, **k)
        return real_open(path, *a, **k)

    monkeypatch.setattr("builtins.open", fake_open)
    monkeypatch.setattr(projects, "_gvfs_root", lambda: tmp_path / "no-gvfs")

    found = projects.remote_mounts()
    assert [label for label, _ in found] == ["lab_share (10.0.0.5)"]
    assert found[0][1] == share
