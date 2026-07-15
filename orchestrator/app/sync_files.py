"""Safe tar.gz packing/extraction for the client<->host sync API.

These are *user-initiated* file transfers (a client replicating its own code
and vault to/from the host) — not an agent write path. The pipeline never
calls this module; the LLM never composes these bytes.

Safety rules enforced on extraction:
- only regular files and directories (no symlinks/hardlinks/devices);
- no absolute paths, no `..` traversal — every member must resolve inside the
  target root;
- excluded directories (`.git`, virtualenvs, caches) are never written and
  never deleted;
- files are written atomically (temp file + rename), like all vault writes.
"""

from __future__ import annotations

import gzip
import io
import os
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

# Directory names that are never packed, extracted, or deleted. `.git` keeps
# history client-side; the rest are heavy derived artifacts.
DEFAULT_EXCLUDES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        "node_modules",
        ".venv",
        "venv",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".idea",
        ".vscode",
        ".obsidian",
        ".trash",
    }
)


def _is_excluded(rel: PurePosixPath, excludes: frozenset[str]) -> bool:
    return any(part in excludes for part in rel.parts)


def _validate_member_path(name: str) -> PurePosixPath:
    rel = PurePosixPath(name)
    if rel.is_absolute() or any(part in ("..", "") for part in rel.parts) or not rel.parts:
        raise ValueError(f"unsafe path in archive: {name!r}")
    return rel


def pack_tree(
    root: Path,
    subpath: str = "",
    excludes: frozenset[str] = DEFAULT_EXCLUDES,
) -> bytes:
    """Pack `root/subpath` into a tar.gz (paths in the archive relative to root).

    A missing directory packs to an empty archive — replicating "nothing yet"
    is not an error.
    """
    root = root.resolve()
    base = (root / subpath).resolve() if subpath else root
    if not str(base).startswith(str(root)):
        raise ValueError(f"subpath escapes root: {subpath!r}")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        if base.is_dir():
            for path in sorted(base.rglob("*")):
                if not path.is_file() or path.is_symlink():
                    continue
                rel = PurePosixPath(path.relative_to(root).as_posix())
                if _is_excluded(rel, excludes):
                    continue
                tar.add(path, arcname=str(rel), recursive=False)
    return buf.getvalue()


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def extract_tree(
    root: Path,
    data: bytes,
    *,
    delete: bool = False,
    excludes: frozenset[str] = DEFAULT_EXCLUDES,
) -> dict:
    """Extract a tar.gz produced by `pack_tree` (or a compatible client) into
    `root`. With `delete=True`, files under root that are not in the archive
    are removed afterwards (mirror mode) — excluded dirs are never touched.

    The whole archive is validated before anything is written.
    """
    try:
        raw = gzip.decompress(data)
    except (OSError, EOFError) as exc:
        raise ValueError(f"body is not a valid tar.gz archive: {exc}")

    members: list[tuple[tarfile.TarInfo, PurePosixPath]] = []
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tar:
            for info in tar.getmembers():
                rel = _validate_member_path(info.name)
                if info.isdir() or _is_excluded(rel, excludes):
                    continue
                if not info.isreg():
                    raise ValueError(f"unsupported member type in archive: {info.name!r}")
                members.append((info, rel))

            root.mkdir(parents=True, exist_ok=True)
            root = root.resolve()
            written: set[PurePosixPath] = set()
            for info, rel in members:
                target = (root / str(rel)).resolve()
                if not str(target).startswith(str(root) + os.sep):
                    raise ValueError(f"unsafe path in archive: {info.name!r}")
                fileobj = tar.extractfile(info)
                _atomic_write_bytes(target, fileobj.read() if fileobj else b"")
                written.add(rel)
    except tarfile.TarError as exc:
        raise ValueError(f"body is not a valid tar.gz archive: {exc}")

    deleted = 0
    if delete:
        for path in sorted(root.rglob("*"), reverse=True):
            rel = PurePosixPath(path.relative_to(root).as_posix())
            if _is_excluded(rel, excludes):
                continue
            if path.is_file() and rel not in written:
                path.unlink()
                deleted += 1
            elif path.is_dir() and not any(path.iterdir()):
                path.rmdir()
    return {"files": len(written), "deleted": deleted}
