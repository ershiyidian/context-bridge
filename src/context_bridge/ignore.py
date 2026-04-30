"""Small gitignore-style matcher without third-party dependencies."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class IgnoreRule:
    pattern: str
    negated: bool = False
    directory_only: bool = False
    anchored: bool = False


@dataclass(frozen=True)
class IgnoreSpec:
    rules: tuple[IgnoreRule, ...] = ()

    @classmethod
    def from_root(cls, root: Path, extra_patterns: tuple[str, ...] = ()) -> "IgnoreSpec":
        rules: list[IgnoreRule] = []
        for name in (".gitignore", ".contextbridgeignore"):
            path = root / name
            if path.is_file():
                rules.extend(parse_ignore_lines(path.read_text(encoding="utf-8", errors="replace").splitlines()))
        rules.extend(parse_ignore_lines(extra_patterns))
        return cls(tuple(rules))

    def ignored(self, rel_path: str, *, is_dir: bool = False) -> bool:
        rel = rel_path.replace("\\", "/").strip("/")
        ignored = False
        for rule in self.rules:
            if rule.directory_only and not is_dir and not rel.startswith(rule.pattern.strip("/") + "/"):
                continue
            if matches_rule(rel, rule, is_dir=is_dir):
                ignored = not rule.negated
        return ignored


def parse_ignore_lines(lines: tuple[str, ...] | list[str]) -> list[IgnoreRule]:
    rules: list[IgnoreRule] = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("\\#") or line.startswith("\\!"):
            line = line[1:]
        negated = line.startswith("!")
        if negated:
            line = line[1:].strip()
        if not line:
            continue
        anchored = line.startswith("/")
        if anchored:
            line = line[1:]
        directory_only = line.endswith("/")
        line = line.strip("/")
        if line:
            rules.append(
                IgnoreRule(
                    pattern=line.replace("\\", "/"),
                    negated=negated,
                    directory_only=directory_only,
                    anchored=anchored,
                )
            )
    return rules


def matches_rule(rel: str, rule: IgnoreRule, *, is_dir: bool) -> bool:
    pattern = rule.pattern
    candidates = [rel]
    if not rule.anchored and "/" not in pattern:
        candidates.extend(rel.split("/"))
    if rule.directory_only:
        if is_dir:
            candidates.append(rel + "/")
        return any(
            candidate == pattern
            or candidate.startswith(pattern.rstrip("/") + "/")
            or fnmatch.fnmatch(candidate, pattern)
            for candidate in candidates
        )
    if rule.anchored or "/" in pattern:
        return fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(rel, pattern + "/**")
    return any(fnmatch.fnmatch(candidate, pattern) for candidate in candidates)

