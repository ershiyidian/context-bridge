"""Repository map generation backed by tree-sitter tags and reference PageRank."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .bundle import BundleOptions, iter_candidate_files
from .encoding import decode_bytes, is_probably_binary
from .graph import score_tags, symbol_node
from .ignore import IgnoreSpec
from .safety import DEFAULT_EXCLUDE_DIRS, DEFAULT_SECRET_GLOBS, RootPolicy
from .symbols import Tag, extract_tags


DEFAULT_MAP_EXTENSIONS = (
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".vue",
    ".go",
    ".rs",
    ".java",
    ".cs",
    ".php",
    ".rb",
    ".svelte",
)


@dataclass(frozen=True)
class RepoMapOptions:
    root: Path
    include_globs: tuple[str, ...] = ("**/*",)
    exclude_globs: tuple[str, ...] = ()
    extensions: tuple[str, ...] = DEFAULT_MAP_EXTENSIONS
    include_dirs: tuple[str, ...] = ()
    exclude_dirs: tuple[str, ...] = tuple(sorted(DEFAULT_EXCLUDE_DIRS))
    max_file_bytes: int = 256 * 1024
    max_files: int = 300
    max_symbols_per_file: int = 24
    max_total_symbols: int = 800
    respect_gitignore: bool = True
    ignore_patterns: tuple[str, ...] = ()
    query: str = ""
    output_format: str = "markdown"


@dataclass(frozen=True)
class Symbol:
    path: str
    line: int
    kind: str
    name: str
    signature: str
    score: float = 0.0
    referenced_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class RepoMapResult:
    root: Path
    symbols: tuple[Symbol, ...]
    skipped: tuple[str, ...]
    text: str


def create_repo_map(options: RepoMapOptions, policy: RootPolicy | None = None) -> RepoMapResult:
    policy = policy or RootPolicy.single(options.root)
    root = policy.resolve_root(options.root)
    bundle_options = BundleOptions(
        root=root,
        include_globs=options.include_globs,
        exclude_globs=options.exclude_globs + DEFAULT_SECRET_GLOBS,
        extensions=options.extensions,
        include_dirs=options.include_dirs,
        exclude_dirs=options.exclude_dirs,
        max_file_bytes=options.max_file_bytes,
        max_total_bytes=options.max_file_bytes * max(1, options.max_files),
        max_files=options.max_files,
        manifest_only=True,
    )

    tags: list[Tag] = []
    skipped: list[str] = []
    inspected = 0
    ignore_spec = IgnoreSpec.from_root(root, options.ignore_patterns) if options.respect_gitignore else IgnoreSpec()
    for path in iter_candidate_files(bundle_options, ignore_spec=ignore_spec):
        if inspected >= options.max_files:
            skipped.append("file budget reached")
            break
        rel = path.relative_to(root).as_posix()
        inspected += 1
        try:
            policy.resolve_child(root, rel, must_exist=True)
            raw = path.read_bytes()
            if len(raw) > options.max_file_bytes:
                skipped.append(f"{rel}: larger than max file bytes")
                continue
            if is_probably_binary(raw):
                skipped.append(f"{rel}: binary")
                continue
            decoded = decode_bytes(raw)
            tags.extend(extract_tags(rel, decoded.text))
        except Exception as exc:
            skipped.append(f"{rel}: {exc}")

    scores = score_tags(tags, options.query)
    symbols_by_path: dict[str, list[Symbol]] = {}
    for tag in tags:
        if not tag.is_definition:
            continue
        node = symbol_node(tag)
        symbol = Symbol(
            path=tag.path,
            line=tag.line,
            kind=tag.kind,
            name=tag.name,
            signature=tag.signature,
            score=scores.symbol_scores.get(node, 0.0),
            referenced_by=scores.referenced_by.get(node, ()),
        )
        symbols_by_path.setdefault(tag.path, []).append(symbol)

    symbols: list[Symbol] = []
    for path, items in symbols_by_path.items():
        ranked = sorted(items, key=lambda item: (-item.score, item.line, item.name))
        symbols.extend(ranked[: options.max_symbols_per_file])
    final_symbols = sorted(symbols, key=lambda item: (-item.score, item.path, item.line))[: options.max_total_symbols]
    text = render_repo_map(root, final_symbols, skipped, options)
    return RepoMapResult(root=root, symbols=tuple(final_symbols), skipped=tuple(skipped), text=text)


def render_repo_map(
    root: Path,
    symbols: list[Symbol],
    skipped: list[str],
    options: RepoMapOptions,
) -> str:
    if options.output_format == "jsonl":
        import json

        rows = [json.dumps({"type": "repo_map", "root": str(root), "symbols": len(symbols)}, ensure_ascii=False)]
        rows.extend(json.dumps({"type": "symbol", **symbol.__dict__}, ensure_ascii=False) for symbol in symbols)
        rows.extend(json.dumps({"type": "skipped", "message": item}, ensure_ascii=False) for item in skipped)
        return "\n".join(rows) + "\n"

    grouped: dict[str, list[Symbol]] = {}
    for symbol in sorted(symbols, key=lambda item: (item.path, item.line)):
        grouped.setdefault(symbol.path, []).append(symbol)

    lines = [
        "# Repository Map",
        "",
        f"- Root: `{root}`",
        f"- Symbols: `{len(symbols)}`",
        "- Engine: `tree-sitter + reference PageRank`",
        "",
    ]
    for path, items in grouped.items():
        lines.append(f"## `{path}`")
        for item in items:
            refs = ", ".join(item.referenced_by) if item.referenced_by else "-"
            lines.append(
                f"- L{item.line} `{item.kind}` `{item.name}` "
                f"pagerank={item.score:.6f} referenced_by=`{refs}`: `{item.signature}`"
            )
        lines.append("")
    if skipped:
        lines.extend(["## Skipped", ""])
        lines.extend(f"- {item}" for item in skipped[:100])
    return "\n".join(lines).rstrip() + "\n"
