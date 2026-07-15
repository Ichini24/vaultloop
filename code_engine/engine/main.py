"""Code Engine service: AST indexing, repo maps, focused context, workspace
writes and test execution. CPU-only by design."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from engine.context import build_focus_context
from engine.repo_map import SymbolIndex, render_repo_map
from engine.test_runner import run_tests

PROJECTS_ROOT = Path(os.getenv("PROJECTS_ROOT", "/projects")).resolve()
CACHE_DIR = Path(os.getenv("CACHE_DIR", "/data/cache"))

app = FastAPI(title="Task Optimizer Code Engine")
index = SymbolIndex(CACHE_DIR)


def _safe_root(raw: str) -> Path:
    root = Path(raw).resolve()
    if root != PROJECTS_ROOT and PROJECTS_ROOT not in root.parents:
        raise HTTPException(400, f"root must be under {PROJECTS_ROOT}")
    if not root.is_dir():
        raise HTTPException(404, f"project root {root} does not exist")
    return root


class ProjectRequest(BaseModel):
    root: str
    languages: list[str] = Field(default_factory=lambda: ["python"])


class FocusRequest(ProjectRequest):
    symbols: list[str]


class ApplyRequest(BaseModel):
    root: str
    files: list[dict]  # [{"path": ..., "content": ...}]


class TestRequest(BaseModel):
    root: str
    command: str


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/projects/index")
async def index_project(body: ProjectRequest):
    root = _safe_root(body.root)
    symbols = index.build(root, body.languages)
    return {"root": str(root), "symbols": len(symbols), "files": len({s.path for s in symbols})}


@app.post("/repo-map")
async def repo_map(body: ProjectRequest):
    root = _safe_root(body.root)
    symbols = index.get(root, body.languages)
    return {"repo_map": render_repo_map(symbols)}


@app.post("/context/focus")
async def focus(body: FocusRequest):
    root = _safe_root(body.root)
    symbols = index.get(root, body.languages)
    context = build_focus_context(root, body.languages, symbols, body.symbols)
    return {"context": context}


@app.post("/workspace/apply")
async def apply_files(body: ApplyRequest):
    root = _safe_root(body.root)
    written: list[str] = []
    for f in body.files:
        rel = str(f.get("path", "")).lstrip("/")
        content = f.get("content")
        if not rel or content is None:
            raise HTTPException(422, "each file needs 'path' and 'content'")
        target = (root / rel).resolve()
        if root not in target.parents and target != root:
            raise HTTPException(400, f"path escapes project root: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(content), encoding="utf-8")
        written.append(rel)
    return {"written": written}


@app.post("/tests/run")
async def tests(body: TestRequest):
    root = _safe_root(body.root)
    return run_tests(root, body.command)
