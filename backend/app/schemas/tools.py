"""Generic MCP tool input/error schemas."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ViewCartInput(BaseModel):
    """Empty input schema for view_cart."""

    model_config = ConfigDict(extra="forbid")


class ToolErrorPayload(BaseModel):
    ok: bool = False
    code: str
    message: str
    summary: str
    alternatives: list[dict[str, Any]] = Field(default_factory=list)
    confirmation_id: str | None = None
    expires_at: str | None = None
    total: int | None = None
    requires_second_confirmation: bool = False
