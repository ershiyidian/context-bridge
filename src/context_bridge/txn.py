"""Cross-file transactional writes for semantic patch application."""

from __future__ import annotations

import hashlib
import json
import os
import tarfile
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .safety import RootPolicy
from .verify import VerifyError, run_verify
from .vfs import FileState, ShadowVFS


class TransactionError(RuntimeError):
    """Raised when a transaction cannot prepare, verify, commit, or roll back."""


@dataclass(frozen=True)
class TransactionRecord:
    transaction_id: str
    path: Path
    state: str
    files: tuple[str, ...]


class Transaction:
    """ShadowVFS-backed two-phase file transaction."""

    def __init__(self, root: Path, policy: RootPolicy, *, transaction_id: str | None = None) -> None:
        self.root = root
        self.policy = policy
        self.transaction_id = transaction_id or new_transaction_id()
        self.txn_dir = root / ".context-bridge" / "txn" / self.transaction_id
        self.vfs = ShadowVFS(root, policy)
        self._prepared = False
        self.verify_errors: tuple[VerifyError, ...] = ()

    def write_text(self, rel_path: str, text: str) -> None:
        self.vfs.write_text(rel_path, text)

    def prepare(self, *, verify: bool = True) -> None:
        if not self.vfs.changed_paths():
            self._prepared = True
            return
        self.txn_dir.mkdir(parents=True, exist_ok=True)
        self._write_manifest()
        self._write_originals()
        write_intent(self.txn_dir, "PREPARED")
        verify_result = run_verify(self.root, self.vfs, enabled=verify)
        self.verify_errors = verify_result.errors
        if not verify_result.ok:
            write_intent(self.txn_dir, "ABORTED")
            raise TransactionError("verification failed")
        self._prepared = True

    def commit(self) -> None:
        if not self._prepared:
            raise TransactionError("transaction must be prepared before commit")
        if not self.vfs.changed_paths():
            return
        self._check_optimistic_locks()
        write_intent(self.txn_dir, "COMMITTING")
        try:
            for rel_path, text in self.vfs.writes.items():
                target = self.policy.resolve_child(self.root, rel_path, for_write=True)
                target.parent.mkdir(parents=True, exist_ok=True)
                fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
                tmp_path = Path(tmp_name)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                        handle.write(text)
                    os.replace(tmp_path, target)
                except Exception:
                    tmp_path.unlink(missing_ok=True)
                    raise
        except Exception as exc:
            restore_originals(self.root, self.txn_dir)
            write_intent(self.txn_dir, "ROLLED_BACK")
            raise TransactionError(f"commit failed and was rolled back: {exc}") from exc
        write_intent(self.txn_dir, "COMMITTED")

    def rollback(self) -> None:
        if not self.txn_dir.exists():
            raise TransactionError(f"transaction does not exist: {self.transaction_id}")
        restore_originals(self.root, self.txn_dir)
        write_intent(self.txn_dir, "ROLLED_BACK")

    def _write_manifest(self) -> None:
        manifest = {
            "transaction_id": self.transaction_id,
            "root": str(self.root),
            "created_at": int(time.time()),
            "files": [],
        }
        for rel_path in self.vfs.changed_paths():
            original = self.vfs.originals.get(rel_path, FileState(rel_path, False, "", None))
            new_text = self.vfs.writes[rel_path]
            manifest["files"].append(
                {
                    "path": rel_path,
                    "original_exists": original.exists,
                    "original_sha256": original.digest,
                    "original_mtime_ns": original.mtime_ns,
                    "target_sha256": hashlib.sha256(new_text.encode("utf-8")).hexdigest(),
                }
            )
        (self.txn_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    def _write_originals(self) -> None:
        archive = self.txn_dir / "originals.tar"
        with tarfile.open(archive, "w") as tar:
            for rel_path in self.vfs.changed_paths():
                original = self.vfs.originals.get(rel_path)
                if not original or not original.exists:
                    continue
                target = self.policy.resolve_child(self.root, rel_path, must_exist=True)
                tar.add(target, arcname=rel_path)

    def _check_optimistic_locks(self) -> None:
        for rel_path in self.vfs.changed_paths():
            original = self.vfs.originals.get(rel_path, FileState(rel_path, False, "", None))
            target = self.policy.resolve_child(self.root, rel_path, for_write=True)
            if not original.exists:
                if target.exists():
                    raise TransactionError(f"target was created concurrently: {rel_path}")
                continue
            if not target.exists():
                raise TransactionError(f"target was deleted concurrently: {rel_path}")
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
            if digest != original.digest:
                raise TransactionError(f"target changed since prepare: {rel_path}")


def new_transaction_id() -> str:
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + uuid.uuid4().hex[:12]


def write_intent(txn_dir: Path, state: str) -> None:
    with (txn_dir / "intent.log").open("a", encoding="utf-8") as handle:
        handle.write(state + "\n")


def read_intent(txn_dir: Path) -> str:
    path = txn_dir / "intent.log"
    if not path.exists():
        return "UNKNOWN"
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return lines[-1] if lines else "UNKNOWN"


def list_transactions(root: Path) -> list[TransactionRecord]:
    base = root / ".context-bridge" / "txn"
    if not base.exists():
        return []
    records: list[TransactionRecord] = []
    for txn_dir in sorted(path for path in base.iterdir() if path.is_dir()):
        manifest_path = txn_dir / "manifest.json"
        files: tuple[str, ...] = ()
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                files = tuple(str(item.get("path", "")) for item in manifest.get("files", []))
            except Exception:
                files = ()
        records.append(TransactionRecord(txn_dir.name, txn_dir, read_intent(txn_dir), files))
    return records


def restore_originals(root: Path, txn_dir: Path) -> None:
    manifest_path = txn_dir / "manifest.json"
    if not manifest_path.exists():
        raise TransactionError(f"missing manifest: {txn_dir}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = manifest.get("files", [])
    archive = txn_dir / "originals.tar"
    restored = set()
    if archive.exists():
        with tarfile.open(archive, "r") as tar:
            for member in tar.getmembers():
                target = (root / member.name).resolve(strict=False)
                if not str(target).startswith(str(root.resolve())):
                    raise TransactionError(f"archive path escapes root: {member.name}")
                if not member.isfile():
                    raise TransactionError(f"archive member is not a regular file: {member.name}")
                source = tar.extractfile(member)
                if source is None:
                    raise TransactionError(f"archive member cannot be read: {member.name}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with source, target.open("wb") as handle:
                    handle.write(source.read())
                restored.add(member.name.replace("\\", "/"))
    for item in files:
        rel_path = str(item.get("path", "")).replace("\\", "/")
        if item.get("original_exists"):
            continue
        target = root / rel_path
        if target.exists() and rel_path not in restored:
            target.unlink()


def recover_incomplete_transactions(root: Path) -> list[TransactionRecord]:
    recovered: list[TransactionRecord] = []
    for record in list_transactions(root):
        if record.state == "COMMITTING":
            restore_originals(root, record.path)
            write_intent(record.path, "ROLLED_BACK")
            recovered.append(record)
    return recovered


def gc_transactions(root: Path, *, older_than_days: int = 14) -> int:
    base = root / ".context-bridge" / "txn"
    if not base.exists():
        return 0
    cutoff = time.time() - older_than_days * 86400
    removed = 0
    for record in list_transactions(root):
        if record.state in {"COMMITTED", "ABORTED", "ROLLED_BACK"} and record.path.stat().st_mtime < cutoff:
            import shutil

            shutil.rmtree(record.path, ignore_errors=True)
            removed += 1
    return removed
