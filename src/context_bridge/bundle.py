"""Create bounded, provenance-rich code context bundles."""

from __future__ import annotations

import fnmatch
import hashlib
import html
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .encoding import decode_bytes, is_probably_binary
from .ignore import IgnoreSpec
from .safety import DEFAULT_EXCLUDE_DIRS, DEFAULT_SECRET_GLOBS, RootPolicy, is_hidden_relative
from .secrets import SecretFinding, scan_text
from .tokens import count_tokens


DEFAULT_TEXT_EXTENSIONS = {
    ".c",
    ".cc",
    ".cpp",
    ".cs",
    ".css",
    ".go",
    ".h",
    ".hpp",
    ".html",
    ".java",
    ".js",
    ".json",
    ".jsx",
    ".kt",
    ".lua",
    ".md",
    ".mjs",
    ".php",
    ".py",
    ".rb",
    ".rs",
    ".sh",
    ".sql",
    ".svelte",
    ".toml",
    ".ts",
    ".tsx",
    ".txt",
    ".vue",
    ".xml",
    ".yaml",
    ".yml",
}


@dataclass(frozen=True)
class BundleOptions:
    root: Path
    include_globs: tuple[str, ...] = ("**/*",)
    exclude_globs: tuple[str, ...] = ()
    extensions: tuple[str, ...] = ()
    include_dirs: tuple[str, ...] = ()
    exclude_dirs: tuple[str, ...] = tuple(sorted(DEFAULT_EXCLUDE_DIRS))
    use_default_secret_excludes: bool = True
    max_file_bytes: int = 512 * 1024
    max_total_bytes: int = 2 * 1024 * 1024
    max_files: int = 200
    allow_hidden: bool = False
    follow_symlinks: bool = False
    respect_gitignore: bool = True
    ignore_patterns: tuple[str, ...] = ()
    line_numbers: bool = False
    manifest_only: bool = False
    output_format: str = "markdown"
    token_model: str = "gpt-5.5"
    scan_secrets: bool = True
    fail_on_secrets: bool = False
    visual: bool = False


@dataclass(frozen=True)
class FileEntry:
    path: str
    size_bytes: int
    lines: int
    sha256: str
    encoding: str
    had_decode_errors: bool
    content: str = ""


@dataclass(frozen=True)
class SkippedEntry:
    path: str
    reason: str


@dataclass(frozen=True)
class BundleResult:
    root: Path
    files: tuple[FileEntry, ...]
    skipped: tuple[SkippedEntry, ...]
    text: str
    total_bytes: int
    estimated_tokens: int
    secret_findings: tuple[SecretFinding, ...] = ()

    def manifest(self) -> list[dict[str, object]]:
        return [
            {
                "path": item.path,
                "bytes": item.size_bytes,
                "lines": item.lines,
                "sha256": item.sha256,
                "encoding": item.encoding,
                "decode_errors": item.had_decode_errors,
            }
            for item in self.files
        ]


