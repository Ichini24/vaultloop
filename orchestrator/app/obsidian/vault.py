"""Reading and (atomically) writing notes in the Obsidian vault.

The agent only ever *creates* new notes under an `Agent Records/` subfolder of
the project's vault directory — it never edits user-authored notes. Combined
with Obsidian's built-in File Recovery this is the context-pollution safety net
agreed in the design.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import tempfile
from pathlib import Path

from app.obsidian.frontmatter import render_frontmatter
from app.settings import ProjectConfig

AGENT_RECORDS_DIR = "Agent Records"
CODEBASE_MAP_DIR = "Codebase Map"


def _slugify(text: str, max_len: int = 60) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")
    return slug[:max_len] or "record"


def _note_filename(title: str, max_len: int = 80) -> str:
    """Title -> filename that an Obsidian [[Title]] wikilink resolves to:
    spaces are kept, only characters invalid in filenames/links are replaced."""
    name = re.sub(r'[\\/:*?"<>|\[\]#^]+', "-", title).strip(" .-")
    return name[:max_len] or "note"


class Vault:
    def __init__(self, root: Path):
        self.root = Path(root)

    def project_dir(self, project: ProjectConfig) -> Path:
        return self.root / project.vault_subdir

    def iter_markdown(self, project: ProjectConfig):
        base = self.project_dir(project)
        if not base.is_dir():
            return
        for path in sorted(base.rglob("*.md")):
            if path.is_file():
                yield path

    def atomic_write(self, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def write_codebase_note(
        self,
        project: ProjectConfig,
        *,
        title: str,
        related_modules: list[str],
        body: str,
    ) -> Path:
        """Create/update one note of the generated codebase map.

        The filename is derived from the title (not timestamped) so re-running
        onboarding refreshes the map in place instead of duplicating it.
        """
        meta = {
            "type": "codebase_note",
            "project_id": project.id,
            "project": project.name,
            "related_modules": related_modules,
            "created": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
        path = (
            self.project_dir(project)
            / AGENT_RECORDS_DIR
            / CODEBASE_MAP_DIR
            / f"{_note_filename(title)}.md"
        )
        content = render_frontmatter(meta, f"# {title}\n\n{body.strip()}\n")
        self.atomic_write(path, content)
        return path

    def write_implementation_record(
        self,
        project: ProjectConfig,
        *,
        parent_task: str,
        related_modules: list[str],
        status: str,
        body: str,
    ) -> Path:
        """Create the implementation-record note that bridges Obsidian <-> code."""
        now = dt.datetime.now()
        meta = {
            "type": "implementation_record",
            "project_id": project.id,
            "project": project.name,
            "parent_task": parent_task,
            "related_modules": related_modules,
            "status": status,
            "created": now.strftime("%Y-%m-%d %H:%M"),
        }
        title = f"{now.strftime('%Y-%m-%d')} {parent_task}"
        filename = f"{now.strftime('%Y%m%d-%H%M%S')}-{_slugify(parent_task)}.md"
        path = self.project_dir(project) / AGENT_RECORDS_DIR / filename
        content = render_frontmatter(meta, f"# {title}\n\n{body.strip()}\n")
        self.atomic_write(path, content)
        return path
