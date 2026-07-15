"""End-to-end graph test with fake LLM/service dependencies: verifies the HITL
interrupt, the execute->test retry loop, task advancement, and knowledge sync."""

import json

import pytest

pytest.importorskip("langgraph", reason="langgraph not installed")

from langgraph.checkpoint.memory import MemorySaver

from app.graph.nodes import WorkflowNodes
from app.graph.workflow import HITL_NODE, build_graph
from app.obsidian.vault import Vault
from app.settings import AppConfig


class FakeRouter:
    def __init__(self):
        self.calls = []
        self.prompts = []  # (stage, system, prompt) triples

    async def complete(self, stage, *, system, prompt, max_tokens=8192):
        self.calls.append(stage)
        self.prompts.append((stage, system, prompt))
        if stage == "task_generation":
            return json.dumps([{"title": "Add OAuth2", "description": "Support OAuth2 login."}])
        if stage == "task_planning":
            if "Repository map" in prompt and "Decompose" in prompt:
                return json.dumps(
                    [
                        {"title": "Create auth module", "description": "Add auth.py", "parent_task": "Add OAuth2"},
                        {"title": "Wire into main", "description": "Use auth in main", "parent_task": "Add OAuth2"},
                    ]
                )
            return json.dumps(["BaseAuth"])  # symbol selection
        if stage in ("code_generation", "test_fixing"):
            return json.dumps(
                {"files": [{"path": "src/generated.py", "content": "x = 1\n"}], "summary": f"did {stage}"}
            )
        if stage == "knowledge_sync":
            return "## What was built\n\nOAuth2 support."
        if stage == "chat":
            return "answer"
        raise AssertionError(f"unexpected stage {stage}")


class FakeCodeEngine:
    def __init__(self):
        self.applied = []
        self.test_results = []  # queue of bools
        self.reindexed = 0

    async def index_project(self, root, languages):
        self.reindexed += 1
        return {"symbols": 2}

    async def repo_map(self, root, languages):
        return "src/auth.py\n  class BaseAuth"

    async def focus(self, root, languages, symbols):
        return f"### focused context for {symbols}"

    async def apply_files(self, root, files):
        self.applied.append(files)
        return {"written": [f["path"] for f in files]}

    async def run_tests(self, root, command):
        passed = self.test_results.pop(0) if self.test_results else True
        return {"passed": passed, "exit_code": 0 if passed else 1, "output": "1 failed" if not passed else "ok"}


class FakeStore:
    async def query(self, project_id, embedding, top_k=5, doc_type=None):
        return []


class FakeEmbedder:
    async def embed_one(self, text):
        return [0.0] * 4


class FakeIndexer:
    def __init__(self):
        self.indexed = []

    async def index_file(self, project, path):
        self.indexed.append(path)
        return 1


class FakeWhisper:
    async def transcribe(self, filename, data):
        return "transcribed meeting"


CONFIG = {
    "models": {"local_gemma": {"provider": "ollama", "model": "gemma2"}},
    "routing": {s: "local_gemma" for s in (
        "task_generation", "task_planning", "code_generation",
        "test_fixing", "knowledge_sync", "chat",
    )},
    "pipeline": {"max_test_retries": 2},
    "projects": [{
        "id": "alpha", "name": "Project Alpha", "vault_subdir": "Alpha",
        "code_path": "/projects/alpha", "test_command": "pytest",
    }],
}


@pytest.fixture()
def deps(tmp_path):
    config = AppConfig.model_validate(CONFIG)
    router = FakeRouter()
    code_engine = FakeCodeEngine()
    indexer = FakeIndexer()
    nodes = WorkflowNodes(
        config=config,
        router=router,
        store=FakeStore(),
        embedder=FakeEmbedder(),
        code_engine=code_engine,
        whisper=FakeWhisper(),
        vault=Vault(tmp_path),
        indexer=indexer,
    )
    graph = build_graph(nodes, MemorySaver())
    return graph, router, code_engine, indexer


RUN_CFG = {"configurable": {"thread_id": "t1"}, "recursion_limit": 100}


