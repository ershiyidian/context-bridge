"""Pydantic schema for machine-validated SemPatch output."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class SemSelectorModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    rule: dict[str, Any]
    anchor: dict[str, Any] | None = None


class SemPatchModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: str
    language: str | None = None
    op: Literal["replace", "insert_before", "insert_after", "delete", "create_file"]
    selector: SemSelectorModel | None = None
    replacement: str | None = None
    content: str | None = None


class SemPatchListModel(BaseModel):
    patches: list[SemPatchModel] = Field(default_factory=list)


def sempatch_json_schema() -> dict[str, Any]:
    return TypeAdapter(SemPatchListModel).json_schema()


def sempatch_schema_markdown() -> str:
    import json

    return "```json\n" + json.dumps(sempatch_json_schema(), ensure_ascii=False, indent=2) + "\n```"
