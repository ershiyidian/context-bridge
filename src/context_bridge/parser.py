"""Parser and language helpers for semantic patching and repository maps."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .norm import NormalizedView


LANGUAGE_BY_SUFFIX = {
    ".py": "python",
    ".pyw": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".cs": "csharp",
    ".php": "php",
    ".rb": "ruby",
    ".vue": "vue",
    ".svelte": "svelte",
    ".html": "html",
    ".css": "css",
    ".scss": "scss",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".md": "markdown",
    ".sh": "bash",
    ".ps1": "powershell",
    ".sql": "sql",
    ".xml": "xml",
}


AST_GREP_LANGUAGES = {
    "c",
    "cpp",
    "csharp",
    "css",
    "go",
    "html",
    "java",
    "javascript",
    "json",
    "kotlin",
    "php",
    "python",
    "ruby",
    "rust",
    "scala",
    "swift",
    "tsx",
    "typescript",
}


@dataclass(frozen=True)
class ParsedTree:
    language: str
    root: Any
    view: NormalizedView


def language_for_path(path: str | Path, explicit: str | None = None) -> str:
    if explicit:
        return normalize_language(explicit)
    suffix = Path(str(path)).suffix.lower()
    return LANGUAGE_BY_SUFFIX.get(suffix, suffix.lstrip(".") or "text")


def normalize_language(language: str) -> str:
    lowered = language.strip().lower()
    aliases = {
        "py": "python",
        "js": "javascript",
        "jsx": "javascript",
        "ts": "typescript",
        "tsreact": "tsx",
        "typescriptreact": "tsx",
        "rs": "rust",
        "cs": "csharp",
        "shell": "bash",
        "sh": "bash",
        "yml": "yaml",
    }
    return aliases.get(lowered, lowered)


def parse_ast_grep(view: NormalizedView, language: str) -> ParsedTree:
    language = normalize_language(language)
    if language not in AST_GREP_LANGUAGES:
        raise ValueError(f"ast-grep language is not supported for semantic edits: {language}")
    from ast_grep_py import SgRoot

    return ParsedTree(language=language, root=SgRoot(view.normalized, language).root(), view=view)


def get_tree_sitter_parser(language: str) -> Any:
    from tree_sitter_language_pack import get_parser

    return get_parser(normalize_language(language))


def supported_tree_sitter(language: str) -> bool:
    try:
        get_tree_sitter_parser(language)
        return True
    except Exception:
        return False


def line_for_offset(text: str, offset: int) -> int:
    return text.count("\n", 0, max(0, min(offset, len(text)))) + 1
