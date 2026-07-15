"""Safe tar pack/extract used by the client<->host sync API."""

import io
import tarfile

import pytest

from app.sync_files import extract_tree, pack_tree


def make_tree(root):
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.py").write_text("a = 1\n")
    (root / "README.md").write_text("# hi\n")
    (root / ".git").mkdir()
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (root / "__pycache__").mkdir()
    (root / "__pycache__" / "a.pyc").write_bytes(b"\x00")


def evil_archive(name: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo(name)
        info.size = 4
        tar.addfile(info, io.BytesIO(b"evil"))
    return buf.getvalue()


def test_round_trip_excludes_git_and_caches(tmp_path):
    src, dst = tmp_path / "src_tree", tmp_path / "dst_tree"
    make_tree(src)
    data = pack_tree(src)
    stats = extract_tree(dst, data)
    assert stats == {"files": 2, "deleted": 0}
    assert (dst / "src" / "a.py").read_text() == "a = 1\n"
    assert (dst / "README.md").exists()
    assert not (dst / ".git").exists() and not (dst / "__pycache__").exists()


def test_pack_subpath_and_missing_dir(tmp_path):
    root = tmp_path / "proj"
    (root / "Agent Records").mkdir(parents=True)
    (root / "Agent Records" / "r.md").write_text("record")
    (root / "Note.md").write_text("user note")

    dst = tmp_path / "out"
    extract_tree(dst, pack_tree(root, subpath="Agent Records"))
    assert (dst / "Agent Records" / "r.md").exists(), "archive paths stay relative to root"
    assert not (dst / "Note.md").exists()

    # a project folder that doesn't exist yet packs to an empty archive
    assert extract_tree(tmp_path / "out2", pack_tree(tmp_path / "nope")) == {
        "files": 0, "deleted": 0,
    }


@pytest.mark.parametrize("name", ["../evil.txt", "/etc/evil", "a/../../evil"])
def test_traversal_is_rejected_before_writing(tmp_path, name):
    dst = tmp_path / "dst"
    with pytest.raises(ValueError, match="unsafe path"):
        extract_tree(dst, evil_archive(name))
    assert not (tmp_path / "evil.txt").exists()


def test_symlink_members_are_rejected(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tar.addfile(info)
    with pytest.raises(ValueError, match="unsupported member type"):
        extract_tree(tmp_path / "dst", buf.getvalue())


def test_delete_mirrors_but_keeps_excluded(tmp_path):
    src, dst = tmp_path / "src_tree", tmp_path / "dst_tree"
    make_tree(src)
    make_tree(dst)
    (dst / "stale.py").write_text("gone soon")

    stats = extract_tree(dst, pack_tree(src), delete=True)
    assert stats["deleted"] == 1
    assert not (dst / "stale.py").exists()
    assert (dst / ".git" / "HEAD").exists(), "mirror mode must never touch .git"


def test_corrupt_body_raises_value_error(tmp_path):
    with pytest.raises(ValueError, match="not a valid tar.gz"):
        extract_tree(tmp_path / "dst", b"not a tarball")
