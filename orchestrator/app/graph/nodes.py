"""LangGraph node implementations for the task-optimizer pipeline."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from app.clients.code_engine import CodeEngineClient
from app.clients.whisper import WhisperClient
from app.graph import prompts
from app.graph.state import RunState, current_micro_task
from app.llm.base import LLMOutputError, extract_json, extract_json_list
from app.llm.router import ModelRouter
from app.obsidian.vault import Vault
from app.rag.embeddings import OllamaEmbedder
from app.rag.indexer import VaultIndexer
from app.rag.store import VectorStore
from app.settings import AppConfig, ProjectConfig

log = logging.getLogger(__name__)

MAX_REPO_MAP_CHARS = 24000
MAX_NOTES_CHARS = 12000
MAX_CODE_CONTEXT_CHARS = 40000


class WorkflowNodes:
    """All pipeline nodes, sharing the service dependencies."""

    def __init__(
        self,
        *,
        config: AppConfig,
        router: ModelRouter,
        store: VectorStore,
        embedder: OllamaEmbedder,
        code_engine: CodeEngineClient,
        whisper: WhisperClient,
        vault: Vault,
        indexer: VaultIndexer,
    ):
        self.config = config
        self.router = router
        self.store = store
        self.embedder = embedder
        self.code_engine = code_engine
        self.whisper = whisper
        self.vault = vault
        self.indexer = indexer

    def _project(self, state: RunState) -> ProjectConfig:
        return self.config.project(state["project_id"])

    # ------------------------------------------------------------------ #
    # Phase 1: ingestion & planning
    # ------------------------------------------------------------------ #

    async def ingest(self, state: RunState) -> dict:
        """Audio -> transcript via Whisper; transcripts and direct user
        prompts pass through untouched."""
        if state.get("transcript") or state.get("user_prompt"):
            return {"status": "running"}
        audio_path = state.get("audio_path")
        if not audio_path:
            raise ValueError("run needs a transcript, a user prompt, or an audio file")
        data = Path(audio_path).read_bytes()
        transcript = await self.whisper.transcribe(Path(audio_path).name, data)
        log.info("transcribed %s -> %d chars", audio_path, len(transcript))
        return {"transcript": transcript, "status": "running"}

    async def generate_tasks(self, state: RunState) -> dict:
        project = self._project(state)
        if state.get("user_prompt"):
            # direct brief / project kick-off: form tasks from the prompt itself
            system = prompts.TASK_FROM_PROMPT_SYSTEM
            user = prompts.TASK_FROM_PROMPT_USER.format(
                project_name=project.name,
                project_description=project.description,
                brief=state["user_prompt"][:60000],
            )
        else:
            system = prompts.TASK_GENERATION_SYSTEM
            user = prompts.TASK_GENERATION_USER.format(
                project_name=project.name,
                project_description=project.description,
                transcript=state["transcript"][:60000],
            )
        raw = await self.router.complete("task_generation", system=system, prompt=user)
        tasks = [
            {"title": str(t.get("title", "")).strip(), "description": str(t.get("description", "")).strip()}
            for t in extract_json_list(raw)
            if isinstance(t, dict) and t.get("title")
        ]
        if not tasks:
            raise LLMOutputError("task generation produced no tasks")
        return {"tasks": tasks, "status": "awaiting_approval"}

    async def human_approval(self, state: RunState) -> dict:
        """No-op node: the graph interrupts *before* it; the API layer edits
        state['tasks'] and resumes. Reaching this node means approval given."""
        return {"status": "running"}

    async def plan_tasks(self, state: RunState) -> dict:
        project = self._project(state)
        repo_map = await self._get_repo_map(project)
        raw = await self.router.complete(
            "task_planning",
            system=prompts.TASK_PLANNING_SYSTEM,
            prompt=prompts.TASK_PLANNING_USER.format(
                project_name=project.name,
                project_description=project.description,
                repo_map=repo_map[:MAX_REPO_MAP_CHARS],
                tasks_json=json.dumps(state["tasks"], indent=2),
            ),
        )
        micro_tasks = []
        for t in extract_json_list(raw):
            if isinstance(t, dict) and t.get("title"):
                micro_tasks.append(
                    {
                        "title": str(t["title"]).strip(),
                        "description": str(t.get("description", "")).strip(),
                        "parent_task": str(t.get("parent_task", "")).strip(),
                    }
                )
        if not micro_tasks:
            raise LLMOutputError("task planning produced no micro-tasks")
        return {
            "micro_tasks": micro_tasks,
            "current_index": 0,
            "completed": [],
            "test_attempts": 0,
            "status": "running",
        }

    # ------------------------------------------------------------------ #
    # Phase 2: contextualization
    # ------------------------------------------------------------------ #

    async def retrieve_context(self, state: RunState) -> dict:
        project = self._project(state)
        task = current_micro_task(state)
        task_text = f"{task['title']}\n{task['description']}"

        # 1) hybrid search over the Obsidian vault, hard-filtered by project
        embedding = await self.embedder.embed_one(task_text)
        retrieved = await self.store.query(
            project.id, embedding, top_k=self.config.pipeline.top_k_notes
        )
        notes_context = "\n\n---\n\n".join(r.text for r in retrieved)[:MAX_NOTES_CHARS]

        # 2) related_modules from retrieved implementation records
        related: list[str] = []
        for r in retrieved:
            for mod in (r.metadata.get("related_modules") or "").split(","):
                mod = mod.strip()
                if mod and mod not in related:
                    related.append(mod)

        # 3) macro-context (repo map) -> symbol selection -> dependency fetch
        code_context = ""
        repo_map = await self._get_repo_map(project)
        if repo_map.strip():
            symbols = await self._select_symbols(project, task_text, repo_map, related)
            if symbols:
                try:
                    code_context = await self.code_engine.focus(
                        project.code_path, project.languages, symbols
                    )
                except Exception:
                    log.exception("code-engine focus failed; continuing with repo map only")
            code_context = (code_context or repo_map)[:MAX_CODE_CONTEXT_CHARS]

        return {
            "notes_context": notes_context or "(no relevant notes found)",
            "code_context": code_context or "(empty repository)",
            "test_attempts": 0,
            "tests_passed": False,
            "test_output": "",
            "generated_files": [],
            "change_summary": "",
        }

    async def _select_symbols(
        self, project: ProjectConfig, task_text: str, repo_map: str, related: list[str]
    ) -> list[str]:
        max_symbols = self.config.pipeline.max_code_symbols
        try:
            raw = await self.router.complete(
                "task_planning",
                system=prompts.SYMBOL_SELECTION_SYSTEM.format(max_symbols=max_symbols),
                prompt=prompts.SYMBOL_SELECTION_USER.format(
                    task=task_text,
                    repo_map=repo_map[:MAX_REPO_MAP_CHARS],
                    related_modules=json.dumps(related) if related else "(none)",
                ),
            )
            symbols = [str(s) for s in extract_json_list(raw) if isinstance(s, str)]
        except LLMOutputError:
            symbols = []
        # related_modules tags look like "src/auth.py:BaseAuth" -> keep symbol part too
        for mod in related:
            symbols.append(mod.split(":")[-1])
        seen: set[str] = set()
        unique = [s for s in symbols if s and not (s in seen or seen.add(s))]
        return unique[:max_symbols]

    async def _get_repo_map(self, project: ProjectConfig) -> str:
        try:
            return await self.code_engine.repo_map(project.code_path, project.languages)
        except Exception:
            log.exception("repo-map fetch failed for %s", project.id)
            return ""

    # ------------------------------------------------------------------ #
    # Phase 3: execution & testing loop
    # ------------------------------------------------------------------ #

    async def execute(self, state: RunState) -> dict:
        project = self._project(state)
        task = current_micro_task(state)
        task_text = f"{task['title']}\n{task['description']}"
        retrying = bool(state.get("test_output")) and state.get("test_attempts", 0) > 0

        if retrying:
            stage = "test_fixing"
            user_prompt = prompts.TEST_FIXING_USER.format(
                project_name=project.name,
                task=task_text,
                test_output=state["test_output"][-8000:],
                files_json=json.dumps(state.get("generated_files", []), indent=2)[:40000],
                code_context=state.get("code_context", ""),
            )
        else:
            stage = "code_generation"
            user_prompt = prompts.CODE_GENERATION_USER.format(
                project_name=project.name,
                task=task_text,
                notes_context=state.get("notes_context", ""),
                code_context=state.get("code_context", ""),
            )

        raw = await self.router.complete(
            stage, system=prompts.CODE_GENERATION_SYSTEM, prompt=user_prompt, max_tokens=16000
        )
        result = extract_json(raw)
        if not isinstance(result, dict) or not isinstance(result.get("files"), list):
            raise LLMOutputError("code generation did not return {'files': [...]}")
        files = [
            {"path": str(f["path"]), "content": str(f["content"])}
            for f in result["files"]
            if isinstance(f, dict) and f.get("path") and "content" in f
        ]
        if files:
            await self.code_engine.apply_files(project.code_path, files)
        return {
            "generated_files": files,
            "change_summary": str(result.get("summary", "")),
        }

    async def run_tests(self, state: RunState) -> dict:
        project = self._project(state)
        result = await self.code_engine.run_tests(project.code_path, project.test_command)
        return {
            "tests_passed": bool(result.get("passed")),
            "test_output": str(result.get("output", "")),
            "test_attempts": state.get("test_attempts", 0) + 1,
        }

    def route_after_tests(self, state: RunState) -> str:
        if state.get("tests_passed"):
            return "finalize_task"
        if state.get("test_attempts", 0) < self.config.pipeline.max_test_retries:
            return "execute"
        log.warning("micro-task exhausted retries; recording failure and moving on")
        return "finalize_task"

    async def finalize_task(self, state: RunState) -> dict:
        task = current_micro_task(state)
        completed = list(state.get("completed", []))
        completed.append(
            {
                **task,
                "tests_passed": bool(state.get("tests_passed")),
                "files": [f["path"] for f in state.get("generated_files", [])],
                "summary": state.get("change_summary", ""),
                "test_output_tail": (state.get("test_output") or "")[-2000:],
            }
        )
        return {"completed": completed, "current_index": state.get("current_index", 0) + 1}

    def route_after_finalize(self, state: RunState) -> str:
        if state.get("current_index", 0) < len(state.get("micro_tasks", [])):
            return "retrieve_context"
        return "knowledge_sync"

    # ------------------------------------------------------------------ #
    # Phase 4: knowledge synchronization
    # ------------------------------------------------------------------ #

    async def knowledge_sync(self, state: RunState) -> dict:
        project = self._project(state)

        # refresh the AST index / repo map after the code changed
        try:
            await self.code_engine.index_project(project.code_path, project.languages)
        except Exception:
            log.exception("repo-map refresh failed for %s", project.id)

        completed = state.get("completed", [])
        record_paths: list[str] = []
        by_parent: dict[str, list[dict]] = {}
        for item in completed:
            by_parent.setdefault(item.get("parent_task") or "General work", []).append(item)

        for parent_task, items in by_parent.items():
            body = await self.router.complete(
                "knowledge_sync",
                system=prompts.KNOWLEDGE_SYNC_SYSTEM,
                prompt=prompts.KNOWLEDGE_SYNC_USER.format(
                    project_name=project.name,
                    parent_task=parent_task,
                    completed_json=json.dumps(items, indent=2)[:30000],
                ),
            )
            related_modules = sorted({path for item in items for path in item.get("files", [])})
            all_passed = all(item.get("tests_passed") for item in items)
            path = self.vault.write_implementation_record(
                project,
                parent_task=parent_task,
                related_modules=related_modules,
                status="tested_and_verified" if all_passed else "tests_failing",
                body=body,
            )
            record_paths.append(str(path))
            # make the new note retrievable immediately
            try:
                await self.indexer.index_file(project, path)
            except Exception:
                log.exception("failed to index new record %s", path)

        any_failed = any(not item.get("tests_passed") for item in completed)
        return {
            "record_paths": record_paths,
            "status": "completed_with_failures" if any_failed else "completed",
        }
