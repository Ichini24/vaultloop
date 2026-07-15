"""Vault -> vector store indexing: full project reindex, single-file updates,
and a background file-watcher for incremental sync."""

from __future__ import annotations

import logging
from pathlib import Path

from app.obsidian.frontmatter import parse_frontmatter
from app.obsidian.vault import Vault
from app.rag.chunking import chunk_markdown
from app.rag.embeddings import OllamaEmbedder
from app.rag.store import VectorStore
from app.settings import AppConfig, ProjectConfig

log = logging.getLogger(__name__)


class VaultIndexer:
    def __init__(self, vault: Vault, store: VectorStore, embedder: OllamaEmbedder, config: AppConfig):
        self._vault = vault
        self._store = store
        self._embedder = embedder
        self._config = config

    async def index_file(self, project: ProjectConfig, path: Path) -> int:
        rel = str(path.relative_to(self._vault.root))
        try:
            text = path.read_text(encoding="utf-8")
        except (FileNotFoundError, UnicodeDecodeError):
            await self._store.delete_source(project.id, rel)
            return 0
        meta, body = parse_frontmatter(text)
        chunks = chunk_markdown(
            body,
            project_id=project.id,
            project_name=project.name,
            source_file=rel,
            title=path.stem,
            frontmatter=meta,
            mtime=int(path.stat().st_mtime),
        )
        await self._store.delete_source(project.id, rel)
        if chunks:
            embeddings = await self._embedder.embed([c.text for c in chunks])
            await self._store.upsert(chunks, embeddings)
        return len(chunks)

    async def index_project(self, project: ProjectConfig) -> dict:
        await self._store.delete_project(project.id)
        files = 0
        chunks = 0
        for path in self._vault.iter_markdown(project):
            chunks += await self.index_file(project, path)
            files += 1
        log.info("indexed project=%s files=%d chunks=%d", project.id, files, chunks)
        return {"project_id": project.id, "files": files, "chunks": chunks}

    def _project_for_path(self, path: Path) -> ProjectConfig | None:
        try:
            rel = path.relative_to(self._vault.root)
        except ValueError:
            return None
        for project in self._config.projects:
            if rel.parts and rel.parts[0] == project.vault_subdir:
                return project
        return None

    async def watch(self) -> None:
        """Watch the vault for markdown changes and reindex incrementally."""
        from watchfiles import awatch

        log.info("vault watcher started on %s", self._vault.root)
        async for changes in awatch(self._vault.root):
            for _change, raw_path in changes:
                path = Path(raw_path)
                if path.suffix.lower() != ".md":
                    continue
                project = self._project_for_path(path)
                if project is None:
                    continue
                try:
                    n = await self.index_file(project, path)
                    log.info("reindexed %s (%d chunks)", path, n)
                except Exception:
                    log.exception("failed to reindex %s", path)
