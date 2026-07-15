from pathlib import Path

import pytest

from app.settings import load_config

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "config.yaml"


def test_repo_config_is_valid():
    config = load_config(CONFIG_PATH)
    assert config.model_for_stage("code_generation").provider in {"ollama", "anthropic", "gemini"}
    assert config.projects, "example project should be present"


def test_unknown_stage_and_project_raise():
    config = load_config(CONFIG_PATH)
    with pytest.raises(KeyError):
        config.model_for_stage("nonexistent_stage")
    with pytest.raises(KeyError):
        config.project("nope")


def test_routing_must_reference_known_models(tmp_path):
    bad = tmp_path / "config.yaml"
    bad.write_text(
        """
models:
  local_gemma: {provider: ollama, model: gemma2}
routing:
  task_generation: claude
  task_planning: local_gemma
  code_generation: local_gemma
  test_fixing: local_gemma
  knowledge_sync: local_gemma
  chat: local_gemma
projects: []
""",
        encoding="utf-8",
    )
    with pytest.raises(KeyError):
        load_config(bad)
