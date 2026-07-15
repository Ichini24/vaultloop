"""Concrete LLM providers: Ollama (local Gemma), Anthropic (Claude), Gemini."""

from __future__ import annotations

import os

import httpx

LLM_TIMEOUT_S = 600.0


class OllamaProvider:
    def __init__(self, base_url: str, model: str):
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._client = httpx.AsyncClient(timeout=LLM_TIMEOUT_S)

    async def complete(self, *, system: str, prompt: str, max_tokens: int = 8192) -> str:
        resp = await self._client.post(
            f"{self._base_url}/api/chat",
            json={
                "model": self._model,
                "stream": False,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "options": {"num_predict": max_tokens, "num_ctx": 8192},
            },
        )
        resp.raise_for_status()
        return resp.json()["message"]["content"]


class AnthropicProvider:
    def __init__(self, model: str):
        import anthropic

        self._client = anthropic.AsyncAnthropic()  # reads ANTHROPIC_API_KEY
        self._model = model

    async def complete(self, *, system: str, prompt: str, max_tokens: int = 16000) -> str:
        # Stream + get_final_message avoids HTTP timeouts on long code generations.
        async with self._client.messages.stream(
            model=self._model,
            max_tokens=max_tokens,
            system=system,
            thinking={"type": "adaptive"},
            messages=[{"role": "user", "content": prompt}],
        ) as stream:
            message = await stream.get_final_message()
        return "".join(block.text for block in message.content if block.type == "text")


class GeminiProvider:
    def __init__(self, model: str):
        from google import genai

        self._client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        self._model = model

    async def complete(self, *, system: str, prompt: str, max_tokens: int = 16000) -> str:
        resp = await self._client.aio.models.generate_content(
            model=self._model,
            contents=prompt,
            config={
                "system_instruction": system,
                "max_output_tokens": max_tokens,
            },
        )
        return resp.text or ""
