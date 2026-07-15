"""Provider interface + JSON extraction helpers shared by all LLM stages."""

from __future__ import annotations

import json
import re
from typing import Any, Protocol


class LLMProvider(Protocol):
    async def complete(self, *, system: str, prompt: str, max_tokens: int = 8192) -> str:
        """Single-turn completion: system prompt + user prompt -> text."""
        ...


class LLMOutputError(RuntimeError):
    """The model's output could not be parsed into the expected structure."""


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def extract_json(text: str) -> Any:
    """Pull the first JSON value out of an LLM response.

    Tolerates fenced code blocks and surrounding prose; raises LLMOutputError
    when nothing parseable is found.
    """
    candidates: list[str] = []
    for m in _FENCE_RE.finditer(text):
        candidates.append(m.group(1))
    candidates.append(text)

    for candidate in candidates:
        candidate = candidate.strip()
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
        # fall back to the first {...} or [...] span with balanced brackets,
        # starting with whichever opener appears earliest in the text
        openers = sorted(
            (pair for pair in (("[", "]"), ("{", "}")) if candidate.find(pair[0]) != -1),
            key=lambda pair: candidate.find(pair[0]),
        )
        for opener, closer in openers:
            start = candidate.find(opener)
            depth = 0
            in_string = False
            escaped = False
            for i in range(start, len(candidate)):
                ch = candidate[i]
                if in_string:
                    if escaped:
                        escaped = False
                    elif ch == "\\":
                        escaped = True
                    elif ch == '"':
                        in_string = False
                    continue
                if ch == '"':
                    in_string = True
                elif ch == opener:
                    depth += 1
                elif ch == closer:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(candidate[start : i + 1])
                        except json.JSONDecodeError:
                            break
    raise LLMOutputError(f"could not extract JSON from model output: {text[:400]!r}")


def extract_json_list(text: str) -> list:
    value = extract_json(text)
    if isinstance(value, dict):
        # models sometimes wrap the list: {"tasks": [...]}
        for v in value.values():
            if isinstance(v, list):
                return v
        raise LLMOutputError(f"expected a JSON list, got object keys {list(value)}")
    if not isinstance(value, list):
        raise LLMOutputError(f"expected a JSON list, got {type(value).__name__}")
    return value
