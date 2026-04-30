"""TOML profile loading for repeated context workflows."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any


CONFIG_FILENAMES = (".context-bridge.toml", "context-bridge.toml")


@dataclass(frozen=True)
class ProfileConfig:
    name: str
    values: dict[str, Any]
    source: Path | None = None


def load_profile(root: Path, profile: str = "default") -> ProfileConfig:
    config_path = find_config(root)
    if not config_path:
        return ProfileConfig(name=profile, values={}, source=None)
    data = tomllib.loads(config_path.read_text(encoding="utf-8"))
    profiles = data.get("profiles", {})
    if not isinstance(profiles, dict):
        raise ValueError("profiles must be a TOML table")
    base = profiles.get("default", {})
    selected = profiles.get(profile, {})
    if profile != "default" and not selected:
        raise ValueError(f"profile not found: {profile}")
    if not isinstance(base, dict) or not isinstance(selected, dict):
        raise ValueError("profile entries must be TOML tables")
    values = merge_dicts(base, selected)
    return ProfileConfig(name=profile, values=values, source=config_path)


def load_config(root: Path) -> dict[str, Any]:
    config_path = find_config(root)
    if not config_path:
        return {}
    data = tomllib.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("config root must be a TOML table")
    return data


def load_verify_commands(root: Path) -> dict[str, list[str]]:
    data = load_config(root)
    verify = data.get("verify", {})
    if not isinstance(verify, dict):
        raise ValueError("verify must be a TOML table")
    commands: dict[str, list[str]] = {}
    for language, value in verify.items():
        if isinstance(value, str):
            commands[str(language)] = value.split()
        elif isinstance(value, list) and all(isinstance(item, str) for item in value):
            commands[str(language)] = list(value)
        else:
            raise ValueError(f"verify.{language} must be a string or list of strings")
    return commands


def find_config(root: Path) -> Path | None:
    current = root.resolve()
    for candidate_root in (current, *current.parents):
        for name in CONFIG_FILENAMES:
            path = candidate_root / name
            if path.is_file():
                return path
    return None


def merge_dicts(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_dicts(merged[key], value)
        else:
            merged[key] = value
    return merged


def list_value(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(item.strip() for item in value.split(",") if item.strip())
    if isinstance(value, list):
        return tuple(str(item).strip() for item in value if str(item).strip())
    raise ValueError(f"expected string or list, got {type(value).__name__}")


def bool_value(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise ValueError(f"expected bool, got {type(value).__name__}")


def int_value(value: Any, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, int):
        return value
    raise ValueError(f"expected int, got {type(value).__name__}")


def str_value(value: Any, default: str) -> str:
    if value is None:
        return default
    return str(value)