def create_bundle(options: BundleOptions, policy: RootPolicy | None = None) -> BundleResult:
    policy = policy or RootPolicy.single(options.root, allow_symlinks=options.follow_symlinks)
    root = policy.resolve_root(options.root)
    options = BundleOptions(**{**options.__dict__, "root": root})
    files: list[FileEntry] = []
    skipped: list[SkippedEntry] = []
    total_bytes = 0
    secret_findings: list[SecretFinding] = []

    ignore_spec = IgnoreSpec.from_root(root, options.ignore_patterns) if options.respect_gitignore else IgnoreSpec()

    for path in iter_candidate_files(options, ignore_spec=ignore_spec):
        rel = path.relative_to(root)
        rel_posix = rel.as_posix()
        try:
            policy.resolve_child(root, rel, must_exist=True)
        except Exception as exc:
            skipped.append(SkippedEntry(rel_posix, str(exc)))
            continue

        if len(files) >= options.max_files:
            skipped.append(SkippedEntry(rel_posix, "max files reached"))
            continue

        try:
            size = path.stat().st_size
        except OSError as exc:
            skipped.append(SkippedEntry(rel_posix, f"stat failed: {exc}"))
            continue

        if size > options.max_file_bytes:
            skipped.append(SkippedEntry(rel_posix, f"larger than max file bytes ({size})"))
            continue
        if total_bytes + size > options.max_total_bytes:
            skipped.append(SkippedEntry(rel_posix, "total byte budget reached"))
            continue

        try:
            raw = path.read_bytes()
        except OSError as exc:
            skipped.append(SkippedEntry(rel_posix, f"read failed: {exc}"))
            continue

        if is_probably_binary(raw):
            skipped.append(SkippedEntry(rel_posix, "binary file"))
            continue

        decoded = decode_bytes(raw)
        if options.scan_secrets:
            findings = scan_text(rel_posix, decoded.text)
            if findings:
                secret_findings.extend(findings)
                if options.fail_on_secrets:
                    skipped.append(SkippedEntry(rel_posix, "secret-like content detected"))
                    continue
        content = "" if options.manifest_only else decoded.text
        if options.line_numbers and content:
            content = add_line_numbers(content)
        files.append(
            FileEntry(
                path=rel_posix,
                size_bytes=size,
                lines=len(decoded.text.splitlines()),
                sha256=hashlib.sha256(raw).hexdigest(),
                encoding=decoded.encoding,
                had_decode_errors=decoded.had_errors,
                content=content,
            )
        )
        total_bytes += size

    text = render_bundle(options, files, skipped, total_bytes, secret_findings)
    if options.visual and not options.manifest_only and options.output_format.lower() == "markdown":
        text = append_visual_snapshots(options.root, text, files)
        token_count = count_tokens(text, options.token_model)
        text = re.sub(
            r"(- Estimated tokens: `)\d+(`)",
            rf"\g<1>{token_count}\2",
            text,
            count=1,
        )
    token_count = count_tokens(text, options.token_model)
    return BundleResult(
        root=root,
        files=tuple(files),
        skipped=tuple(skipped),
        text=text,
        total_bytes=total_bytes,
        estimated_tokens=token_count,
        secret_findings=tuple(secret_findings),
    )


def iter_candidate_files(options: BundleOptions, ignore_spec: IgnoreSpec | None = None) -> Iterable[Path]:
    root = options.root
    ignore_spec = ignore_spec or IgnoreSpec()
    for current, dirs, names in os.walk(root, topdown=True, followlinks=options.follow_symlinks):
        current_path = Path(current)
        rel_dir = current_path.relative_to(root)
        dirs[:] = sorted(
            dirname
            for dirname in dirs
            if should_enter_dir(rel_dir / dirname, options, ignore_spec=ignore_spec)
        )
        for name in sorted(names):
            path = current_path / name
            if path.is_symlink() and not options.follow_symlinks:
                continue
            rel = path.relative_to(root)
            if should_include_file(rel, options, ignore_spec=ignore_spec):
                yield path


def should_enter_dir(rel: Path, options: BundleOptions, ignore_spec: IgnoreSpec | None = None) -> bool:
    name = rel.name
    rel_posix = rel.as_posix()
    if ignore_spec and ignore_spec.ignored(rel_posix, is_dir=True):
        return False
    if name in options.exclude_dirs:
        return False
    if not options.allow_hidden and is_hidden_relative(rel):
        return False
    if options.include_dirs and not any(
        rel_posix == item or rel_posix.startswith(item.rstrip("/") + "/") or item.startswith(rel_posix + "/")
        for item in options.include_dirs
    ):
        return False
    return True


