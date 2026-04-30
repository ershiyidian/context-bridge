"""Lightweight repository map generation for context selection."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from .bundle import BundleOptions, iter_candidate_files
from .encoding import decode_bytes, is_probably_binary
from .ignore import IgnoreSpec
from .safety import DEFAULT_EXCLUDE_DIRS, DEFAULT_SECRET_GLOBS, RootPolicy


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
    score: int = 0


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

    symbols: list[Symbol] = []
    skipped: list[str] = []
    ignore_spec = IgnoreSpec.from_root(root, options.ignore_patterns) if options.respect_gitignore else IgnoreSpec()
    for path in iter_candidate_files(bundle_options, ignore_spec=ignore_spec):
        if len(symbols) >= options.max_total_symbols:
            skipped.append("symbol budget reached")
            break
        rel = path.relative_to(root).as_posix()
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
            file_symbols = extract_symbols(rel, decoded.text, path.suffix.lower())
            ranked = rank_symbols(file_symbols, options.query)
            symbols.extend(ranked[: options.max_symbols_per_file])
        except Exception as exc:
            skipped.append(f"{rel}: {exc}")

    final_symbols = sorted(symbols, key=lambda item: (-item.score, item.path, item.line))[
        : options.max_total_symbols
    ]
    text = render_repo_map(root, final_symbols, skipped, options)
    return RepoMapResult(root=root, symbols=tuple(final_symbols), skipped=tuple(skipped), text=text)


def extract_symbols(path: str, text: str, suffix: str) -> list[Symbol]:
    if suffix == ".py":
        return extract_python_symbols(path, text)
    return extract_regex_symbols(path, text)


def extract_python_symbols(path: str, text: str) -> list[Symbol]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return extract_regex_symbols(path, text)

    lines = text.splitlines()
    symbols: list[Symbol] = []

    def visit_body(body: list[ast.stmt], parents: tuple[str, ...] = ()) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                name = ".".join((*parents, node.name))
                symbols.append(
                    Symbol(
                        path=path,
                        line=node.lineno,
                        kind="class",
                        name=name,
                        signature=safe_line(lines, node.lineno),
                    )
                )
                visit_body(node.body, (*parents, node.name))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = ".".join((*parents, node.name))
                kind = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
                symbols.append(
                    Symbol(
                        path=path,
                        line=node.lineno,
                        kind=kind,
                        name=name,
                        signature=safe_line(lines, node.lineno),
                    )
                )

    visit_body(tree.body)
    return symbols


REGEX_SYMBOLS = (
    ("class", re.compile(r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)")),
    ("interface", re.compile(r"^\s*(?:export\s+)?interface\s+([A-Za-z_$][\w$]*)")),
    ("type", re.compile(r"^\s*(?:export\s+)?type\s+([A-Za-z_$][\w$]*)\s*=")),
    (
        "function",
        re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\("),
    ),
    (
        "function",
        re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\("),
    ),
    ("function", re.compile(r"^\s*func\s+(?:\([^)]+\)\s*)?([A-Za-z_]\w*)\s*\(")),
    ("struct", re.compile(r"^\s*(?:pub\s+)?struct\s+([A-Za-z_]\w*)")),
    ("enum", re.compile(r"^\s*(?:pub\s+)?enum\s+([A-Za-z_]\w*)")),
    ("function", re.compile(r"^\s*(?:pub\s+)?fn\s+([A-Za-z_]\w*)\s*\(")),
)


def extract_regex_symbols(path: str, text: str) -> list[Symbol]:
    symbols: list[Symbol] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if len(symbols) >= 200:
            break
        for kind, pattern in REGEX_SYMBOLS:
            match = pattern.match(line)
            if match:
                symbols.append(
                    Symbol(
                        path=path,
                        line=line_number,
                        kind=kind,
                        name=match.group(1),
                        signature=line.strip()[:180],
                    )
                )
                break
    return symbols


def rank_symbols(symbols: list[Symbol], query: str) -> list[Symbol]:
    terms = [term.lower() for term in re.findall(r"[A-Za-z0-9_.$/-]+", query)]
    ranked: list[Symbol] = []
    for symbol in symbols:
        haystack = f"{symbol.path} {symbol.name} {symbol.signature}".lower()
        score = 0
        if symbol.kind in {"class", "interface", "struct", "enum"}:
            score += 3
        if symbol.name.startswith("_"):
            score -= 1
        if "export " in symbol.signature or "pub " in symbol.signature:
            score += 2
        score += sum(5 for term in terms if term and term in haystack)
        ranked.append(
            Symbol(
                path=symbol.path,
                line=symbol.line,
                kind=symbol.kind,
                name=symbol.name,
                signature=symbol.signature,
                score=score,
            )
        )
    return sorted(ranked, key=lambda item: (-item.score, item.path, item.line))


def render_repo_map(
    root: Path,
    symbols: list[Symbol],
    skipped: list[str],
    options: RepoMapOptions,
) -> str:
    if options.output_format == "jsonl":
        import json

        rows = [
            json.dumps({"type": "repo_map", "root": str(root), "symbols": len(symbols)}, ensure_ascii=False)
        ]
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
        "",
    ]
    for path, items in grouped.items():
        lines.append(f"## `{path}`")
        for item in items:
            lines.append(f"- L{item.line} `{item.kind}` `{item.name}`: `{item.signature}`")
        lines.append("")
    if skipped:
        lines.extend(["## Skipped", ""])
        lines.extend(f"- {item}" for item in skipped[:100])
    return "\n".join(lines).rstrip() + "\n"


def safe_line(lines: list[str], lineno: int) -> str:
    if 1 <= lineno <= len(lines):
        return lines[lineno - 1].strip()[:180]
    return ""
