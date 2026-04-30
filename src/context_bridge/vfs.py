"""In-memory shadow filesystem for transactional patch preparation."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from .encoding import decode_bytes
from .safety import RootPolicy


@dataclass(frozen=True)
class FileState:
    rel_path: str
    exists: bool
    digest: str
    mtime_ns: int | None
    encoding: str = "utf-8"
    had_decode_errors: bool = False
    text: str = ""


class ShadowVFS:
    """Read-through/write-shadow VFS scoped to a repository root."""

    def __init__(self, root: Path, policy: RootPolicy) -> None:
        self.root = root
        self.policy = policy
        self._originals: dict[str, FileState] = {}
        self._writes: dict[str, str] = {}

    @property
    def originals(self) -> dict[str, FileState]:
        return dict(self._originals)

    @property
    def writes(self) -> dict[str, str]:
        return dict(self._writes)

    def read_text(self, rel_path: str, *, max_file_bytes: int) -> FileState:
        rel_path = normalize_rel(rel_path)
        if rel_path in self._writes:
            original = self._originals.get(rel_path)
            return FileState(
                rel_path=rel_path,
                exists=True,
                digest=original.digest if original else "",
                mtime_ns=original.mtime_ns if original else None,
                encoding=original.encoding if original else "utf-8",
                had_decode_errors=original.had_decode_errors if original else False,
                text=self._writes[rel_path],
            )
        if rel_path in self._originals:
            return self._originals[rel_path]
        path = self.policy.resolve_child(self.root, rel_path, for_write=True)
        if not path.exists():
            state = FileState(rel_path=rel_path, exists=False, digest="", mtime_ns=None)
            self._originals[rel_path] = state
            return state
        stat = path.stat()
        if stat.st_size > max_file_bytes:
            raise ValueError(f"target larger than max file bytes ({stat.st_size} > {max_file_bytes})")
        raw = path.read_bytes()
        decoded = decode_bytes(raw)
        state = FileState(
            rel_path=rel_path,
            exists=True,
            digest=hashlib.sha256(raw).hexdigest(),
            mtime_ns=stat.st_mtime_ns,
            encoding="utf-8-sig" if decoded.encoding == "utf-8-sig" else "utf-8",
            had_decode_errors=decoded.had_errors,
            text=decoded.text,
        )
        self._originals[rel_path] = state
        return state

    def write_text(self, rel_path: str, text: str) -> None:
        self._writes[normalize_rel(rel_path)] = text

    def changed_paths(self) -> tuple[str, ...]:
        return tuple(sorted(self._writes))


def normalize_rel(path: str | Path) -> str:
    return Path(str(path).replace("\\", "/")).as_posix()
