"""Structured semantic patch parsing and AST-based edit planning."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Literal

import yaml

from .norm import NormalizedView
from .parser import language_for_path, line_for_offset, parse_ast_grep


SEMPATCH_START_RE = re.compile(r"^---\s*sempatch\s*---\s*$", re.IGNORECASE | re.MULTILINE)
SEMPATCH_END_RE = re.compile(r"^---\s*end\s+sempatch\s*---\s*$", re.IGNORECASE | re.MULTILINE)
METAVAR_RE = re.compile(r"\$\$\$([A-Za-z_][A-Za-z0-9_]*)|\$([A-Za-z_][A-Za-z0-9_]*)")


SemPatchOp = Literal["replace", "insert_before", "insert_after", "delete", "create_file"]


class SemPatchError(ValueError):
    """Raised when SemPatch syntax or semantic matching fails."""


@dataclass(frozen=True)
class SemSelector:
    rule: dict[str, Any]
    anchor: dict[str, Any] | None = None


@dataclass(frozen=True)
class SemPatch:
    file_path: str
    language: str | None
    op: SemPatchOp
    selector: SemSelector | None
    replacement: str
    content: str
    start_line_in_source: int

    @property
    def creates_file(self) -> bool:
        return self.op == "create_file"


@dataclass(frozen=True)
class PlannedEdit:
    file_path: str
    start: int
    end: int
    replacement: str
    strategy: str
    start_line: int


def parse_sempatch_text(text: str) -> list[SemPatch]:
    """Parse all ``--- sempatch ---`` YAML blocks from a model response."""

    patches: list[SemPatch] = []
    position = 0
    while True:
        start = SEMPATCH_START_RE.search(text, position)
        if not start:
            break
        end = SEMPATCH_END_RE.search(text, start.end())
        if not end:
            line = text[: start.start()].count("\n") + 1
            raise SemPatchError(f"unterminated sempatch block starting at line {line}")
        body = text[start.end() : end.start()].lstrip("\n")
        source_line = text[: start.start()].count("\n") + 1
        patches.append(parse_sempatch_yaml(body, source_line))
        position = end.end()
    if not patches and text.strip():
        raise SemPatchError("no SemPatch blocks found; expected --- sempatch --- YAML blocks")
    return patches


def parse_sempatch_yaml(body: str, source_line: int) -> SemPatch:
    try:
        data = yaml.safe_load(body)
    except yaml.YAMLError as exc:
        raise SemPatchError(f"invalid SemPatch YAML at line {source_line}: {exc}") from exc
    if not isinstance(data, dict):
        raise SemPatchError(f"SemPatch block at line {source_line} must be a YAML mapping")
    file_path = require_str(data, "file", source_line).replace("\\", "/")
    op = require_str(data, "op", source_line)
    allowed = {"replace", "insert_before", "insert_after", "delete", "create_file"}
    if op not in allowed:
        raise SemPatchError(f"SemPatch {file_path}:{source_line} has unsupported op: {op}")
    language = data.get("language")
    if language is not None and not isinstance(language, str):
        raise SemPatchError(f"SemPatch {file_path}:{source_line} language must be a string")
    selector = None
    if op != "create_file":
        selector_data = data.get("selector")
        if not isinstance(selector_data, dict):
            raise SemPatchError(f"SemPatch {file_path}:{source_line} requires selector mapping")
        rule = selector_data.get("rule")
        if not isinstance(rule, dict):
            raise SemPatchError(f"SemPatch {file_path}:{source_line} requires selector.rule mapping")
        anchor = selector_data.get("anchor")
        if anchor is not None and not isinstance(anchor, dict):
            raise SemPatchError(f"SemPatch {file_path}:{source_line} selector.anchor must be a mapping")
        selector = SemSelector(rule=rule, anchor=anchor)
    replacement = optional_str(data, "replacement")
    content = optional_str(data, "content")
    if op == "create_file" and not content:
        content = replacement
    if op != "delete" and op != "create_file" and replacement is None:
        raise SemPatchError(f"SemPatch {file_path}:{source_line} requires replacement")
    if op == "create_file" and content is None:
        raise SemPatchError(f"SemPatch {file_path}:{source_line} requires content")
    return SemPatch(
        file_path=file_path,
        language=language,
        op=op,  # type: ignore[arg-type]
        selector=selector,
        replacement=replacement or "",
        content=content or "",
        start_line_in_source=source_line,
    )


def require_str(data: dict[str, Any], key: str, source_line: int) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SemPatchError(f"SemPatch at line {source_line} requires string field '{key}'")
    return value.strip()


def optional_str(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise SemPatchError(f"SemPatch field '{key}' must be a string")
    return value


def plan_edit(
    view: NormalizedView,
    patch: SemPatch,
    *,
    exists: bool,
    create: bool = True,
) -> PlannedEdit:
    if patch.op == "create_file":
        if exists:
            raise SemPatchError("create_file target already exists")
        if not create:
            raise SemPatchError("file creation is disabled")
        return PlannedEdit(
            file_path=patch.file_path,
            start=0,
            end=0,
            replacement=patch.content,
            strategy="ast-grep:create",
            start_line=patch.start_line_in_source,
        )
    if not exists:
        raise SemPatchError("target file does not exist")
    if patch.selector is None:
        raise SemPatchError("non-create SemPatch requires a selector")

    language = language_for_path(patch.file_path, patch.language)
    parsed = parse_ast_grep(view, language)
    nodes = list(parsed.root.find_all(**patch.selector.rule))
    nodes = filter_by_anchor(nodes, patch.selector.anchor)
    if len(nodes) != 1:
        raise SemPatchError(f"selector matched {len(nodes)} nodes; expected exactly 1")
    node = nodes[0]
    expanded = expand_metavars(patch.replacement, node)
    edit = node.replace(expanded)
    start, end = view.project_byte_span(int(edit.start_pos), int(edit.end_pos))
    if patch.op == "replace":
        replacement = expanded
    elif patch.op == "delete":
        replacement = ""
    elif patch.op == "insert_before":
        start = end = start
        replacement = expanded
    elif patch.op == "insert_after":
        start = end
        replacement = expanded
    else:
        raise SemPatchError(f"unsupported op: {patch.op}")
    return PlannedEdit(
        file_path=patch.file_path,
        start=start,
        end=end,
        replacement=replacement,
        strategy=f"ast-grep:{patch.op if patch.op != 'replace' else 'rule'}",
        start_line=line_for_offset(view.original, start),
    )


def apply_planned_edits(original: str, edits: Iterable[PlannedEdit]) -> str:
    ordered = sorted(edits, key=lambda item: (item.start, item.end))
    last_end = -1
    for edit in ordered:
        if edit.start < last_end:
            raise SemPatchError(f"overlapping edits in {edit.file_path}")
        last_end = edit.end
    working = original
    for edit in reversed(ordered):
        working = working[: edit.start] + edit.replacement + working[edit.end :]
    return working


def expand_metavars(template: str, node: Any) -> str:
    def replace(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(2)
        if match.group(1):
            values = node.get_multiple_matches(name)
            if values:
                return "\n".join(item.text() for item in values)
        value = node.get_match(name)
        if value is not None:
            return value.text()
        return match.group(0)

    return METAVAR_RE.sub(replace, template)


def filter_by_anchor(nodes: list[Any], anchor: dict[str, Any] | None) -> list[Any]:
    if not anchor:
        return nodes
    filtered = nodes
    if "inside" in anchor:
        inside = anchor["inside"]
        if not isinstance(inside, dict):
            raise SemPatchError("anchor.inside must be a mapping")
        filtered = [node for node in filtered if node.inside(**inside)]
    if "has" in anchor:
        has = anchor["has"]
        if not isinstance(has, dict):
            raise SemPatchError("anchor.has must be a mapping")
        filtered = [node for node in filtered if node.has(**has)]
    if "precedes" in anchor:
        precedes = anchor["precedes"]
        if not isinstance(precedes, dict):
            raise SemPatchError("anchor.precedes must be a mapping")
        filtered = [node for node in filtered if node.precedes(**precedes)]
    if "follows" in anchor:
        follows = anchor["follows"]
        if not isinstance(follows, dict):
            raise SemPatchError("anchor.follows must be a mapping")
        filtered = [node for node in filtered if node.follows(**follows)]
    text_regex = anchor.get("text_regex") or anchor.get("regex")
    if text_regex is not None:
        if not isinstance(text_regex, str):
            raise SemPatchError("anchor.regex must be a string")
        pattern = re.compile(text_regex, re.MULTILINE)
        filtered = [node for node in filtered if pattern.search(node.text())]
    return filtered


def summarize_patch(patch: SemPatch) -> dict[str, object]:
    rule = patch.selector.rule if patch.selector else {}
    selector_kind = "create_file"
    if "pattern" in rule:
        selector_kind = "pattern"
    elif "kind" in rule:
        selector_kind = str(rule["kind"])
    elif rule:
        selector_kind = ",".join(sorted(rule.keys()))
    return {
        "file_path": patch.file_path,
        "start_line": patch.start_line_in_source,
        "op": patch.op,
        "language": patch.language or language_for_path(patch.file_path),
        "selector_kind": selector_kind,
        "creates_file": patch.creates_file,
    }


def sempatch_prompt() -> str:
    return (
        "Return only SemPatch YAML blocks. Use this shape:\n"
        "--- sempatch ---\n"
        "file: src/example.py\n"
        "language: python\n"
        "op: replace\n"
        "selector:\n"
        "  rule:\n"
        "    pattern: |\n"
        "      def target($$$ARGS):\n"
        "        $$$BODY\n"
        "replacement: |\n"
        "  def target($$$ARGS):\n"
        "      $$$BODY\n"
        "--- end sempatch ---\n"
        "Selectors must match exactly one AST node. Use op: create_file with content for new files."
    )
