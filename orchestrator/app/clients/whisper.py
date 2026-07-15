"""HTTP client for the Whisper audio-processor service."""

from __future__ import annotations

import httpx


class WhisperClient:
    def __init__(self, base_url: str):
        self._base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(timeout=3600.0)

    async def transcribe(self, filename: str, data: bytes) -> str:
        resp = await self._client.post(
            f"{self._base_url}/transcribe",
            files={"file": (filename, data)},
        )
        resp.raise_for_status()
        return resp.json()["text"]
