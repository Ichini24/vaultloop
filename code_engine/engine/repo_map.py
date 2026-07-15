"""Repo Map: compress a codebase into file paths + symbol signatures.

The map is small enough (a few thousand tokens) to hand to the local planner
model so it can *route* to the right code without reading the project.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict
from pathlib import Path

from engine.parsing import Symbol, parse_project

CACHE_TTL_S = 300


class SymbolIndex:
    """Per-project symbol index with a small on-disk cache."""

    def __init__(self, cache_dir: Path):
        self._cache_dir = cache_dir
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._memory: dict[str, tuple[float, list[Symbol]]] = {}

    def _key(self, root: Path, languages: list[str]) -> str:
        return f"{root}::{','.join(sorted(languages))}"

    def build(self, root: Path, languages: list[str]) -> list[Symbol]:
        symbols = parse_project(root, languages)
        self._memory[self._key(root, languages)] = (time.time(), symbols)
        cache_file = self._cache_file(root)
        cache_file.write_text(
            json.dumps([asdict(s) for s in symbols]), encoding="utf-8"
        )
        return symbols

    def get(self, root: Path, languages: list[str]) -> list[Symbol]:
        key = self._key(root, languages)
        cached = self._memory.get(key)
        if cached and time.time() - cached[0] < CACHE_TTL_S:
            return cached[1]
        return self.build(root, languages)

    def _cache_file(self, root: Path) -> Path:
        safe = str(root).strip("/").replace("/", "__")
        return self._cache_dir / f"{safe}.json"


def render_repo_map(symbols: list[Symbol]) -> str:
    """Render the compressed tree, e.g.:

    src/auth/auth_service.py
      class AuthInterface
      class BaseAuth(AuthInterface)
        def login
    """
    by_file: dict[str, list[Symbol]] = {}
    for s in symbols:
        by_file.setdefault(s.path, []).append(s)

    lines: list[str] = []
    for path in sorted(by_file):
        lines.append(path)
        for s in sorted(by_file[path], key=lambda x: x.start_line):
            indent = "    " if s.parent else "  "
            bases = f"({', '.join(s.bases)})" if s.bases else ""
            lines.append(f"{indent}{s.kind} {s.name}{bases}")
    return "\n".join(lines)
