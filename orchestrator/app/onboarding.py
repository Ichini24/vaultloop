"""Project onboarding: turn an existing codebase into an Obsidian codebase map.

Given a registered project that already has code, this service builds the AST
index + repo map, asks the `project_onboarding` stage to split the codebase
into functional areas, writes one wikilinked note per area (plus an overview
note that links them all) into `<vault_subdir>/Agent Records/Codebase Map/`,
and indexes everything into the vector store. Filenames are derived from note
titles, so re-running onboarding refreshes the map in place.
"""

from __future__ import annotations

import json
import logging

from app.clients.code_engine import CodeEngineClient
from app.graph import prompts
from app.llm.base import extract_json_list
from app.llm.router import ModelRouter
from app.obsidian.vault import Vault
from app.rag.indexer import VaultIndexer
from app.settings import AppConfig, ProjectConfig

log = logging.getLogger(__name__)

MAX_REPO_MAP_CHARS = 24000
MAX_CODE_CONTEXT_CHARS = 20000

STAGE = "project_onboarding"


class OnboardingService:
    def __init__(
        self,
        config: AppConfig,
        router: ModelRouter,
        code_engine: CodeEngineClient,
        vault: Vault,
        indexer: VaultIndexer,
    ):
        self._config = config
        self._router = router
        self._code_engine = code_engine
        self._vault = vault
        self._indexer = indexer

    async def onboard(self, project: ProjectConfig) -> dict:
        code_stats = await self._code_engine.index_project(project.code_path, project.languages)
        repo_map = await self._code_engine.repo_map(project.code_path, project.languages)
        if not repo_map.strip():
            raise ValueError(
                f"repo map for {project.id!r} is empty — check code_path/languages"
            )
        repo_map = repo_map[:MAX_REPO_MAP_CHARS]

        plan = await self._plan(project, repo_map)
        overview_title = f"{project.name} Overview"
        note_titles = [entry["title"] for entry in plan]

        written: list[str] = []
        for entry in plan:
            path = await self._write_area_note(project, entry, overview_title, note_titles)
            written.append(str(path))

        overview_path = await self._write_overview(project, plan, repo_map, overview_title)
        written.append(str(overview_path))

        # index the user's existing notes too — onboarding doubles as init
        vault_stats = await self._indexer.index_project(project)
        log.info("onboarded project=%s notes=%d", project.id, len(written))
        return {
            "project_id": project.id,
            "code": code_stats,
            "vault": vault_stats,
            "notes": note_titles + [overview_title],
            "paths": written,
        }

    async def _plan(self, project: ProjectConfig, repo_map: str) -> list[dict]:
        max_notes = self._config.pipeline.max_onboarding_notes
        raw = await self._router.complete(
            STAGE,
            system=prompts.ONBOARDING_PLAN_SYSTEM.format(max_notes=max_notes),
            prompt=prompts.ONBOARDING_PLAN_USER.format(
                project_name=project.name,
                project_description=project.description,
                repo_map=repo_map,
            ),
        )
        plan = []
        for entry in extract_json_list(raw):
            if not isinstance(entry, dict) or not str(entry.get("title", "")).strip():
                continue
            symbols = entry.get("symbols") or []
            plan.append(
                {
                    "title": str(entry["title"]).strip(),
                    "focus": str(entry.get("focus", "")).strip(),
                    "symbols": [str(s) for s in symbols if isinstance(s, str)],
                }
            )
        if not plan:
            raise ValueError("onboarding plan came back empty")
        return plan[:max_notes]

    async def _write_area_note(
        self,
        project: ProjectConfig,
        entry: dict,
        overview_title: str,
        note_titles: list[str],
    ):
        try:
            code_context = await self._code_engine.focus(
                project.code_path, project.languages, entry["symbols"]
            )
        except Exception:
            log.exception("focus failed for %s — falling back to symbol list", entry["title"])
            code_context = "(code context unavailable)\nSymbols: " + ", ".join(entry["symbols"])
        body = await self._router.complete(
            STAGE,
            system=prompts.ONBOARDING_NOTE_SYSTEM.format(
                overview_title=overview_title,
                note_titles=", ".join(t for t in note_titles if t != entry["title"]) or "none",
            ),
            prompt=prompts.ONBOARDING_NOTE_USER.format(
                project_name=project.name,
                title=entry["title"],
                focus=entry["focus"],
                code_context=code_context[:MAX_CODE_CONTEXT_CHARS],
            ),
        )
        return self._vault.write_codebase_note(
            project,
            title=entry["title"],
            related_modules=entry["symbols"],
            body=body,
        )

    async def _write_overview(
        self,
        project: ProjectConfig,
        plan: list[dict],
        repo_map: str,
        overview_title: str,
    ):
        plan_json = json.dumps(
            [{"title": e["title"], "focus": e["focus"]} for e in plan], indent=2
        )
        body = await self._router.complete(
            STAGE,
            system=prompts.ONBOARDING_OVERVIEW_SYSTEM,
            prompt=prompts.ONBOARDING_OVERVIEW_USER.format(
                project_name=project.name,
                project_description=project.description,
                title=overview_title,
                plan_json=plan_json,
                repo_map=repo_map,
            ),
        )
        return self._vault.write_codebase_note(
            project,
            title=overview_title,
            related_modules=[],
            body=body,
        )
