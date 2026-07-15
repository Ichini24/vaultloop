"""Workflow endpoints: start runs (transcript or audio), inspect state,
approve/edit tasks at the HITL gate."""

from __future__ import annotations

import asyncio
import logging
import uuid

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from app.api.schemas import ApproveRequest, StartRunRequest
from app.graph.workflow import HITL_NODE

log = logging.getLogger(__name__)
router = APIRouter(prefix="/runs", tags=["workflow"])


def _config_for(run_id: str) -> dict:
    return {"configurable": {"thread_id": run_id}, "recursion_limit": 200}


async def _drive_graph(
    app_state, run_id: str, initial_state: dict | None, bootstrap: bool = False
) -> None:
    """Run/resume the graph until it interrupts (HITL) or finishes."""
    graph = app_state.graph
    registry = app_state.registry
    try:
        if bootstrap and initial_state:
            # project kick-off: build the vault index + repo map before planning
            project = app_state.config.project(initial_state["project_id"])
            await app_state.indexer.index_project(project)
            try:
                await app_state.code_engine.index_project(project.code_path, project.languages)
            except Exception:
                log.exception("bootstrap code indexing failed for %s", project.id)
        await graph.ainvoke(initial_state, _config_for(run_id))
        snapshot = await graph.aget_state(_config_for(run_id))
        if snapshot.next and HITL_NODE in snapshot.next:
            await registry.set_status(run_id, "awaiting_approval")
        else:
            status = snapshot.values.get("status", "completed")
            await registry.set_status(run_id, status)
    except Exception as exc:  # surface pipeline failures in the registry
        log.exception("run %s failed", run_id)
        await registry.set_status(run_id, "failed", error=str(exc))


def _start_background(
    request: Request, run_id: str, initial_state: dict | None, bootstrap: bool = False
) -> None:
    task = asyncio.create_task(
        _drive_graph(request.app.state, run_id, initial_state, bootstrap)
    )
    request.app.state.background_tasks.add(task)
    task.add_done_callback(request.app.state.background_tasks.discard)


@router.post("")
async def start_run(request: Request, body: StartRunRequest):
    config = request.app.state.config
    try:
        config.project(body.project_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc))
    run_id = uuid.uuid4().hex[:12]
    initial_state: dict = {"run_id": run_id, "project_id": body.project_id}
    if body.prompt:
        source = "prompt"
        initial_state["user_prompt"] = body.prompt
    else:
        source = "transcript"
        initial_state["transcript"] = body.transcript
    await request.app.state.registry.create(run_id, body.project_id, source)
    _start_background(request, run_id, initial_state, bootstrap=body.bootstrap)
    return {"run_id": run_id, "status": "running"}


@router.post("/audio")
async def start_run_audio(
    request: Request,
    project_id: str = Form(...),
    file: UploadFile = File(...),
):
    config = request.app.state.config
    try:
        config.project(project_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc))
    run_id = uuid.uuid4().hex[:12]
    uploads = request.app.state.env.data_dir / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    audio_path = uploads / f"{run_id}-{file.filename}"
    audio_path.write_bytes(await file.read())
    await request.app.state.registry.create(run_id, project_id, "audio")
    _start_background(
        request,
        run_id,
        {"run_id": run_id, "project_id": project_id, "audio_path": str(audio_path)},
    )
    return {"run_id": run_id, "status": "running"}


@router.get("")
async def list_runs(request: Request):
    return request.app.state.registry.list()


@router.get("/{run_id}")
async def get_run(request: Request, run_id: str):
    record = request.app.state.registry.get(run_id)
    if record is None:
        raise HTTPException(404, "unknown run")
    snapshot = await request.app.state.graph.aget_state(_config_for(run_id))
    values = dict(snapshot.values) if snapshot and snapshot.values else {}
    values.pop("transcript_full", None)
    return {
        **record,
        "awaiting_approval": bool(snapshot and snapshot.next and HITL_NODE in snapshot.next),
        "state": values,
    }


@router.post("/{run_id}/approve")
async def approve_run(request: Request, run_id: str, body: ApproveRequest):
    record = request.app.state.registry.get(run_id)
    if record is None:
        raise HTTPException(404, "unknown run")
    graph = request.app.state.graph
    snapshot = await graph.aget_state(_config_for(run_id))
    if not (snapshot.next and HITL_NODE in snapshot.next):
        raise HTTPException(409, "run is not awaiting approval")
    if not body.tasks:
        raise HTTPException(422, "approve with at least one task, or delete the run")
    await graph.aupdate_state(
        _config_for(run_id),
        {"tasks": [t.model_dump() for t in body.tasks], "status": "running"},
    )
    await request.app.state.registry.set_status(run_id, "running")
    _start_background(request, run_id, None)  # resume from the checkpoint
    return {"run_id": run_id, "status": "running"}
