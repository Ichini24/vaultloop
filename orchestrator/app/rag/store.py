"""ChromaDB wrapper implementing hybrid search: strict metadata filter first,
then semantic similarity within the filtered set."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from app.rag.chunking import Chunk

COLLECTION = "obsidian_notes"


@dataclass
class RetrievedChunk:
    text: str
    metadata: dict
    distance: float


class VectorStore:
    def __init__(self, host: str, port: int):
        import chromadb

        self._client = chromadb.HttpClient(host=host, port=port)
        self._collection = self._client.get_or_create_collection(
            COLLECTION, metadata={"hnsw:space": "cosine"}
        )

    # chromadb's client is sync; run calls in a thread so we don't block the loop
    async def upsert(self, chunks: list[Chunk], embeddings: list[list[float]]) -> None:
        if not chunks:
            return
        await asyncio.to_thread(
            self._collection.upsert,
            ids=[c.id for c in chunks],
            embeddings=embeddings,
            documents=[c.text for c in chunks],
            metadatas=[c.metadata for c in chunks],
        )

    async def delete_project(self, project_id: str) -> None:
        await asyncio.to_thread(self._collection.delete, where={"project_id": project_id})

    async def delete_source(self, project_id: str, source_file: str) -> None:
        await asyncio.to_thread(
            self._collection.delete,
            where={"$and": [{"project_id": project_id}, {"source_file": source_file}]},
        )

    async def query(
        self,
        project_id: str,
        embedding: list[float],
        top_k: int = 5,
        doc_type: str | None = None,
    ) -> list[RetrievedChunk]:
        where: dict = {"project_id": project_id}
        if doc_type:
            where = {"$and": [{"project_id": project_id}, {"doc_type": doc_type}]}
        result = await asyncio.to_thread(
            self._collection.query,
            query_embeddings=[embedding],
            n_results=top_k,
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        retrieved: list[RetrievedChunk] = []
        for text, meta, dist in zip(
            result["documents"][0], result["metadatas"][0], result["distances"][0]
        ):
            retrieved.append(RetrievedChunk(text=text, metadata=meta or {}, distance=dist))
        return retrieved
