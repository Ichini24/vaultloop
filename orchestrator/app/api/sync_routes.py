"""Client<->host sync: replicate a project's code and vault folder over HTTP.

For remote hosting: a client that keeps the source of truth locally pushes
code/notes to the host before running the pipeline, and pulls generated code
and Agent Records back afterwards. Bodies and responses are raw tar.gz bytes
(see app/sync_files.py for the safety rules).
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response

from app.obsidian.vault import AGENT_RECORDS_DIR
from app.sync_files import extract_tree, pack_tree

router = APIRouter(prefix="/projects", tags=["sync"])

TAR_MEDIA_TYPE = "application/gzip"


def _project(request: Request, project_id: str):
    try:
        return request.app.state.config.project(project_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc))


def _code_root(request: Request, project) -> Path:
    root = Path(project.code_path).resolve()
    projects_root = request.app.state.env.projects_root.resolve()
    if not root.is_relative_to(projects_root):
        raise HTTPException(422, f"code_path {project.code_path!r} is not under {projects_root}")
    return root


def _tar_response(data: bytes, filename: str) -> Response:
    return Response(
        content=data,
        media_type=TAR_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


async def _extract_body(request: Request, target: Path, delete: bool) -> dict:
    data = await request.body()
    if not data:
        raise HTTPException(422, "empty body — send a tar.gz archive")
    try:
        return extract_tree(target, data, delete=delete)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get("/{project_id}/sync/code")
async def pull_code(request: Request, project_id: str):
    """Download the project's code tree (tar.gz; `.git`/caches excluded)."""
    project = _project(request, project_id)
    root = _code_root(request, project)
    if not root.is_dir():
        raise HTTPException(404, f"no code at {project.code_path!r} on the host — push first")
    return _tar_response(pack_tree(root), f"{project_id}-code.tar.gz")


@router.put("/{project_id}/sync/code")
async def push_code(request: Request, project_id: str, delete: bool = False):
    """Upload the project's code tree (tar.gz body). `delete=true` mirrors:
    host files missing from the archive are removed (`.git`/caches kept)."""
    project = _project(request, project_id)
    stats = await _extract_body(request, _code_root(request, project), delete)
    try:
        code_stats = await request.app.state.code_engine.index_project(
            project.code_path, project.languages
        )
    except Exception as exc:
        code_stats = {"error": str(exc)}
    return {"project_id": project_id, **stats, "code_index": code_stats}


@router.get("/{project_id}/sync/vault")
async def pull_vault(request: Request, project_id: str, records_only: bool = False):
    """Download the project's vault folder (tar.gz). `records_only=true` packs
    just `Agent Records/` — the safe default for a client that authors its own
    notes locally and only wants what the agent generated."""
    project = _project(request, project_id)
    root = request.app.state.vault.project_dir(project)
    subpath = AGENT_RECORDS_DIR if records_only else ""
    return _tar_response(
        pack_tree(root, subpath=subpath),
        f"{project_id}-{'records' if records_only else 'vault'}.tar.gz",
    )


@router.put("/{project_id}/sync/vault")
async def push_vault(
    request: Request, project_id: str, delete: bool = False, reindex: bool = True
):
    """Upload the project's vault folder (tar.gz body). User-initiated
    replication of the user's own notes — the pipeline never calls this."""
    project = _project(request, project_id)
    root = request.app.state.vault.project_dir(project)
    stats = await _extract_body(request, root, delete)
    vault_stats = None
    if reindex:
        vault_stats = await request.app.state.indexer.index_project(project)
    return {"project_id": project_id, **stats, "vault_index": vault_stats}
