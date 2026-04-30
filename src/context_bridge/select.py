"""Task-aware context selection using repository reference PageRank."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .bundle import BundleOptions, create_bundle, iter_candidate_files
from .encoding import decode_bytes, is_probably_binary
from .graph import score_tags
from .ignore import IgnoreSpec
from .safety import RootPolicy
from .symbols import extract_tags, split_symbol_terms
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
    score: float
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
    ignore_spec = IgnoreSpec.from_root(root)
    bundle_options = BundleOptions(
        root=root,
        include_globs=options.include_globs,
        exclude_globs=options.exclude_globs,
        extensions=options.extensions,
        max_file_bytes=options.max_file_bytes,
        max_files=1000,
        manifest_only=True,
    )

    file_text: dict[str, str] = {}
    file_tokens: dict[str, int] = {}
    all_tags = []
    for path in iter_candidate_files(bundle_options, ignore_spec=ignore_spec):
        rel = path.relative_to(root).as_posix()
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if len(raw) > options.max_file_bytes or is_probably_binary(raw):
            continue
        decoded = decode_bytes(raw)
        file_text[rel] = decoded.text
        file_tokens[rel] = count_tokens(decoded.text, options.token_model)
        all_tags.extend(extract_tags(rel, decoded.text))

    scores = score_tags(all_tags, options.task)
    terms = split_symbol_terms(options.task)
    candidates: list[SelectedFile] = []
    for rel, text in file_text.items():
        path_hits = len(terms.intersection(split_symbol_terms(rel)))
        symbol_hits = [
            tag.name for tag in all_tags if tag.path == rel and tag.is_definition and terms.intersection(split_symbol_terms(tag.name))
        ]
        graph_score = scores.file_scores.get(rel, 0.0)
        score = 0.7 * graph_score + 0.2 * path_hits + 0.1 * len(symbol_hits)
        reasons: list[str] = []
        if graph_score:
            reasons.append(f"pagerank={graph_score:.6f}")
        if path_hits:
            reasons.append(f"path_hits={path_hits}")
        if symbol_hits:
            reasons.append("symbol_hits=" + ", ".join(symbol_hits[:4]))
        if options.include_tests and is_test_path(rel):
            score += 0.05
            reasons.append("test file")
        if rel.lower() in {"readme.md", "agents.md", "pyproject.toml", "package.json"}:
            score += 0.02
            reasons.append("project context")
        if score <= 0 and terms and any(term in text.lower() for term in terms if len(term) >= 3):
            score += 0.01
            reasons.append("lexical fallback")
        if score <= 0:
            continue
        candidates.append(SelectedFile(rel, score, ", ".join(reasons), file_tokens[rel]))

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
        "- Selector: `tree-sitter reference graph + personalized PageRank`",
        "",
        "## Selection Rationale",
        "",
        "| path | score | tokens | reason |",
        "| --- | ---: | ---: | --- |",
    ]
    for item in selected:
        lines.append(f"| `{item.path}` | {item.score:.6f} | {item.tokens} | {item.reason} |")
    lines.extend(["", "## Bundle", "", bundle_text.rstrip(), ""])
    return "\n".join(lines)


def reorder_bundle(bundle_text: str, ordered_paths: list[str]) -> str:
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


def is_test_path(path: str) -> bool:
    lower = path.lower()
    return "/test" in lower or lower.startswith("test") or ".test." in lower or ".spec." in lower
