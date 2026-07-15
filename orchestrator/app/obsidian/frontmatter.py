"""YAML frontmatter parsing/serialization for Obsidian markdown notes."""

from __future__ import annotations

import yaml

_DELIM = "---"


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Split a markdown document into (frontmatter dict, body).

    Returns ({}, text) when the document has no frontmatter block.
    """
    if not text.startswith(_DELIM):
        return {}, text
    lines = text.splitlines(keepends=True)
    # find the closing delimiter after the opening one
    end_idx = None
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == _DELIM:
            end_idx = i
            break
    if end_idx is None:
        return {}, text
    raw = "".join(lines[1:end_idx])
    body = "".join(lines[end_idx + 1 :])
    try:
        meta = yaml.safe_load(raw)
    except yaml.YAMLError:
        return {}, text
    if not isinstance(meta, dict):
        meta = {}
    return meta, body


def render_frontmatter(meta: dict, body: str) -> str:
    dumped = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True).rstrip("\n")
    return f"{_DELIM}\n{dumped}\n{_DELIM}\n\n{body.lstrip()}"
