"""Lightweight persistent registry of workflow runs (the graph state itself
lives in the LangGraph SQLite checkpointer; this only tracks run listing and
coarse status for the UI)."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
from pathlib import Path


class RunRegistry:
    def __init__(self, path: Path):
        self._path = path
        self._lock = asyncio.Lock()
        self._runs: dict[str, dict] = {}
        if path.exists():
            try:
                self._runs = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                self._runs = {}

    async def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._runs, indent=2), encoding="utf-8")
        tmp.replace(self._path)

    async def create(self, run_id: str, project_id: str, source: str) -> dict:
        async with self._lock:
            record = {
                "run_id": run_id,
                "project_id": project_id,
                "source": source,
                "status": "running",
                "created": dt.datetime.now().isoformat(timespec="seconds"),
                "error": None,
            }
            self._runs[run_id] = record
            await self._save()
            return record

    async def set_status(self, run_id: str, status: str, error: str | None = None) -> None:
        async with self._lock:
            if run_id in self._runs:
                self._runs[run_id]["status"] = status
                self._runs[run_id]["error"] = error
                await self._save()

    def get(self, run_id: str) -> dict | None:
        return self._runs.get(run_id)

    def list(self) -> list[dict]:
        return sorted(self._runs.values(), key=lambda r: r["created"], reverse=True)
