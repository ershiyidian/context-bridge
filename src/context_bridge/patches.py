"""Parse and apply LLM-friendly search/replace patches."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .encoding import decode_bytes, detect_newline, normalize_newlines
from .safety import RootPolicy, SafetyError


@dataclass(frozen=True)
class PatchBlock:
    file_path: str
    search_block: str
    replace_block: str
    start_line_in_source: int
    source_format: str = "search_replace"


@dataclass(frozen=True)
class MatchResult:
    start: int
    end: int
    strategy: str
    occurrences: int = 1


@dataclass(frozen=True)
class PatchOptions:
    root: Path
    dry_run: bool = True
    backup: bool = True
    create: bool = True
    delete: bool = False
    fuzzy: bool = True
    max_file_bytes: int = 2 * 1024 * 1024
    require_unique: bool = True
    output_format: str = "text"


@dataclass(frozen=True)
class PatchOutcome:
    file_path: str
    start_line: int
    ok: bool
    status: str
    message: str
    strategy: str = ""
    diff: str = ""


@dataclass(frozen=True)
class ApplyResult:
    parsed: int
    outcomes: tuple[PatchOutcome, ...]
    dry_run: bool

    @property
    def ok(self) -> bool:
        return bool(self.parsed) and all(item.ok for item in self.outcomes)

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "dry_run": self.dry_run,
            "parsed": self.parsed,
            "outcomes": [item.__dict__ for item in self.outcomes],
        }


SEARCH_START_RE = re.compile(r"^<<<<<<<\s*(SEARCH|ORIGINAL)?\s*$")
SEPARATOR_RE = re.compile(r"^=======\s*$")
REPLACE_END_RE = re.compile(r"^>>>>>>>\s*(REPLACE|UPDATED)?\s*$")
FILE_HEADER_RES = (
    re.compile(r"^---\s*文件路径[:：]\s*(.+?)\s*---$"),
    re.compile(r"^---\s*(?:file|path|filepath)[:：]\s*(.+?)\s*---$", re.IGNORECASE),
    re.compile(r"^###\s+`?([^`]+?)`?\s*$"),
)
FENCED_FILE_RE = re.compile(
    r"```(?:[A-Za-z0-9_+-]+)?\s+file=(?P<path>[^\n`]+)\n(?P<content>.*?)\n```",
    re.DOTALL,
)


def parse_patch_text(text: str) -> list[PatchBlock]:
    """Parse SEARCH/REPLACE blocks with Chinese or English file headers."""

    fenced = parse_fenced_file_blocks(text)
    if fenced:
        return fenced

    unified = parse_simple_unified_diff(text)
    if unified:
        return unified

    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    patches: list[PatchBlock] = []
    current_file: str | None = None
    search_lines: list[str] = []
    replace_lines: list[str] = []
    state = "idle"
    start_line = 0

    for index, line in enumerate(lines, start=1):
        if state == "idle":
            header = parse_file_header(line)
            if header:
                current_file = header
                continue
            if SEARCH_START_RE.match(line.strip()):
                if not current_file:
                    raise ValueError(f"patch block at line {index} has no file header")
                search_lines = []
                replace_lines = []
                start_line = index
                state = "search"
            continue

        if state == "search":
            if SEPARATOR_RE.match(line.strip()):
                state = "replace"
            else:
                search_lines.append(line)
            continue

        if state == "replace":
            if REPLACE_END_RE.match(line.strip()):
                patches.append(
                    PatchBlock(
                        file_path=current_file or "",
                        search_block="\n".join(search_lines),
                        replace_block="\n".join(replace_lines),
                        start_line_in_source=start_line,
                    )
                )
                state = "idle"
                continue
            replace_lines.append(line)

    if state != "idle":
        raise ValueError(f"unterminated patch block starting at line {start_line}")
    return patches


def parse_fenced_file_blocks(text: str) -> list[PatchBlock]:
    patches: list[PatchBlock] = []
    for match in FENCED_FILE_RE.finditer(text):
        path = match.group("path").strip()
        content = match.group("content")
        start_line = text[: match.start()].count("\n") + 1
        patches.append(
            PatchBlock(
                file_path=path,
                search_block="",
                replace_block=content if content.endswith("\n") else content + "\n",
                start_line_in_source=start_line,
                source_format="fenced_file",
            )
        )
    return patches


def parse_simple_unified_diff(text: str) -> list[PatchBlock]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    patches: list[PatchBlock] = []
    index = 0
    current_file = ""
    while index < len(lines):
        line = lines[index]
        if line.startswith("--- "):
            if index + 1 < len(lines) and lines[index + 1].startswith("+++ "):
                current_file = clean_diff_path(lines[index + 1][4:].strip())
                index += 2
                continue
        if line.startswith("@@") and current_file:
            start_line = index + 1
            search: list[str] = []
            replace: list[str] = []
            index += 1
            while index < len(lines) and not lines[index].startswith("@@") and not lines[index].startswith("--- "):
                hunk_line = lines[index]
                if hunk_line.startswith(" "):
                    search.append(hunk_line[1:])
                    replace.append(hunk_line[1:])
                elif hunk_line.startswith("-"):
                    search.append(hunk_line[1:])
                elif hunk_line.startswith("+"):
                    replace.append(hunk_line[1:])
                elif hunk_line == r"\ No newline at end of file":
                    pass
                index += 1
            if search or replace:
                patches.append(
                    PatchBlock(
                        file_path=current_file,
                        search_block="\n".join(search),
                        replace_block="\n".join(replace),
                        start_line_in_source=start_line,
                        source_format="unified_diff",
                    )
                )
            continue
        index += 1
    return patches


def clean_diff_path(path: str) -> str:
    if path.startswith(("a/", "b/")):
        return path[2:]
    if path in ("/dev/null", "dev/null"):
        return ""
    return path


def parse_file_header(line: str) -> str | None:
    stripped = line.strip()
    for pattern in FILE_HEADER_RES:
        match = pattern.match(stripped)
        if match:
            path = match.group(1).strip()
            if path and not path.lower().startswith(("context bundle", "manifest", "skipped")):
                return path
    return None


def apply_patch_text(
    patch_text: str,
    options: PatchOptions,
    policy: RootPolicy | None = None,
) -> ApplyResult:
    patches = parse_patch_text(patch_text)
    return apply_patches(patches, options, policy=policy)


def apply_patches(
    patches: Iterable[PatchBlock],
    options: PatchOptions,
    policy: RootPolicy | None = None,
) -> ApplyResult:
    policy = policy or RootPolicy.single(options.root)
    root = policy.resolve_root(options.root)
    grouped: dict[str, list[PatchBlock]] = {}
    for patch in patches:
        grouped.setdefault(patch.file_path, []).append(patch)

    outcomes: list[PatchOutcome] = []
    for rel_path, file_patches in grouped.items():
        try:
            target = policy.resolve_child(root, rel_path, for_write=True)
        except SafetyError as exc:
            for patch in file_patches:
                outcomes.append(fail(patch, "unsafe-path", str(exc)))
            continue

        file_outcomes, _ = apply_file_patches(target, root, file_patches, options)
        outcomes.extend(file_outcomes)

    return ApplyResult(
        parsed=sum(len(items) for items in grouped.values()),
        outcomes=tuple(outcomes),
        dry_run=options.dry_run,
    )


def apply_file_patches(
    target: Path,
    root: Path,
    patches: list[PatchBlock],
    options: PatchOptions,
) -> tuple[list[PatchOutcome], str | None]:
    rel_path = target.relative_to(root).as_posix()
    exists = target.exists()
    original_text = ""
    encoding = "utf-8"
    newline = "\n"

    if exists:
        try:
            size = target.stat().st_size
            if size > options.max_file_bytes:
                return (
                    [
                        fail(
                            patch,
                            "too-large",
                            f"target larger than max file bytes ({size} > {options.max_file_bytes})",
                        )
                        for patch in patches
                    ],
                    None,
                )
            raw = target.read_bytes()
            decoded = decode_bytes(raw)
            original_text = decoded.text
            encoding = "utf-8-sig" if decoded.encoding == "utf-8-sig" else "utf-8"
            newline = detect_newline(original_text)
        except OSError as exc:
            return ([fail(patch, "read-failed", str(exc)) for patch in patches], None)
    elif not options.create:
        return ([fail(patch, "missing", "target file does not exist") for patch in patches], None)

    working = original_text
    outcomes: list[PatchOutcome] = []
    applied_any = False

    for patch in patches:
        try:
            new_text, match = apply_one_patch(working, patch, exists=exists, options=options)
            diff = unified_diff(rel_path, working, new_text)
            working = new_text
            applied_any = True
            outcomes.append(
                PatchOutcome(
                    file_path=patch.file_path,
                    start_line=patch.start_line_in_source,
                    ok=True,
                    status="would-apply" if options.dry_run else "matched",
                    message="patch matched",
                    strategy=match.strategy,
                    diff=diff,
                )
            )
            exists = True
        except ValueError as exc:
            outcomes.append(fail(patch, "match-failed", str(exc)))

    if applied_any and not options.dry_run:
        if all(item.ok for item in outcomes):
            try:
                write_text_atomic(target, working, encoding=encoding, newline=newline, backup=options.backup)
                outcomes = [
                    PatchOutcome(
                        file_path=item.file_path,
                        start_line=item.start_line,
                        ok=item.ok,
                        status="applied",
                        message=item.message,
                        strategy=item.strategy,
                        diff=item.diff,
                    )
                    for item in outcomes
                ]
            except OSError as exc:
                outcomes = [
                    PatchOutcome(
                        file_path=item.file_path,
                        start_line=item.start_line,
                        ok=False,
                        status="write-failed",
                        message=str(exc),
                        strategy=item.strategy,
                        diff=item.diff,
                    )
                    if item.ok
                    else item
                    for item in outcomes
                ]
        else:
            outcomes = [
                PatchOutcome(
                    file_path=item.file_path,
                    start_line=item.start_line,
                    ok=item.ok,
                    status="not-written" if item.ok else item.status,
                    message="patch matched but file was not written because another patch failed"
                    if item.ok
                    else item.message,
                    strategy=item.strategy,
                    diff=item.diff,
                )
                for item in outcomes
            ]
    return outcomes, working if applied_any else None


def apply_one_patch(
    original: str,
    patch: PatchBlock,
    *,
    exists: bool,
    options: PatchOptions,
) -> tuple[str, MatchResult]:
    search = normalize_patch_payload(patch.search_block)
    replace = normalize_patch_payload(patch.replace_block)

    if not exists and search.strip():
        raise ValueError("new files require an empty SEARCH block")
    if not exists and not options.create:
        raise ValueError("file creation is disabled")
    if not exists:
        return replace, MatchResult(0, 0, "create")
    if not search.strip():
        if options.delete and not replace.strip():
            return "", MatchResult(0, len(original), "delete-file-content")
        raise ValueError("empty SEARCH is only allowed for new files")

    match = find_match(original, search, fuzzy=options.fuzzy, require_unique=options.require_unique)
    return original[: match.start] + replace + original[match.end :], match


def normalize_patch_payload(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def find_match(
    original: str,
    search: str,
    *,
    fuzzy: bool,
    require_unique: bool,
) -> MatchResult:
    exact_positions = find_all(original, search)
    if exact_positions:
        if require_unique and len(exact_positions) > 1:
            raise ValueError(f"SEARCH block matched {len(exact_positions)} times exactly")
        start = exact_positions[0]
        return MatchResult(start, start + len(search), "exact", len(exact_positions))

    stripped = search.strip("\n")
    if stripped != search and stripped:
        positions = find_all(original, stripped)
        if positions:
            if require_unique and len(positions) > 1:
                raise ValueError(f"trimmed SEARCH block matched {len(positions)} times")
            start = positions[0]
            return MatchResult(start, start + len(stripped), "trim-newlines", len(positions))

    if not fuzzy:
        raise ValueError("SEARCH block was not found")

    line_match = find_line_match(original, search, require_unique=require_unique)
    if line_match:
        return line_match

    raise ValueError("SEARCH block was not found")


def find_all(haystack: str, needle: str) -> list[int]:
    if not needle:
        return []
    positions: list[int] = []
    start = 0
    while True:
        index = haystack.find(needle, start)
        if index < 0:
            return positions
        positions.append(index)
        start = index + max(1, len(needle))


def find_line_match(original: str, search: str, *, require_unique: bool) -> MatchResult | None:
    original_lines = original.splitlines(keepends=True)
    search_lines = search.splitlines(keepends=True)
    if not search_lines:
        return None
    normalized_original = [line.rstrip() for line in original.splitlines()]
    normalized_search = [line.rstrip() for line in search.splitlines()]
    window = len(normalized_search)
    starts: list[int] = []
    for index in range(0, len(normalized_original) - window + 1):
        if normalized_original[index : index + window] == normalized_search:
            starts.append(index)
    if not starts:
        return None
    if require_unique and len(starts) > 1:
        raise ValueError(f"line-normalized SEARCH block matched {len(starts)} times")

    char_offsets = [0]
    running = 0
    for line in original_lines:
        running += len(line)
        char_offsets.append(running)
    line_index = starts[0]
    start = char_offsets[line_index]
    end = char_offsets[line_index + window]
    return MatchResult(start, end, "line-rstrip", len(starts))


def unified_diff(path: str, before: str, after: str) -> str:
    if before == after:
        return ""
    before_lines = before.splitlines(keepends=True)
    after_lines = after.splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(
            before_lines,
            after_lines,
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            lineterm="",
        )
    )


def write_text_atomic(
    path: Path,
    text: str,
    *,
    encoding: str,
    newline: str,
    backup: bool,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = normalize_newlines(text, newline)
    if backup and path.exists():
        backup_dir = path.parent / ".context-bridge" / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        backup_path = backup_dir / f"{path.name}.{stamp}.{digest}.bak"
        shutil.copy2(path, backup_path)

    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as handle:
            handle.write(normalized)
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        finally:
            raise


def fail(patch: PatchBlock, status: str, message: str) -> PatchOutcome:
    return PatchOutcome(
        file_path=patch.file_path,
        start_line=patch.start_line_in_source,
        ok=False,
        status=status,
        message=message,
    )


def format_apply_result(result: ApplyResult, *, output_format: str = "text", include_diffs: bool = True) -> str:
    if output_format == "json":
        return json.dumps(result.to_dict(), ensure_ascii=False, indent=2)

    lines = [
        f"ok: {str(result.ok).lower()}",
        f"dry_run: {str(result.dry_run).lower()}",
        f"parsed: {result.parsed}",
    ]
    for item in result.outcomes:
        marker = "OK" if item.ok else "FAIL"
        lines.append(f"{marker} {item.file_path}:{item.start_line} [{item.status}] {item.message}")
        if item.strategy:
            lines.append(f"  strategy: {item.strategy}")
        if include_diffs and item.diff:
            lines.append(item.diff.rstrip())
    return "\n".join(lines).rstrip() + "\n"
