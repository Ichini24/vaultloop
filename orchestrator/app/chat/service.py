"""Project chat: RAG over the Obsidian vault + repo map, via the 'chat' stage."""

from __future__ import annotations

from app.clients.code_engine import CodeEngineClient
from app.graph import prompts
from app.llm.router import ModelRouter
from app.rag.embeddings import OllamaEmbedder
from app.rag.store import VectorStore
from app.settings import AppConfig

MAX_REPO_MAP_CHARS = 16000
MAX_NOTES_CHARS = 12000


class ChatService:
    def __init__(
        self,
        config: AppConfig,
        router: ModelRouter,
        store: VectorStore,
        embedder: OllamaEmbedder,
        code_engine: CodeEngineClient,
    ):
        self._config = config
        self._router = router
        self._store = store
        self._embedder = embedder
        self._code_engine = code_engine

    async def ask(self, project_id: str, question: str) -> dict:
        project = self._config.project(project_id)

        embedding = await self._embedder.embed_one(question)
        retrieved = await self._store.query(
            project.id, embedding, top_k=self._config.pipeline.top_k_notes
        )
        notes_context = "\n\n---\n\n".join(r.text for r in retrieved)[:MAX_NOTES_CHARS]

        try:
            repo_map = await self._code_engine.repo_map(project.code_path, project.languages)
        except Exception:
            repo_map = "(repository map unavailable)"

        answer = await self._router.complete(
            "chat",
            system=prompts.CHAT_SYSTEM.format(project_name=project.name),
            prompt=prompts.CHAT_USER.format(
                notes_context=notes_context or "(no notes found)",
                repo_map=repo_map[:MAX_REPO_MAP_CHARS],
                question=question,
            ),
        )
        return {
            "answer": answer,
            "sources": [r.metadata.get("source_file", "") for r in retrieved],
        }
