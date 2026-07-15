"""Markdown-aware chunking with context injection.

Design decisions from the architecture dialogue:
  * split on heading boundaries (##/###), never mid-thought at a token count;
  * prepend "[Project > File > H1 > H2]:" to every chunk so retrieval results
    are self-describing even when tiny;
  * carry frontmatter metadata (project_id, doc_type, related_modules,
    source_file) into the vector store for hybrid search.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")

# soft cap: a section larger than this is split on paragraph boundaries
MAX_CHUNK_CHARS = 4000
MIN_CHUNK_CHARS = 20


@dataclass
class Chunk:
    text: str
    metadata: dict = field(default_factory=dict)

    @property
    def id(self) -> str:
        key = f"{self.metadata.get('source_file', '')}:{self.text}"
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


def _context_prefix(project_name: str, title: str, headers: list[str]) -> str:
    parts = [project_name, title, *headers]
    return "[" + " > ".join(p for p in parts if p) + "]: "


def _split_large(text: str) -> list[str]:
    if len(text) <= MAX_CHUNK_CHARS:
        return [text]
    parts: list[str] = []
    current: list[str] = []
    size = 0
    for para in text.split("\n\n"):
        if size + len(para) > MAX_CHUNK_CHARS and current:
            parts.append("\n\n".join(current))
            current, size = [], 0
        current.append(para)
        size += len(para) + 2
    if current:
        parts.append("\n\n".join(current))
    return parts


def chunk_markdown(
    body: str,
    *,
    project_id: str,
    project_name: str,
    source_file: str,
    title: str,
    frontmatter: dict | None = None,
    mtime: int = 0,
) -> list[Chunk]:
    """Chunk a markdown body into header-scoped, context-injected chunks."""
    frontmatter = frontmatter or {}
    doc_type = str(frontmatter.get("type") or frontmatter.get("doc_type") or "note")
    related = frontmatter.get("related_modules") or []
    if isinstance(related, str):
        related = [related]
    related_str = ",".join(str(r) for r in related)

    sections: list[tuple[list[str], list[str]]] = []  # (header stack, lines)
    header_stack: list[tuple[int, str]] = []
    current_lines: list[str] = []

    def flush():
        nonlocal current_lines
        text = "\n".join(current_lines).strip()
        if text:
            sections.append(([h for _, h in header_stack], [text]))
        current_lines = []

    in_code_block = False
    for line in body.splitlines():
        if line.lstrip().startswith("```"):
            in_code_block = not in_code_block
            current_lines.append(line)
            continue
        m = None if in_code_block else HEADING_RE.match(line)
        if m:
            flush()
            level = len(m.group(1))
            header_stack = [(lvl, h) for lvl, h in header_stack if lvl < level]
            header_stack.append((level, m.group(2).strip()))
        else:
            current_lines.append(line)
    flush()

    chunks: list[Chunk] = []
    for headers, texts in sections:
        for text in texts:
            for piece in _split_large(text):
                piece = piece.strip()
                if len(piece) < MIN_CHUNK_CHARS:
                    continue
                prefix = _context_prefix(project_name, title, headers)
                chunks.append(
                    Chunk(
                        text=prefix + piece,
                        metadata={
                            "project_id": project_id,
                            "doc_type": doc_type,
                            "source_file": source_file,
                            "related_modules": related_str,
                            "date_modified": int(mtime),
                        },
                    )
                )
    return chunks
