"""Task-aware context selection without a persistent index."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .bundle import BundleOptions, create_bundle, iter_candidate_files
from .encoding import decode_bytes, is_probably_binary
from .ignore import IgnoreSpec
from .repomap import RepoMapOptions, create_repo_map
from .safety import RootPolicy
from .tokens import count_tokens


@dataclass(frozen=True)
class SelectOptions:
    root: Path
    task: str
    include_globs: tuple[str, ...] = ("**/*",)
    exclude_globs: tuple[str, ...] = ()
    extensions: tuple[str, ...] = ()
    max_file_bytes: int = 256 * 1024
    max_files: int = 24
    max_tokens: int = 30_000
    token_model: str = "gpt-5.5"
    include_tests: bool = True
    output_format: str = "markdown"


@dataclass(frozen=True)
class SelectedFile:
    path: str
    score: int
    reason: str
    tokens: int


@dataclass(frozen=True)
class SelectResult:
    root: Path
    selected: tuple[SelectedFile, ...]
    text: str


def select_context(options: SelectOptions, policy: RootPolicy | None = None) -> SelectResult:
    policy = policy or RootPolicy.single(options.root)
    root = policy.resolve_root(options.root)
    terms = query_terms(options.task)
    symbol_map = create_repo_map(
        RepoMapOptions(root=root, query=options.task, max_total_symbols=400),
        policy=policy,
    )
    symbol_scores: dict[str, int] = {}
    symbol_names: dict[str, list[str]] = {}
    for symbol in symbol_map.symbols:
        symbol_scores[symbol.path] = max(symbol_scores.get(symbol.path, 0), symbol.score + 8)
        symbol_names.setdefault(symbol.path, []).append(symbol.name)

    ignore_spec = IgnoreSpec.from_root(root)
    candidates: list[SelectedFile] = []
    bundle_options = BundleOptions(
        root=root,
        include_globs=options.include_globs,
        exclude_globs=options.exclude_globs,
        extensions=options.extensions,
        max_file_bytes=options.max_file_bytes,
        max_files=1000,
        manifest_only=True,
    )
    for path in iter_candidate_files(bundle_options, ignore_spec=ignore_spec):
        rel = path.relative_to(root).as_posix()
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if len(raw) > options.max_file_bytes or is_probably_binary(raw):
            continue
        decoded = decode_bytes(raw)
        score, reasons = score_file(rel, decoded.text, terms, symbol_scores, symbol_names)
        if options.include_tests and is_test_path(rel):
            score += 3
            reasons.append("test file")
        if score <= 0:
            continue
        token_count = count_tokens(decoded.text, options.token_model)
        candidates.append(SelectedFile(rel, score, ", ".join(reasons), token_count))

    selected = choose_budget(candidates, options.max_files, options.max_tokens)
    bundle = create_bundle(
        BundleOptions(
            root=root,
            include_globs=tuple(item.path for item in selected) or ("__no_matches__",),
            max_files=options.max_files,
            max_total_bytes=options.max_file_bytes * max(1, options.max_files),
            token_model=options.token_model,
            output_format="markdown" if options.output_format != "json" else "jsonl",
        ),
        policy=policy,
    )
    text = render_select(root, options, selected, reorder_bundle(bundle.text, [item.path for item in selected]))
    return SelectResult(root=root, selected=tuple(selected), text=text)


def score_file(
    rel: str,
    content: str,
    terms: tuple[str, ...],
    symbol_scores: dict[str, int],
    symbol_names: dict[str, list[str]],
) -> tuple[int, list[str]]:
    lower_path = rel.lower()
    lower_content = content.lower()
    score = 0
    reasons: list[str] = []
    path_hits = sum(1 for term in terms if term in lower_path)
    if path_hits:
        score += path_hits * 8
        reasons.append(f"path hits={path_hits}")
    content_hits = sum(lower_content.count(term) for term in terms if len(term) >= 3)
    if content_hits:
        score += min(content_hits, 20)
        reasons.append(f"content hits={content_hits}")
    if rel in symbol_scores:
        score += symbol_scores[rel]
        names = ", ".join(symbol_names.get(rel, [])[:4])
        reasons.append(f"symbol match: {names}")
    if rel.lower() in {"readme.md", "agents.md", "pyproject.toml", "package.json"}:
        score += 2
        reasons.append("project context")
    return score, reasons


def choose_budget(candidates: list[SelectedFile], max_files: int, max_tokens: int) -> list[SelectedFile]:
    selected: list[SelectedFile] = []
    used_tokens = 0
    for item in sorted(candidates, key=lambda row: (-row.score, row.tokens, row.path)):
        if len(selected) >= max_files:
            break
        if used_tokens + item.tokens > max_tokens and selected:
            continue
        selected.append(item)
        used_tokens += item.tokens
    return selected


def render_select(root: Path, options: SelectOptions, selected: list[SelectedFile], bundle_text: str) -> str:
    if options.output_format == "json":
        return json.dumps(
            {
                "root": str(root),
                "task": options.task,
                "selected": [item.__dict__ for item in selected],
                "bundle": bundle_text,
            },
            ensure_ascii=False,
            indent=2,
        )
    lines = [
        "# Selected Context",
        "",
        f"- Root: `{root}`",
        f"- Task: `{options.task}`",
        f"- Selected files: `{len(selected)}`",
        f"- Token budget: `{options.max_tokens}`",
        "",
        "## Selection Rationale",
        "",
        "| path | score | tokens | reason |",
        "| --- | ---: | ---: | --- |",
    ]
    for item in selected:
        lines.append(f"| `{item.path}` | {item.score} | {item.tokens} | {item.reason} |")
    lines.extend(["", "## Bundle", "", bundle_text.rstrip(), ""])
    return "\n".join(lines)


def reorder_bundle(bundle_text: str, ordered_paths: list[str]) -> str:
    """Keep manifest as-is but reorder markdown file sections to match selection rationale."""

    marker = "\n## Files\n"
    if marker not in bundle_text:
        return bundle_text
    head, files_part = bundle_text.split(marker, 1)
    sections: dict[str, str] = {}
    current_path = ""
    current_lines: list[str] = []
    for line in files_part.splitlines(keepends=True):
        match = re.match(r"### `(.+?)`", line)
        if match:
            if current_path:
                sections[current_path] = "".join(current_lines)
            current_path = match.group(1)
            current_lines = [line]
        else:
            current_lines.append(line)
    if current_path:
        sections[current_path] = "".join(current_lines)
    ordered_set = set(ordered_paths)
    ordered = [sections[path] for path in ordered_paths if path in sections]
    ordered.extend(section for path, section in sections.items() if path not in ordered_set)
    return head + marker + "".join(ordered)


def query_terms(task: str) -> tuple[str, ...]:
    stop = {
        "the",
        "and",
        "for",
        "with",
        "from",
        "this",
        "that",
        "fix",
        "bug",
        "issue",
        "add",
        "update",
        "change",
    }
    terms = []
    for term in re.findall(r"[A-Za-z0-9_.$/-]+", task.lower()):
        if len(term) >= 3 and term not in stop:
            terms.append(term)
    return tuple(dict.fromkeys(terms))


def is_test_path(path: str) -> bool:
    lower = path.lower()
    return "/test" in lower or lower.startswith("test") or ".test." in lower or ".spec." in lower
