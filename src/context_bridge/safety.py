"""Filesystem boundary checks shared by the CLI and MCP server."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


DEFAULT_EXCLUDE_DIRS = {
    ".context-bridge",
    ".git",
    ".hg",
    ".mypy_cache",
    ".next",
    ".nuxt",
    ".pytest_cache",
    ".ruff_cache",
    ".svn",
    ".tox",
    ".venv",
    "__pycache__",
    "build",
    "coverage",
    "dist",
    "node_modules",
    "target",
    "venv",
}

DEFAULT_SECRET_GLOBS = (
    "merged_*.txt",
    "**/merged_*.txt",
    "**/.env",
    "**/.env.*",
    "**/*secret*",
    "**/*secrets*",
    "**/*token*",
    "**/*credential*",
    "**/*credentials*",
    "**/*.key",
    "**/*.pem",
    "**/*.p12",
    "**/*.pfx",
    "**/id_rsa",
    "**/id_ed25519",
)


class SafetyError(ValueError):
    """Raised when a requested path would leave the allowed workspace."""


def split_env_paths(value: str | None) -> tuple[Path, ...]:
    if not value:
        return ()
    return tuple(Path(part).expanduser() for part in value.split(os.pathsep) if part)


def normalize_root(path: str | Path) -> Path:
    return Path(path).expanduser().resolve()


def is_hidden_relative(rel: Path) -> bool:
    return any(part.startswith(".") for part in rel.parts if part not in ("", "."))


@dataclass(frozen=True)
class RootPolicy:
    """Allowed root directories for read/write operations."""

    roots: tuple[Path, ...]
    allow_symlinks: bool = False

    @classmethod
    def from_env(cls, default_root: str | Path | None = None) -> "RootPolicy":
        roots = split_env_paths(os.environ.get("CONTEXT_BRIDGE_ROOTS"))
        if not roots:
            roots = (Path(default_root or os.getcwd()),)
        return cls(tuple(normalize_root(root) for root in roots))

    @classmethod
    def single(cls, root: str | Path, allow_symlinks: bool = False) -> "RootPolicy":
        return cls((normalize_root(root),), allow_symlinks=allow_symlinks)

    def resolve_root(self, requested: str | Path | None = None) -> Path:
        if requested in (None, ""):
            candidate = self.roots[0]
        else:
            candidate = normalize_root(requested)
        if not self.contains(candidate):
            allowed = ", ".join(str(root) for root in self.roots)
            raise SafetyError(f"root is outside allowed roots: {candidate} (allowed: {allowed})")
        if not candidate.is_dir():
            raise SafetyError(f"root is not a directory: {candidate}")
        return candidate

    def resolve_child(
        self,
        root: str | Path,
        child: str | Path,
        *,
        must_exist: bool = False,
        for_write: bool = False,
    ) -> Path:
        root_path = self.resolve_root(root)
        child_path = Path(child).expanduser()
        if child_path.is_absolute():
            candidate = child_path.resolve(strict=False)
        else:
            candidate = (root_path / child_path).resolve(strict=False)
        if not self._is_within(candidate, root_path):
            raise SafetyError(f"path escapes root: {child}")
        if not self.contains(candidate):
            raise SafetyError(f"path escapes allowed roots: {child}")
        if must_exist and not candidate.exists():
            raise SafetyError(f"path does not exist: {child}")
        if not self.allow_symlinks:
            self._reject_symlink_path(root_path, candidate, for_write=for_write)
        return candidate

    def contains(self, path: str | Path) -> bool:
        candidate = Path(path).expanduser().resolve(strict=False)
        return any(self._is_within(candidate, root) for root in self.roots)

    @staticmethod
    def _is_within(candidate: Path, root: Path) -> bool:
        try:
            candidate.relative_to(root)
            return True
        except ValueError:
            return False

    @staticmethod
    def _reject_symlink_path(root: Path, candidate: Path, *, for_write: bool) -> None:
        current = root
        for part in candidate.relative_to(root).parts:
            current = current / part
            if current.is_symlink():
                action = "write through" if for_write else "read through"
                raise SafetyError(f"refusing to {action} symlink path: {current}")


def parse_csv(values: Iterable[str] | None) -> tuple[str, ...]:
    if not values:
        return ()
    parsed: list[str] = []
    for value in values:
        for item in str(value).split(","):
            item = item.strip()
            if item:
                parsed.append(item)
    return tuple(parsed)
