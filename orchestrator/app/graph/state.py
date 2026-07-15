"""The LangGraph state dictionary shared by all workflow nodes."""

from __future__ import annotations

from typing import Any, TypedDict


class RunState(TypedDict, total=False):
    # identity / input
    run_id: str
    project_id: str
    audio_path: str          # set when the input was an audio file
    transcript: str          # set directly, or filled by the ingest node
    user_prompt: str         # set when the user typed the task brief directly

    # planning
    tasks: list[dict]        # high-level tasks awaiting / after human approval
    micro_tasks: list[dict]  # decomposed actionable sub-tasks
    current_index: int       # index into micro_tasks currently being executed

    # per-micro-task working context
    notes_context: str       # retrieved Obsidian chunks
    code_context: str        # focused repo-map / AST context
    generated_files: list[dict]  # [{"path": ..., "content": ...}]
    change_summary: str
    test_attempts: int
    tests_passed: bool
    test_output: str

    # results
    completed: list[dict]    # per-micro-task outcome records
    record_paths: list[str]  # Obsidian notes written during knowledge sync
    status: str              # running | awaiting_approval | completed | failed
    error: str


def current_micro_task(state: RunState) -> dict[str, Any]:
    return state["micro_tasks"][state.get("current_index", 0)]
