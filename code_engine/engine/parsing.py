"""Tree-sitter based AST extraction: files -> symbols (classes/functions).

Runs entirely on CPU; no VRAM is consumed by code understanding.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

LANG_EXTS: dict[str, tuple[str, ...]] = {
    "python": (".py",),
    "javascript": (".js", ".jsx", ".mjs"),
    "typescript": (".ts", ".tsx"),
    "go": (".go",),
    "rust": (".rs",),
    "java": (".java",),
}

# node types that constitute a "symbol" per language
SYMBOL_NODE_TYPES: dict[str, dict[str, str]] = {
    "python": {"class_definition": "class", "function_definition": "def"},
    "javascript": {
        "class_declaration": "class",
        "function_declaration": "function",
        "method_definition": "method",
    },
    "typescript": {
        "class_declaration": "class",
        "interface_declaration": "interface",
        "function_declaration": "function",
        "method_definition": "method",
        "enum_declaration": "enum",
    },
    "go": {
        "function_declaration": "func",
        "method_declaration": "method",
        "type_declaration": "type",
    },
    "rust": {
        "struct_item": "struct",
        "enum_item": "enum",
        "trait_item": "trait",
        "impl_item": "impl",
        "function_item": "fn",
    },
    "java": {
        "class_declaration": "class",
        "interface_declaration": "interface",
        "method_declaration": "method",
        "enum_declaration": "enum",
    },
}

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
    "env", ".tox", "dist", "build", ".mypy_cache", ".pytest_cache", ".idea",
    ".vscode", "target", ".task_optimizer",
}


@dataclass
class Symbol:
    name: str
    kind: str
    path: str            # file path relative to project root
    start_line: int      # 1-based, inclusive
    end_line: int        # 1-based, inclusive
    signature: str       # first line of the definition
    parent: str = ""     # enclosing class, if any
    bases: list[str] = field(default_factory=list)  # superclasses / interfaces


def _get_parser(language: str):
    from tree_sitter_language_pack import get_parser

    return get_parser(language)


def _node_name(node) -> str:
    name_node = node.child_by_field_name("name")
    if name_node is not None:
        return name_node.text.decode("utf-8", errors="replace")
    return ""


def _python_bases(node) -> list[str]:
    bases: list[str] = []
    superclasses = node.child_by_field_name("superclasses")
    if superclasses is not None:
        for child in superclasses.named_children:
            if child.type in ("identifier", "attribute"):
                bases.append(child.text.decode("utf-8", errors="replace"))
    return bases


def _generic_bases(node) -> list[str]:
    bases: list[str] = []
    for fieldname in ("superclass", "interfaces", "heritage"):
        sub = node.child_by_field_name(fieldname)
        if sub is not None:
            for ident in _iter_identifiers(sub):
                bases.append(ident)
    # ts/js: class_heritage is an anonymous child
    for child in node.children:
        if child.type in ("class_heritage", "extends_clause", "implements_clause", "super_interfaces"):
            bases.extend(_iter_identifiers(child))
    seen: set[str] = set()
    return [b for b in bases if not (b in seen or seen.add(b))]


def _iter_identifiers(node) -> list[str]:
    found: list[str] = []
    stack = [node]
    while stack:
        n = stack.pop()
        if n.type in ("identifier", "type_identifier", "attribute", "scoped_identifier"):
            found.append(n.text.decode("utf-8", errors="replace"))
        else:
            stack.extend(n.named_children)
    return found


def parse_file(path: Path, root: Path, language: str) -> list[Symbol]:
    try:
        source = path.read_bytes()
    except OSError:
        return []
    parser = _get_parser(language)
    tree = parser.parse(source)
    lines = source.decode("utf-8", errors="replace").splitlines()
    rel = str(path.relative_to(root))
    node_types = SYMBOL_NODE_TYPES.get(language, {})
    symbols: list[Symbol] = []

    def visit(node, parent_class: str = "") -> None:
        for child in node.named_children:
            kind = node_types.get(child.type)
            if kind:
                name = _node_name(child)
                if name:
                    start = child.start_point[0]
                    signature = lines[start].strip() if start < len(lines) else name
                    if language == "python":
                        bases = _python_bases(child) if kind == "class" else []
                    else:
                        bases = _generic_bases(child) if kind in ("class", "interface") else []
                    symbols.append(
                        Symbol(
                            name=name,
                            kind=kind,
                            path=rel,
                            start_line=start + 1,
                            end_line=child.end_point[0] + 1,
                            signature=signature,
                            parent=parent_class,
                            bases=bases,
                        )
                    )
                    visit(child, parent_class=name if kind in ("class", "interface") else parent_class)
                    continue
            visit(child, parent_class)

    visit(tree.root_node)
    return symbols


def language_for_file(path: Path, languages: list[str]) -> str | None:
    for language in languages:
        if path.suffix in LANG_EXTS.get(language, ()):
            return language
    return None


def iter_source_files(root: Path, languages: list[str]):
    exts = {ext for lang in languages for ext in LANG_EXTS.get(lang, ())}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in exts:
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        yield path


def parse_project(root: Path, languages: list[str]) -> list[Symbol]:
    symbols: list[Symbol] = []
    for path in iter_source_files(root, languages):
        language = language_for_file(path, languages)
        if language:
            symbols.extend(parse_file(path, root, language))
    return symbols
