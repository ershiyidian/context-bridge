"""One-time migration from the legacy patch format to SemPatch YAML."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .parser import language_for_path


HEADER_RE = re.compile(r"^---\s*(?:文件路径[:：]|file[:：]|path[:：]|filepath[:：])\s*(.+?)\s*---\s*$", re.IGNORECASE)
SEARCH_RE = re.compile(r"^<<<<<<<\s*(?:SEARCH|ORIGINAL)?\s*$")
SEPARATOR_RE = re.compile(r"^=======\s*$")
REPLACE_RE = re.compile(r"^>>>>>>>?\s*(?:REPLACE|UPDATED)?\s*$")


@dataclass(frozen=True)
class LegacyPatch:
    file_path: str
    search: str
    replace: str


def migrate_legacy_patch_text(text: str) -> str:
    blocks = parse_legacy_patches(text)
    if not blocks:
        raise ValueError("no legacy patch blocks found")
    rendered: list[str] = []
    for block in blocks:
        rendered.append(render_sempatch(block))
    return "\n".join(rendered).rstrip() + "\n"


def parse_legacy_patches(text: str) -> list[LegacyPatch]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    current_file: str | None = None
    state = "idle"
    search_lines: list[str] = []
    replace_lines: list[str] = []
    patches: list[LegacyPatch] = []
    for line in lines:
        header = HEADER_RE.match(line.strip())
        if header and state == "idle":
            current_file = header.group(1).strip()
            continue
        if SEARCH_RE.match(line.strip()):
            if not current_file:
                raise ValueError("patch block has no file header")
            search_lines = []
            replace_lines = []
            state = "search"
            continue
        if state == "search" and SEPARATOR_RE.match(line.strip()):
            state = "replace"
            continue
        if state == "replace" and REPLACE_RE.match(line.strip()):
            patches.append(
                LegacyPatch(
                    file_path=current_file or "",
                    search="\n".join(search_lines).rstrip("\n"),
                    replace="\n".join(replace_lines).rstrip("\n"),
                )
            )
            state = "idle"
            continue
        if state == "search":
            search_lines.append(line)
        elif state == "replace":
            replace_lines.append(line)
    if state != "idle":
        raise ValueError("unterminated legacy patch block")
    return patches


def render_sempatch(block: LegacyPatch) -> str:
    language = language_for_path(block.file_path)
    lines = [
        "--- sempatch ---",
        f"file: {block.file_path}",
        f"language: {language}",
    ]
    if block.search.strip():
        lines.extend(
            [
                "op: replace",
                "selector:",
                "  rule:",
                "    pattern: |",
                indent_block(block.search, 6).rstrip(),
                "replacement: |",
                indent_block(block.replace, 2).rstrip(),
            ]
        )
    else:
        lines.extend(
            [
                "op: create_file",
                "content: |",
                indent_block(block.replace, 2).rstrip(),
            ]
        )
    lines.append("--- end sempatch ---")
    return "\n".join(lines)


def indent_block(text: str, spaces: int) -> str:
    indent = " " * spaces
    if not text:
        return indent
    return "\n".join(indent + line for line in text.splitlines()) + "\n"