def should_include_file(rel: Path, options: BundleOptions, ignore_spec: IgnoreSpec | None = None) -> bool:
    rel_posix = rel.as_posix()
    if ignore_spec and ignore_spec.ignored(rel_posix, is_dir=False):
        return False
    if not options.allow_hidden and is_hidden_relative(rel):
        return False
    if options.extensions:
        wanted = {ext if ext.startswith(".") else f".{ext}" for ext in options.extensions}
        if rel.suffix.lower() not in wanted:
            return False
    elif rel.suffix.lower() and rel.suffix.lower() not in DEFAULT_TEXT_EXTENSIONS:
        return False
    if options.include_dirs and not any(
        rel_posix == item or rel_posix.startswith(item.rstrip("/") + "/")
        for item in options.include_dirs
    ):
        return False
    if not matches_any(rel_posix, options.include_globs):
        return False
    exclude_globs = options.exclude_globs
    if options.use_default_secret_excludes:
        exclude_globs = exclude_globs + DEFAULT_SECRET_GLOBS
    if matches_any(rel_posix, exclude_globs):
        return False
    return True


def matches_any(rel_posix: str, patterns: tuple[str, ...]) -> bool:
    if not patterns:
        return False
    basename = rel_posix.rsplit("/", 1)[-1]
    if any(pattern in ("*", "**", "**/*") for pattern in patterns):
        return True
    return any(
        glob_match(rel_posix, pattern) or glob_match(basename, pattern)
        for pattern in patterns
    )


def glob_match(value: str, pattern: str) -> bool:
    if fnmatch.fnmatch(value, pattern):
        return True
    if "/**/" in pattern:
        shallow = pattern.replace("/**/", "/")
        if fnmatch.fnmatch(value, shallow):
            return True
    if pattern.startswith("**/") and fnmatch.fnmatch(value, pattern[3:]):
        return True
    return False


def add_line_numbers(content: str) -> str:
    lines = content.splitlines()
    width = max(4, len(str(len(lines))))
    return "\n".join(f"{index:>{width}} | {line}" for index, line in enumerate(lines, 1))


def render_bundle(
    options: BundleOptions,
    files: list[FileEntry],
    skipped: list[SkippedEntry],
    total_bytes: int,
    secret_findings: list[SecretFinding],
) -> str:
    output_format = options.output_format.lower()
    if output_format == "xml":
        return render_xml(options, files, skipped, total_bytes, secret_findings)
    if output_format == "jsonl":
        return render_jsonl(options, files, skipped, total_bytes, secret_findings)
    if output_format != "markdown":
        raise ValueError(f"unsupported bundle format: {options.output_format}")
    return render_markdown(options, files, skipped, total_bytes, secret_findings)


def render_markdown(
    options: BundleOptions,
    files: list[FileEntry],
    skipped: list[SkippedEntry],
    total_bytes: int,
    secret_findings: list[SecretFinding],
) -> str:
    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    parts = [
        "# Context Bundle",
        "",
        f"- Root: `{options.root}`",
        f"- Generated: `{generated}`",
        f"- Files included: `{len(files)}`",
        f"- Bytes included: `{total_bytes}`",
        f"- Estimated tokens: `__TOKEN_PLACEHOLDER__`",
        f"- Secret findings: `{len(secret_findings)}`",
        "",
        "## Manifest",
        "",
        "| path | bytes | lines | sha256 | encoding |",
        "| --- | ---: | ---: | --- | --- |",
    ]
    for item in files:
        parts.append(
            f"| `{item.path}` | {item.size_bytes} | {item.lines} | `{item.sha256[:12]}` | {item.encoding} |"
        )
    if skipped:
        parts.extend(["", "## Skipped", "", "| path | reason |", "| --- | --- |"])
        for item in skipped[:200]:
            parts.append(f"| `{item.path}` | {item.reason} |")
        if len(skipped) > 200:
            parts.append(f"| ... | {len(skipped) - 200} more skipped files |")
    if secret_findings:
        parts.extend(["", "## Secret Findings", "", "| path | line | kind | preview |", "| --- | ---: | --- | --- |"])
        for item in secret_findings[:200]:
            parts.append(f"| `{item.path}` | {item.line} | {item.kind} | `{item.preview}` |")
        if len(secret_findings) > 200:
            parts.append(f"| ... |  |  | {len(secret_findings) - 200} more findings |")
    if options.manifest_only:
        rendered = "\n".join(parts).rstrip() + "\n"
        return rendered.replace("__TOKEN_PLACEHOLDER__", str(count_tokens(rendered, options.token_model)), 1)
    parts.extend(["", "## Files", ""])
    for item in files:
        fence = code_fence(item.content)
        extension = Path(item.path).suffix.lstrip(".")
        parts.extend(
            [
                f"### `{item.path}`",
                "",
                f"{fence}{extension}",
                item.content.rstrip("\n"),
                fence,
                "",
            ]
        )
    rendered = "\n".join(parts).rstrip() + "\n"
    return rendered.replace("__TOKEN_PLACEHOLDER__", str(count_tokens(rendered, options.token_model)), 1)


