"""HTTP client for the CPU-only Code Engine service (tree-sitter / tests)."""

from __future__ import annotations

import httpx


class CodeEngineClient:
    def __init__(self, base_url: str):
        self._base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(timeout=900.0)

    async def index_project(self, root: str, languages: list[str]) -> dict:
        resp = await self._client.post(
            f"{self._base_url}/projects/index",
            json={"root": root, "languages": languages},
        )
        resp.raise_for_status()
        return resp.json()

    async def repo_map(self, root: str, languages: list[str]) -> str:
        resp = await self._client.post(
            f"{self._base_url}/repo-map",
            json={"root": root, "languages": languages},
        )
        resp.raise_for_status()
        return resp.json()["repo_map"]

    async def focus(self, root: str, languages: list[str], symbols: list[str]) -> str:
        """Module-focus: symbol bodies + base classes + usages, as one text blob."""
        resp = await self._client.post(
            f"{self._base_url}/context/focus",
            json={"root": root, "languages": languages, "symbols": symbols},
        )
        resp.raise_for_status()
        return resp.json()["context"]

    async def apply_files(self, root: str, files: list[dict]) -> dict:
        resp = await self._client.post(
            f"{self._base_url}/workspace/apply",
            json={"root": root, "files": files},
        )
        resp.raise_for_status()
        return resp.json()

    async def run_tests(self, root: str, command: str) -> dict:
        resp = await self._client.post(
            f"{self._base_url}/tests/run",
            json={"root": root, "command": command},
        )
        resp.raise_for_status()
        return resp.json()  # {"passed": bool, "exit_code": int, "output": str}
