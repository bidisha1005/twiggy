"""SSE streaming event types emitted by POST /api/chat/stream."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

SSEEventType = Literal[
    "text_delta",
    "tool_start",
    "tool_end",
    "recommendations",
    "cart",
    "preview",
    "order",
    "error",
    "done",
]


class SSEEvent(BaseModel):
    id: str
    event: SSEEventType
    data: dict[str, Any] = Field(default_factory=dict)