@pytest.mark.asyncio
async def test_full_run_with_hitl_and_retry(deps, tmp_path):
    graph, router, code_engine, indexer = deps
    # first micro-task fails tests once then passes; second passes immediately
    code_engine.test_results = [False, True, True]

    await graph.ainvoke(
        {"run_id": "t1", "project_id": "alpha", "transcript": "we need oauth"}, RUN_CFG
    )
    snapshot = await graph.aget_state(RUN_CFG)
    assert HITL_NODE in snapshot.next, "graph must pause for human approval"
    assert snapshot.values["tasks"][0]["title"] == "Add OAuth2"

    # human edits the task list and approves
    await graph.aupdate_state(
        RUN_CFG,
        {"tasks": [{"title": "Add OAuth2 (edited)", "description": "human-approved"}]},
    )
    await graph.ainvoke(None, RUN_CFG)

    snapshot = await graph.aget_state(RUN_CFG)
    values = snapshot.values
    assert not snapshot.next, "graph should have finished"
    assert values["status"] == "completed"

    completed = values["completed"]
    assert len(completed) == 2
    assert all(item["tests_passed"] for item in completed)

    # retry loop ran: 2 micro-tasks + 1 retry = 3 code generations
    gen_calls = [c for c in router.calls if c in ("code_generation", "test_fixing")]
    assert gen_calls == ["code_generation", "test_fixing", "code_generation"]

    # knowledge sync: repo map refreshed, record written into the vault + indexed
    assert code_engine.reindexed == 1
    records = list((tmp_path / "Alpha" / "Agent Records").glob("*.md"))
    assert len(records) == 1
    assert indexer.indexed == records
    assert values["record_paths"] == [str(records[0])]


@pytest.mark.asyncio
async def test_exhausted_retries_marks_failure_but_completes(deps, tmp_path):
    graph, router, code_engine, _ = deps
    code_engine.test_results = [False] * 10  # never passes; max_test_retries=2

    await graph.ainvoke(
        {"run_id": "t1", "project_id": "alpha", "transcript": "we need oauth"}, RUN_CFG
    )
    await graph.aupdate_state(RUN_CFG, {"tasks": [{"title": "T", "description": "d"}]})
    await graph.ainvoke(None, RUN_CFG)

    values = (await graph.aget_state(RUN_CFG)).values
    assert values["status"] == "completed_with_failures"
    assert all(not item["tests_passed"] for item in values["completed"])
    # each micro-task got exactly max_test_retries (2) attempts
    gen_calls = [c for c in router.calls if c in ("code_generation", "test_fixing")]
    assert len(gen_calls) == 4


@pytest.mark.asyncio
async def test_prompt_input_skips_ingestion_and_uses_brief_prompt(deps, tmp_path):
    """Feature: form tasks from a direct user prompt (no transcript/audio)."""
    graph, router, code_engine, _ = deps
    brief = "Kick off the project: build a CLI that syncs bookmarks to markdown."

    await graph.ainvoke(
        {"run_id": "t1", "project_id": "alpha", "user_prompt": brief}, RUN_CFG
    )
    snapshot = await graph.aget_state(RUN_CFG)
    assert HITL_NODE in snapshot.next, "prompt runs must hit the same approval gate"
    assert snapshot.values["tasks"], "tasks were generated from the prompt"

    # task generation used the brief-style prompt, with the brief embedded
    stage, system, prompt = next(p for p in router.prompts if p[0] == "task_generation")
    assert "User brief" in prompt and brief in prompt
    assert "free-form" in system  # TASK_FROM_PROMPT_SYSTEM, not the transcript one

    # and the rest of the pipeline runs identically
    await graph.aupdate_state(RUN_CFG, {"tasks": [{"title": "T", "description": "d"}]})
    await graph.ainvoke(None, RUN_CFG)
    values = (await graph.aget_state(RUN_CFG)).values
    assert values["status"] == "completed"


@pytest.mark.asyncio
async def test_audio_input_goes_through_whisper(deps, tmp_path):
    graph, _, _, _ = deps
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    await graph.ainvoke(
        {"run_id": "t1", "project_id": "alpha", "audio_path": str(audio)}, RUN_CFG
    )
    snapshot = await graph.aget_state(RUN_CFG)
    assert snapshot.values["transcript"] == "transcribed meeting"
    assert HITL_NODE in snapshot.next
