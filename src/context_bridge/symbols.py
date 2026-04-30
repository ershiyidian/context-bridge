"""Tree-sitter backed symbol and reference extraction."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .norm import NormalizedView
from .parser import get_tree_sitter_parser, language_for_path


DEFINITION_KINDS = {
    "class_definition",
    "class_declaration",
    "function_definition",
    "function_declaration",
    "method_definition",
    "method_declaration",
    "function_item",
    "struct_item",
    "enum_item",
    "interface_declaration",
    "type_alias_declaration",
    "lexical_declaration",
}

IDENTIFIER_KINDS = {
    "identifier",
    "property_identifier",
    "type_identifier",
    "scoped_identifier",
    "field_identifier",
}


@dataclass(frozen=True)
class Tag:
    path: str
    line: int
    kind: str
    name: str
    signature: str
    is_definition: bool


def extract_tags(path: str, text: str, language: str | None = None) -> list[Tag]:
    language = language_for_path(path, language)
    try:
        parser = get_tree_sitter_parser(language)
        tree = parser.parse(text.encode("utf-8"))
    except Exception:
        return lexical_tags(path, text)
    root = tree.root_node
    lines = text.splitlines()
    tags: list[Tag] = []

    def walk(node) -> None:  # type: ignore[no-untyped-def]
        kind = node.type
        if kind in DEFINITION_KINDS:
            name = node_name(node, text)
            if name:
                line = int(node.start_point[0]) + 1
                tags.append(
                    Tag(
                        path=path,
                        line=line,
                        kind=simplify_kind(kind),
                        name=name,
                        signature=safe_line(lines, line),
                        is_definition=True,
                    )
                )
        elif kind in IDENTIFIER_KINDS:
            value = node_text(node, text)
            if value and len(value) > 1:
                line = int(node.start_point[0]) + 1
                tags.append(
                    Tag(
                        path=path,
                        line=line,
                        kind="reference",
                        name=value,
                        signature=safe_line(lines, line),
                        is_definition=False,
                    )
                )
        for child in node.children:
            walk(child)

    walk(root)
    if not any(tag.is_definition for tag in tags):
        return lexical_tags(path, text)
    return dedupe_tags(tags)


def node_name(node, text: str) -> str:  # type: ignore[no-untyped-def]
    for field in ("name", "declarator"):
        child = node.child_by_field_name(field)
        if child is not None:
            value = first_identifier(child, text)
            if value:
                return value
    return first_identifier(node, text)


def first_identifier(node, text: str) -> str:  # type: ignore[no-untyped-def]
    if node.type in IDENTIFIER_KINDS:
        return node_text(node, text)
    for child in node.children:
        value = first_identifier(child, text)
        if value:
            return value
    return ""


def node_text(node, text: str) -> str:  # type: ignore[no-untyped-def]
    view = NormalizedView.from_text(text)
    start, end = view.project_byte_span(int(node.start_byte), int(node.end_byte))
    return text[start:end]


def lexical_tags(path: str, text: str) -> list[Tag]:
    tags: list[Tag] = []
    lines = text.splitlines()
    patterns = (
        ("class", re.compile(r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)")),
        ("interface", re.compile(r"^\s*(?:export\s+)?interface\s+([A-Za-z_$][\w$]*)")),
        ("type", re.compile(r"^\s*(?:export\s+)?type\s+([A-Za-z_$][\w$]*)\s*=")),
        ("function", re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(")),
        ("function", re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(")),
        ("class", re.compile(r"^\s*class\s+([A-Za-z_]\w*)")),
        ("function", re.compile(r"^\s*(?:pub\s+)?fn\s+([A-Za-z_]\w*)\s*\(")),
        ("function", re.compile(r"^\s*func\s+(?:\([^)]+\)\s*)?([A-Za-z_]\w*)\s*\(")),
    )
    for line_number, line in enumerate(lines, start=1):
        for kind, pattern in patterns:
            match = pattern.match(line)
            if match:
                tags.append(Tag(path, line_number, kind, match.group(1), line.strip()[:180], True))
                break
    for match in re.finditer(r"\b[A-Za-z_][A-Za-z0-9_]*\b", text):
        if len(tags) > 400:
            break
        value = match.group(0)
        line = text.count("\n", 0, match.start()) + 1
        tags.append(Tag(path, line, "reference", value, safe_line(lines, line), False))
    return dedupe_tags(tags)


def dedupe_tags(tags: Iterable[Tag]) -> list[Tag]:
    seen: set[tuple[str, int, str, str, bool]] = set()
    result: list[Tag] = []
    for tag in tags:
        key = (tag.path, tag.line, tag.kind, tag.name, tag.is_definition)
        if key in seen:
            continue
        seen.add(key)
        result.append(tag)
    return result


def simplify_kind(kind: str) -> str:
    if "class" in kind:
        return "class"
    if "function" in kind:
        return "function"
    if "method" in kind:
        return "method"
    if "struct" in kind:
        return "struct"
    if "enum" in kind:
        return "enum"
    if "interface" in kind:
        return "interface"
    if "type" in kind:
        return "type"
    return kind


def split_symbol_terms(text: str) -> set[str]:
    terms: set[str] = set()
    for token in re.findall(r"[A-Za-z0-9_.$/-]+", text):
        lowered = token.lower()
        if len(lowered) >= 2:
            terms.add(lowered)
        for part in re.split(r"[_./-]+", token):
            if len(part) >= 2:
                terms.add(part.lower())
            pieces = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z]|$)|\d+", part)
            for piece in pieces:
                if len(piece) >= 2:
                    terms.add(piece.lower())
    return terms


def safe_line(lines: list[str], lineno: int) -> str:
    if 1 <= lineno <= len(lines):
        return lines[lineno - 1].strip()[:180]
    return ""
