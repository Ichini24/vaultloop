"""Module-focus algorithm: given symbol/file names picked by the planner,
assemble the exact context a worker LLM needs:

  1. the requested symbol bodies (exact AST spans, not sliced text);
  2. a dependency fetch — base classes / implemented interfaces;
  3. usage sites — lines elsewhere in the project that reference the symbol.
"""

from __future__ import annotations

from pathlib import Path

from engine.parsing import Symbol, iter_source_files, language_for_file

MAX_SYMBOL_LINES = 400
MAX_USAGES_PER_SYMBOL = 8
USAGE_CONTEXT_LINES = 2


def _read_span(root: Path, symbol: Symbol) -> str:
    try:
        lines = (root / symbol.path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    span = lines[symbol.start_line - 1 : symbol.end_line]
    if len(span) > MAX_SYMBOL_LINES:
        span = span[:MAX_SYMBOL_LINES] + ["    # ... truncated ..."]
    return "\n".join(span)


def _find_symbols(symbols: list[Symbol], name: str) -> list[Symbol]:
    name = name.strip()
    if not name:
        return []
    # exact symbol name match
    hits = [s for s in symbols if s.name == name]
    if hits:
        return hits
    # "path:Symbol" tags from Obsidian related_modules
    if ":" in name:
        path_part, _, sym_part = name.rpartition(":")
        hits = [s for s in symbols if s.name == sym_part.strip("() ") and s.path.endswith(path_part)]
        if hits:
            return hits
    # a file path: return its top-level symbols
    if "/" in name or name.endswith(tuple(".py .js .ts .go .rs .java".split())):
        return [s for s in symbols if s.path.endswith(name) and not s.parent]
    # trailing () e.g. "login()"
    stripped = name.strip("() ")
    return [s for s in symbols if s.name == stripped]


def _find_usages(root: Path, languages: list[str], name: str, own_path: str) -> list[str]:
    usages: list[str] = []
    for path in iter_source_files(root, languages):
        rel = str(path.relative_to(root))
        if rel == own_path:
            continue
        if language_for_file(path, languages) is None:
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines):
            if name in line:
                start = max(0, i - USAGE_CONTEXT_LINES)
                end = min(len(lines), i + USAGE_CONTEXT_LINES + 1)
                snippet = "\n".join(lines[start:end])
                usages.append(f"# {rel}:{i + 1}\n{snippet}")
                if len(usages) >= MAX_USAGES_PER_SYMBOL:
                    return usages
    return usages


def build_focus_context(
    root: Path, languages: list[str], symbols_index: list[Symbol], requested: list[str]
) -> str:
    sections: list[str] = []
    resolved: list[Symbol] = []
    seen: set[tuple[str, str, int]] = set()

    def add(symbol: Symbol) -> None:
        key = (symbol.path, symbol.name, symbol.start_line)
        if key not in seen:
            seen.add(key)
            resolved.append(symbol)

    for name in requested:
        for s in _find_symbols(symbols_index, name)[:3]:
            add(s)

    # dependency fetch: base classes / interfaces of resolved symbols
    for s in list(resolved):
        for base in s.bases:
            for dep in _find_symbols(symbols_index, base.split(".")[-1])[:1]:
                add(dep)

    for s in resolved:
        header = f"### {s.path} :: {s.kind} {s.name}"
        if s.bases:
            header += f" (bases: {', '.join(s.bases)})"
        body = _read_span(root, s)
        sections.append(f"{header}\n```\n{body}\n```")

        usages = _find_usages(root, languages, s.name, s.path)
        if usages:
            joined = "\n\n".join(usages)
            sections.append(f"### usages of {s.name}\n```\n{joined}\n```")

    if not sections:
        return ""
    return "\n\n".join(sections)
