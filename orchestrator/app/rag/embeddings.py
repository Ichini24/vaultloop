"""Embeddings via the Ollama /api/embed endpoint (nomic-embed-text by default)."""

from __future__ import annotations

import httpx

_BATCH = 32


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str):
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._client = httpx.AsyncClient(timeout=300.0)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), _BATCH):
            batch = texts[i : i + _BATCH]
            resp = await self._client.post(
                f"{self._base_url}/api/embed",
                json={"model": self._model, "input": batch},
            )
            resp.raise_for_status()
            out.extend(resp.json()["embeddings"])
        return out

    async def embed_one(self, text: str) -> list[float]:
        return (await self.embed([text]))[0]
