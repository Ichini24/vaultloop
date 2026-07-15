"""Onboarding an existing project: repo map -> plan -> wikilinked codebase-map
notes under Agent Records/Codebase Map/, indexed, and refreshed in place."""

import json

import pytest

from app.obsidian.frontmatter import parse_frontmatter
from app.obsidian.vault import Vault
from app.onboarding import OnboardingService
from app.settings import AppConfig

CONFIG = {
    "models": {"local_gemma": {"provider": "ollama", "model": "gemma2"}},
    "routing": {s: "local_gemma" for s in (
        "task_generation", "task_planning", "code_generation",
        "test_fixing", "knowledge_sync", "chat", "project_onboarding",
    )},
    "pipeline": {"max_onboarding_notes": 5},
    "projects": [{
        "id": "alpha", "name": "Project Alpha", "vault_subdir": "Alpha",
        "code_path": "/projects/alpha", "test_command": "pytest",
    }],
}

PLAN = [
    {"title": "HTTP API", "focus": "FastAPI routes.", "symbols": ["src/api.py", "src/api.py:router"]},
    {"title": "Auth", "focus": "Login/session handling.", "symbols": ["src/auth.py:BaseAuth"]},
]


class FakeRouter:
    def __init__(self):
        self.calls = []  # (stage, system, prompt)

    async def complete(self, stage, *, system, prompt, max_tokens=8192):
        self.calls.append((stage, system, prompt))
        assert stage == "project_onboarding"
        if "Plan the codebase-map notes" in prompt:
            return json.dumps(PLAN)
        if "top-level overview" in prompt:
            return "Links: [[HTTP API]] and [[Auth]]."
        return f"Body mentioning [[Project Alpha Overview]] for prompt of {len(prompt)} chars."


class FakeCodeEngine:
    def __init__(self):
        self.indexed = 0
        self.focused = []

    async def index_project(self, root, languages):
        self.indexed += 1
        return {"symbols": 7}

    async def repo_map(self, root, languages):
        return "src/api.py\n  router\nsrc/auth.py\n  class BaseAuth"

    async def focus(self, root, languages, symbols):
        self.focused.append(symbols)
        return f"### code for {symbols}"


class FakeIndexer:
    def __init__(self):
        self.projects = []

    async def index_project(self, project):
        self.projects.append(project.id)
        return {"files": 3, "chunks": 9}


@pytest.fixture()
def service(tmp_path):
    config = AppConfig.model_validate(CONFIG)
    router = FakeRouter()
    engine = FakeCodeEngine()
    indexer = FakeIndexer()
    svc = OnboardingService(config, router, engine, Vault(tmp_path), indexer)
    return svc, config.projects[0], router, engine, indexer, tmp_path


@pytest.mark.asyncio
async def test_onboard_writes_wikilinked_codebase_map(service):
    svc, project, router, engine, indexer, tmp_path = service
    out = await svc.onboard(project)

    map_dir = tmp_path / "Alpha" / "Agent Records" / "Codebase Map"
    files = {p.name for p in map_dir.glob("*.md")}
    # filenames match titles so Obsidian [[wikilinks]] resolve
    assert files == {"HTTP API.md", "Auth.md", "Project Alpha Overview.md"}
    assert out["notes"] == ["HTTP API", "Auth", "Project Alpha Overview"]

    meta, body = parse_frontmatter((map_dir / "HTTP API.md").read_text())
    assert meta["type"] == "codebase_note"
    assert meta["project_id"] == "alpha"
    assert meta["related_modules"] == ["src/api.py", "src/api.py:router"]
    assert "[[Project Alpha Overview]]" in body

    _, overview = parse_frontmatter((map_dir / "Project Alpha Overview.md").read_text())
    assert "[[HTTP API]]" in overview and "[[Auth]]" in overview

    # code index built, focused context fetched per area, vault indexed once
    assert engine.indexed == 1
    assert engine.focused == [PLAN[0]["symbols"], PLAN[1]["symbols"]]
    assert indexer.projects == ["alpha"]
    # 1 plan + 2 area notes + 1 overview LLM calls, all on the onboarding stage
    assert len(router.calls) == 4


@pytest.mark.asyncio
async def test_onboard_is_idempotent_on_filenames(service):
    svc, project, *_rest, tmp_path = service
    await svc.onboard(project)
    await svc.onboard(project)
    map_dir = tmp_path / "Alpha" / "Agent Records" / "Codebase Map"
    assert len(list(map_dir.glob("*.md"))) == 3, "re-running must refresh, not duplicate"


@pytest.mark.asyncio
async def test_onboard_rejects_empty_repo_map(service):
    svc, project, _router, engine, *_ = service

    async def empty_map(root, languages):
        return "   "

    engine.repo_map = empty_map
    with pytest.raises(ValueError, match="repo map"):
        await svc.onboard(project)
