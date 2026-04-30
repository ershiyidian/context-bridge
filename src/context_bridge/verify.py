"""Prepare-stage verification hooks for ShadowVFS transactions."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .config import load_verify_commands
from .parser import language_for_path
from .vfs import ShadowVFS


LANGUAGE_KEYS = {
    "tsx": "typescript",
    "typescript": "typescript",
    "javascript": "javascript",
    "python": "python",
    "rust": "rust",
    "go": "go",
}


@dataclass(frozen=True)
class VerifyError:
    language: str
    command: tuple[str, ...]
    returncode: int
    output: str


@dataclass(frozen=True)
class VerifyResult:
    errors: tuple[VerifyError, ...]

    @property
    def ok(self) -> bool:
        return not self.errors


def run_verify(root: Path, vfs: ShadowVFS, *, enabled: bool = True, timeout_seconds: int = 120) -> VerifyResult:
    if not enabled:
        return VerifyResult(errors=())
    commands = load_verify_commands(root)
    if not commands:
        return VerifyResult(errors=())
    languages = changed_language_keys(vfs.changed_paths())
    selected = {language: commands[language] for language in languages if language in commands}
    if not selected:
        return VerifyResult(errors=())

    with tempfile.TemporaryDirectory(prefix="context-bridge-verify-") as tmp:
        mirror = Path(tmp) / "repo"
        copy_shadow_tree(root, mirror, vfs)
        errors: list[VerifyError] = []
        for language, command in selected.items():
            try:
                completed = subprocess.run(
                    command,
                    cwd=mirror,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    timeout=timeout_seconds,
                    shell=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                errors.append(
                    VerifyError(
                        language=language,
                        command=tuple(command),
                        returncode=124,
                        output=str(exc)[:4096],
                    )
                )
                continue
            if completed.returncode != 0:
                errors.append(
                    VerifyError(
                        language=language,
                        command=tuple(command),
                        returncode=completed.returncode,
                        output=(completed.stdout or "")[:4096],
                    )
                )
        return VerifyResult(errors=tuple(errors))


def changed_language_keys(paths: tuple[str, ...]) -> set[str]:
    languages: set[str] = set()
    for path in paths:
        language = LANGUAGE_KEYS.get(language_for_path(path), language_for_path(path))
        languages.add(language)
    return languages


def copy_shadow_tree(root: Path, mirror: Path, vfs: ShadowVFS) -> None:
    ignore_names = {".git", ".context-bridge", "__pycache__", ".pytest_cache", ".mypy_cache", "node_modules"}

    def ignore(_dir: str, names: list[str]) -> set[str]:
        return {name for name in names if name in ignore_names}

    shutil.copytree(root, mirror, ignore=ignore, symlinks=True)
    for rel_path, text in vfs.writes.items():
        target = mirror / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="")


def run_verify_command(root: Path, *, enabled: bool = True) -> VerifyResult:
    from .vfs import ShadowVFS
    from .safety import RootPolicy

    return run_verify(root, ShadowVFS(root, RootPolicy.single(root)), enabled=enabled)