def render_xml(
    options: BundleOptions,
    files: list[FileEntry],
    skipped: list[SkippedEntry],
    total_bytes: int,
    secret_findings: list[SecretFinding],
) -> str:
    lines = [
        f'<context_bundle root="{html.escape(str(options.root))}" files="{len(files)}" bytes="{total_bytes}">'
    ]
    for item in files:
        lines.append(
            f'  <file path="{html.escape(item.path)}" bytes="{item.size_bytes}" lines="{item.lines}" '
            f'sha256="{item.sha256}" encoding="{html.escape(item.encoding)}">'
        )
        if not options.manifest_only:
            lines.append(html.escape(item.content))
        lines.append("  </file>")
    if skipped:
        lines.append("  <skipped>")
        for item in skipped:
            lines.append(
                f'    <file path="{html.escape(item.path)}" reason="{html.escape(item.reason)}" />'
            )
        lines.append("  </skipped>")
    if secret_findings:
        lines.append("  <secret_findings>")
        for item in secret_findings:
            lines.append(
                f'    <finding path="{html.escape(item.path)}" line="{item.line}" '
                f'kind="{html.escape(item.kind)}" preview="{html.escape(item.preview)}" />'
            )
        lines.append("  </secret_findings>")
    lines.append("</context_bundle>")
    return "\n".join(lines) + "\n"


def render_jsonl(
    options: BundleOptions,
    files: list[FileEntry],
    skipped: list[SkippedEntry],
    total_bytes: int,
    secret_findings: list[SecretFinding],
) -> str:
    records: list[str] = [
        json.dumps(
            {
                "type": "bundle",
                "root": str(options.root),
                "files": len(files),
                "bytes": total_bytes,
                "manifest_only": options.manifest_only,
            },
            ensure_ascii=False,
        )
    ]
    for item in files:
        records.append(json.dumps({"type": "file", **item.__dict__}, ensure_ascii=False))
    for item in skipped:
        records.append(json.dumps({"type": "skipped", **item.__dict__}, ensure_ascii=False))
    for item in secret_findings:
        records.append(json.dumps({"type": "secret_finding", **item.__dict__}, ensure_ascii=False))
    return "\n".join(records) + "\n"


def code_fence(content: str) -> str:
    longest = 0
    for match in re.finditer(r"`+", content):
        longest = max(longest, len(match.group(0)))
    return "`" * max(3, longest + 1)


def append_visual_snapshots(root: Path, text: str, files: list[FileEntry]) -> str:
    from .visual import is_component_path, render_component_snapshot

    snapshots = []
    for item in files:
        if is_component_path(item.path):
            snapshots.append(render_component_snapshot(root, item.path).markdown)
    if not snapshots:
        return text
    return text.rstrip() + "\n\n## Visual Snapshots\n\n" + "\n\n".join(snapshots).rstrip() + "\n"
