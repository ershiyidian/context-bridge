"""Apply structured SemPatch blocks through AST matching and transactions."""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .norm import NormalizedView
from .safety import RootPolicy, SafetyError
from .sempatch import (
    PlannedEdit,
    SemPatch,
    SemPatchError,
    apply_planned_edits,
    parse_sempatch_text,
    plan_edit,
)
from .txn import Transaction, TransactionError


@dataclass(frozen=True)
class PatchOptions:
    root: Path
    dry_run: bool = True
    create: bool = True
    delete: bool = False
    max_file_bytes: int = 2 * 1024 * 1024
    output_format: str = "text"
    verify: bool = True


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
    transaction_id: str = ""
    verify_errors: tuple[dict[str, object], ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return bool(self.parsed) and all(item.ok for item in self.outcomes) and not self.verify_errors

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "dry_run": self.dry_run,
            "parsed": self.parsed,
            "transaction_id": self.transaction_id,
            "verify_errors": list(self.verify_errors),
            "outcomes": [item.__dict__ for item in self.outcomes],
        }


def parse_patch_text(text: str) -> list[SemPatch]:
    """Parse SemPatch blocks.

    Kept as a thin compatibility name for Python callers. The legacy
    text- and diff-based parsers were intentionally removed.
    """

    return parse_sempatch_text(text)


def apply_patch_text(
    patch_text: str,
    options: PatchOptions,
    policy: RootPolicy | None = None,
) -> ApplyResult:
    patches = parse_sempatch_text(patch_text)
    return apply_patches(patches, options, policy=policy)


def apply_patches(
    patches: Iterable[SemPatch],
    options: PatchOptions,
    policy: RootPolicy | None = None,
) -> ApplyResult:
    policy = policy or RootPolicy.single(options.root)
    root = policy.resolve_root(options.root)
    grouped: dict[str, list[SemPatch]] = {}
    parsed = 0
    outcomes: list[PatchOutcome] = []
    for patch in patches:
        parsed += 1
        grouped.setdefault(patch.file_path, []).append(patch)

    txn = Transaction(root, policy)
    for rel_path, file_patches in grouped.items():
        try:
            target = policy.resolve_child(root, rel_path, for_write=True)
        except SafetyError as exc:
            outcomes.extend(fail(patch, "unsafe-path", str(exc)) for patch in file_patches)
            continue
        file_outcomes = plan_file_patches(txn, target, root, file_patches, options)
        outcomes.extend(file_outcomes)

    if not outcomes:
        return ApplyResult(parsed=parsed, outcomes=(), dry_run=options.dry_run, transaction_id=txn.transaction_id)

    if all(item.ok for item in outcomes):
        if not options.dry_run:
            try:
                txn.prepare(verify=options.verify)
                txn.commit()
                outcomes = tuple(
                    PatchOutcome(
                        file_path=item.file_path,
                        start_line=item.start_line,
                        ok=True,
                        status="applied",
                        message=item.message,
                        strategy=item.strategy,
                        diff=item.diff,
                    )
                    for item in outcomes
                )
                return ApplyResult(
                    parsed=parsed,
                    outcomes=outcomes,
                    dry_run=False,
                    transaction_id=txn.transaction_id,
                )
            except TransactionError as exc:
                verify_errors = tuple(error.__dict__ for error in txn.verify_errors)
                outcomes = [
                    PatchOutcome(
                        file_path=item.file_path,
                        start_line=item.start_line,
                        ok=False,
                        status="verify-failed" if verify_errors else "transaction-failed",
                        message=str(exc),
                        strategy=item.strategy,
                        diff=item.diff,
                    )
                    for item in outcomes
                ]
                return ApplyResult(
                    parsed=parsed,
                    outcomes=tuple(outcomes),
                    dry_run=False,
                    transaction_id=txn.transaction_id,
                    verify_errors=verify_errors,
                )
    elif not options.dry_run:
        outcomes = [
            PatchOutcome(
                file_path=item.file_path,
                start_line=item.start_line,
                ok=item.ok,
                status="not-written" if item.ok else item.status,
                message="patch planned but transaction was not written because another patch failed"
                if item.ok
                else item.message,
                strategy=item.strategy,
                diff=item.diff,
            )
            for item in outcomes
        ]

    return ApplyResult(
        parsed=parsed,
        outcomes=tuple(outcomes),
        dry_run=options.dry_run,
        transaction_id=txn.transaction_id,
    )


