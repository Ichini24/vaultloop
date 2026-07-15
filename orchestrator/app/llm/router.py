"""Stage-based model routing: config.yaml decides which provider runs a stage."""

from __future__ import annotations

import logging

from app.llm.base import LLMProvider
from app.settings import AppConfig, Env

log = logging.getLogger(__name__)


class ModelRouter:
    """Resolves a pipeline stage (e.g. 'code_generation') to a provider instance.

    Providers are constructed lazily and cached per model alias, so an API key
    is only required for providers that the routing table actually uses.
    """

    def __init__(self, config: AppConfig, env: Env):
        self._config = config
        self._env = env
        self._providers: dict[str, LLMProvider] = {}

    def provider_for_stage(self, stage: str) -> LLMProvider:
        alias = self._config.alias_for_stage(stage)
        if alias not in self._providers:
            self._providers[alias] = self._build(alias)
        return self._providers[alias]

    def _build(self, alias: str) -> LLMProvider:
        model_cfg = self._config.models[alias]
        # Imported here so pure config/tests never pull in SDKs.
        from app.llm import providers

        if model_cfg.provider == "ollama":
            return providers.OllamaProvider(self._env.ollama_url, model_cfg.model)
        if model_cfg.provider == "anthropic":
            return providers.AnthropicProvider(model_cfg.model)
        if model_cfg.provider == "gemini":
            return providers.GeminiProvider(model_cfg.model)
        raise ValueError(f"unknown provider {model_cfg.provider!r}")

    async def complete(self, stage: str, *, system: str, prompt: str, max_tokens: int = 8192) -> str:
        provider = self.provider_for_stage(stage)
        alias = self._config.alias_for_stage(stage)
        log.info("stage=%s -> model=%s prompt_chars=%d", stage, alias, len(prompt))
        return await provider.complete(system=system, prompt=prompt, max_tokens=max_tokens)
