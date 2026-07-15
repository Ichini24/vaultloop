"""Orchestrator entrypoint: wires config, services, the LangGraph, and the API."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import chat_routes, project_routes, sync_routes, workflow_routes
from app.chat.service import ChatService
from app.clients.code_engine import CodeEngineClient
from app.clients.whisper import WhisperClient
from app.graph.nodes import WorkflowNodes
from app.graph.workflow import build_graph
from app.llm.router import ModelRouter
from app.obsidian.vault import Vault
from app.onboarding import OnboardingService
from app.rag.embeddings import OllamaEmbedder
from app.rag.indexer import VaultIndexer
from app.rag.store import VectorStore
from app.runs import RunRegistry
from app.settings import get_env, load_config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    import aiosqlite
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    env = get_env()
    config = load_config()
    env.data_dir.mkdir(parents=True, exist_ok=True)

    conn = await aiosqlite.connect(str(env.data_dir / "checkpoints.sqlite"))
    checkpointer = AsyncSqliteSaver(conn)

    router = ModelRouter(config, env)
    store = VectorStore(env.chroma_host, env.chroma_port)
    embedder = OllamaEmbedder(env.ollama_url, config.embedding.model)
    code_engine = CodeEngineClient(env.code_engine_url)
    whisper = WhisperClient(env.whisper_url)
    vault = Vault(env.vault_root)
    indexer = VaultIndexer(vault, store, embedder, config)

    nodes = WorkflowNodes(
        config=config,
        router=router,
        store=store,
        embedder=embedder,
        code_engine=code_engine,
        whisper=whisper,
        vault=vault,
        indexer=indexer,
    )

    app.state.env = env
    app.state.config = config
    app.state.graph = build_graph(nodes, checkpointer)
    app.state.registry = RunRegistry(env.data_dir / "runs.json")
    app.state.indexer = indexer
    app.state.code_engine = code_engine
    app.state.vault = vault
    app.state.chat_service = ChatService(config, router, store, embedder, code_engine)
    app.state.onboarding = OnboardingService(config, router, code_engine, vault, indexer)
    app.state.background_tasks = set()

    watcher_task = None
    if env.watch_vault:
        watcher_task = asyncio.create_task(indexer.watch())

    log.info(
        "orchestrator up: %d projects, routing=%s",
        len(config.projects),
        config.routing,
    )
    try:
        yield
    finally:
        if watcher_task:
            watcher_task.cancel()
        for task in list(app.state.background_tasks):
            task.cancel()
        await conn.close()


app = FastAPI(title="Task Optimizer Orchestrator", lifespan=lifespan)
app.include_router(workflow_routes.router)
app.include_router(chat_routes.router)
app.include_router(project_routes.router)
app.include_router(sync_routes.router)


@app.middleware("http")
async def _bearer_auth(request, call_next):
    """When API_TOKEN is set, everything except /health requires
    `Authorization: Bearer <token>` — for remote (client<->host) deployments."""
    import secrets
    from starlette.responses import JSONResponse

    token = os.getenv("API_TOKEN", "")
    if token and request.url.path != "/health":
        supplied = request.headers.get("authorization", "")
        if not secrets.compare_digest(supplied, f"Bearer {token}"):
            return JSONResponse({"detail": "unauthorized"}, status_code=401)
    return await call_next(request)


@app.get("/health")
async def health():
    return {"status": "ok"}