def plan_file_patches(
    txn: Transaction,
    target: Path,
    root: Path,
    patches: list[SemPatch],
    options: PatchOptions,
) -> list[PatchOutcome]:
    rel_path = target.relative_to(root).as_posix()
    outcomes: list[PatchOutcome] = []
    state = None
    try:
        state = txn.vfs.read_text(rel_path, max_file_bytes=options.max_file_bytes)
    except Exception as exc:
        return [fail(patch, "read-failed", str(exc)) for patch in patches]

    exists = state.exists
    planned: list[PlannedEdit] = []
    create_patch = next((patch for patch in patches if patch.op == "create_file"), None)
    if create_patch is not None and len(patches) > 1:
        return [fail(patch, "match-failed", "create_file cannot be combined with other operations on the same file") for patch in patches]
    for patch in patches:
        try:
            view = NormalizedView.from_text(state.text if state.exists else "")
            edit = plan_edit(view, patch, exists=exists, create=options.create)
            planned.append(edit)
            exists = True
            outcomes.append(
                PatchOutcome(
                    file_path=patch.file_path,
                    start_line=edit.start_line,
                    ok=True,
                    status="would-apply" if options.dry_run else "planned",
                    message="semantic selector matched",
                    strategy=edit.strategy,
                    diff="",
                )
            )
        except SemPatchError as exc:
            outcomes.append(fail(patch, "match-failed", str(exc)))
        except Exception as exc:
            outcomes.append(fail(patch, "apply-failed", str(exc)))

    if planned and all(item.ok for item in outcomes):
        try:
            new_text = apply_planned_edits(state.text if state.exists else "", planned)
        except SemPatchError as exc:
            return [
                PatchOutcome(
                    file_path=item.file_path,
                    start_line=item.start_line,
                    ok=False,
                    status="overlap-failed",
                    message=str(exc),
                    strategy=item.strategy,
                    diff=item.diff,
                )
                for item in outcomes
            ]
        combined_diff = unified_diff(rel_path, state.text if state.exists else "", new_text)
        outcomes = [
            PatchOutcome(
                file_path=item.file_path,
                start_line=item.start_line,
                ok=item.ok,
                status=item.status,
                message=item.message,
                strategy=item.strategy,
                diff=combined_diff,
            )
            for item in outcomes
        ]
        txn.write_text(rel_path, new_text)
    return outcomes


def unified_diff(path: str, before: str, after: str) -> str:
    if before == after:
        return ""
    return "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            lineterm="",
        )
    )


def fail(patch: SemPatch, status: str, message: str) -> PatchOutcome:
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
    if result.transaction_id:
        lines.append(f"transaction_id: {result.transaction_id}")
    if result.verify_errors:
        lines.append("verify_errors:")
        for error in result.verify_errors:
            command = " ".join(str(part) for part in error.get("command", ()))
            lines.append(
                f"- {error.get('language')} [{error.get('returncode')}] {command}: "
                f"{str(error.get('output', '')).strip()[:300]}"
            )
    for item in result.outcomes:
        marker = "OK" if item.ok else "FAIL"
        lines.append(f"{marker} {item.file_path}:{item.start_line} [{item.status}] {item.message}")
        if item.strategy:
            lines.append(f"  strategy: {item.strategy}")
        if include_diffs and item.diff:
            lines.append(item.diff.rstrip())
    return "\n".join(lines).rstrip() + "\n"
