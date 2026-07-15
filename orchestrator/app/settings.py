"""Configuration loading: config.yaml (models, routing, projects) + env vars."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, field_validator


class ModelConfig(BaseModel):
    provider: str  # ollama | anthropic | gemini
    model: str

    @field_validator("provider")
    @classmethod
    def _known_provider(cls, v: str) -> str:
        if v not in {"ollama", "anthropic", "gemini"}:
            raise ValueError(f"unknown provider {v!r}")
        return v


class EmbeddingConfig(BaseModel):
    provider: str = "ollama"
    model: str = "nomic-embed-text"


class PipelineConfig(BaseModel):
    max_test_retries: int = 3
    top_k_notes: int = 5
    max_code_symbols: int = 8
    max_onboarding_notes: int = 12


class ProjectConfig(BaseModel):
    id: str
    name: str
    description: str = ""
    vault_subdir: str
    code_path: str
    languages: list[str] = Field(default_factory=lambda: ["python"])
    test_command: str = "pytest -x -q"


# Stages the LangGraph routes through an LLM. Keep in sync with graph/nodes.py.
STAGES = (
    "task_generation",
    "task_planning",
    "code_generation",
    "test_fixing",
    "knowledge_sync",
    "chat",
    "project_onboarding",
)


class AppConfig(BaseModel):
    models: dict[str, ModelConfig]
    routing: dict[str, str]
    embedding: EmbeddingConfig = EmbeddingConfig()
    pipeline: PipelineConfig = PipelineConfig()
    projects: list[ProjectConfig] = Field(default_factory=list)

    def model_for_stage(self, stage: str) -> ModelConfig:
        alias = self.routing.get(stage)
        if alias is None:
            raise KeyError(f"no routing entry for stage {stage!r}")
        if alias not in self.models:
            raise KeyError(f"routing for {stage!r} points at unknown model alias {alias!r}")
        return self.models[alias]

    def alias_for_stage(self, stage: str) -> str:
        return self.routing[stage]

    def project(self, project_id: str) -> ProjectConfig:
        for p in self.projects:
            if p.id == project_id:
                return p
        raise KeyError(f"unknown project {project_id!r}")

    def validate_routing(self) -> None:
        for stage in STAGES:
            self.model_for_stage(stage)


def load_config(path: str | Path | None = None) -> AppConfig:
    path = Path(path or os.getenv("CONFIG_PATH", "/config/config.yaml"))
    with open(path, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    config = AppConfig.model_validate(raw)
    config.validate_routing()
    return config


class Env(BaseModel):
    """Service endpoints and filesystem roots, from environment variables."""

    vault_root: Path = Path(os.getenv("VAULT_ROOT", "/vault"))
    projects_root: Path = Path(os.getenv("PROJECTS_ROOT", "/projects"))
    data_dir: Path = Path(os.getenv("DATA_DIR", "/data"))
    ollama_url: str = os.getenv("OLLAMA_URL", "http://ollama:11434")
    chroma_host: str = os.getenv("CHROMA_HOST", "chromadb")
    chroma_port: int = int(os.getenv("CHROMA_PORT", "8000"))
    code_engine_url: str = os.getenv("CODE_ENGINE_URL", "http://code-engine:8000")
    whisper_url: str = os.getenv("WHISPER_URL", "http://audio-processor:8000")
    watch_vault: bool = os.getenv("WATCH_VAULT", "1") == "1"


@lru_cache(maxsize=1)
def get_env() -> Env:
    return Env()
