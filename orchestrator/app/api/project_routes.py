"""Project endpoints: listing, vault indexing, repo-map building/inspection."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

router = APIRouter(prefix="/projects", tags=["projects"])


def _project(request: Request, project_id: str):
    try:
        return request.app.state.config.project(project_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc))


@router.get("")
async def list_projects(request: Request):
    return [p.model_dump() for p in request.app.state.config.projects]


@router.post("/{project_id}/index")
async def index_project(request: Request, project_id: str):
    """Full (re)initialization: index the vault into the vector DB and build
    the AST index + repo map for the codebase."""
    project = _project(request, project_id)
    vault_stats = await request.app.state.indexer.index_project(project)
    try:
        code_stats = await request.app.state.code_engine.index_project(
            project.code_path, project.languages
        )
    except Exception as exc:
        code_stats = {"error": str(exc)}
    return {"vault": vault_stats, "code": code_stats}


@router.post("/{project_id}/onboard")
async def onboard_project(request: Request, project_id: str):
    """Onboard an existing codebase: build the repo map, generate the wikilinked
    codebase-map notes in the vault (Agent Records/Codebase Map/), and index
    everything. Safe to re-run — notes are refreshed in place."""
    project = _project(request, project_id)
    try:
        return await request.app.state.onboarding.onboard(project)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get("/{project_id}/repo-map")
async def repo_map(request: Request, project_id: str):
    project = _project(request, project_id)
    text = await request.app.state.code_engine.repo_map(project.code_path, project.languages)
    return {"project_id": project_id, "repo_map": text}
