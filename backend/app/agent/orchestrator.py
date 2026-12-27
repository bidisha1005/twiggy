"""Agent turn orchestrator: serial MCP tool execution, approval gate, SSE events."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from backend.app.agent.approval import ApprovalGate, ApprovalIntent
from backend.app.agent.groq_client import (
    LLMClient,
    LLMProviderError,
    TokenUsage,
)
from backend.app.agent.mcp_client import (
    MCPClientProtocol,
    MCPToolResult,
    MCPToolSpec,
    WRITE_TOOLS,
    mcp_schema_to_groq_tool,
    validate_tool_call_args,
)
from backend.app.agent.prompts import (
    SYSTEM_PROMPT,
    build_context_message,
    sanitize_for_model,
    sanitize_tool_args_for_trace,
    summarize_tool_result,
)
from backend.app.agent.state import (
    append_message,
    clear_active_preview,
    get_recent_messages_for_model,
    set_active_preview,
    snapshot_state,
    update_constraints,
    update_recommendations,
)

MAX_TOOL_CALLS_PER_TURN = 8
MAX_LLM_STEPS_PER_TURN = 6


@dataclass(frozen=True)
class SSEEvent:
    event: str
    data: dict[str, Any]
    event_id: str

    def format_sse(self) -> str:
        payload = json.dumps(self.data, ensure_ascii=False, default=str)
        return f"id: {self.event_id}\nevent: {self.event}\ndata: {payload}\n\n"


@dataclass
class QuickAction:
    type: str
    dish_id: str | None = None
    replacement_dish_id: str | None = None
    quantity: int | None = None
    expected_version: int | None = None
    max_total: int | None = None
    request_id: str | None = None
    confirmation_id: str | None = None
    order_id: str | None = None
    replace_cart: bool | None = None


@dataclass
class TurnResult:
    stopped_reason: str = "completed"
    tool_calls_count: int = 0
    usage: TokenUsage = field(default_factory=TokenUsage)


class _EventEmitter:
    def __init__(self, turn_id: str) -> None:
        self._turn_id = turn_id
        self._seq = 0

    def make(self, event: str, data: dict[str, Any]) -> SSEEvent:
        self._seq += 1
        return SSEEvent(event=event, data=data, event_id=f"{self._turn_id}:{self._seq}")


def _extract_dish_ids_from_result(tool_name: str, data: dict[str, Any]) -> list[str]:
    dish_ids: list[str] = []
    if tool_name == "search_restaurants":
        for r in data.get("restaurants") or data.get("results") or []:
            if not isinstance(r, dict):
                continue
            md = r.get("matching_dish")
            if isinstance(md, dict) and md.get("id"):
                dish_ids.append(str(md["id"]))
            for d in r.get("matching_dishes") or r.get("dishes") or []:
                if isinstance(d, dict) and d.get("id"):
                    dish_ids.append(str(d["id"]))
    elif tool_name == "get_menu":
        for d in data.get("dishes") or []:
            if isinstance(d, dict) and d.get("id"):
                dish_ids.append(str(d["id"]))
    return dish_ids


def _extract_total(data: dict[str, Any]) -> int | None:
    for key in ("total", "total_amount"):
        val = data.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return int(val)
    return None


def _extract_cart_dish_id(cart_data: dict[str, Any]) -> str | None:
    items = cart_data.get("items") or []
    if len(items) == 1 and isinstance(items[0], dict):
        did = items[0].get("dish_id") or items[0].get("id")
        return str(did) if did else None
    return None


def _build_preview_summary_text(data: dict[str, Any], *, stage2: bool = False) -> str:
    total = _extract_total(data) or 0
    eta = data.get("eta_minutes")
    eta_part = f" · ETA ~{eta} min" if eta is not None else ""
    if stage2:
        return (
            f"This order is above ₹2,000 (total ₹{total}{eta_part}). "
            "No order has been placed yet. Please confirm a second time to place the order."
        )
    return (
        f"Here is your order preview for ₹{total}{eta_part}. "
        "Please confirm if you'd like me to place this order, or let me know any changes."
    )


def _format_tool_payload_for_llm(result: MCPToolResult) -> str:
    """Serialize sanitized tool result for Groq (strips descriptions, addresses, coords)."""
    if not result.ok:
        payload: dict[str, Any] = {
            "ok": False,
            "code": result.code or "TOOL_ERROR",
            "message": result.message or "Request rejected.",
        }
        if result.alternatives:
            payload["alternatives"] = sanitize_for_model(result.alternatives)
        # Preserve non-sensitive fields like stage-2 challenge metadata
        if isinstance(result.data, dict):
            for k in (
                "confirmation_id",
                "expires_at",
                "requires_second_confirmation",
                "stage",
                "total",
                "total_amount",
                "eta_minutes",
            ):
                if k in result.data and k not in payload:
                    payload[k] = sanitize_for_model(result.data[k])
        return json.dumps(payload, ensure_ascii=False)

    sanitized = sanitize_for_model(result.data)
    return json.dumps({"ok": True, "result": sanitized}, ensure_ascii=False)


async def _refresh_cart_silently(mcp_client: MCPClientProtocol) -> dict[str, Any] | None:
    res = await mcp_client.call_tool("view_cart", {})
    if res.ok and isinstance(res.data, dict):
        return res.data
    return None


def _is_preview_challenge(result: MCPToolResult) -> bool:
    if result.code == "SECOND_CONFIRMATION_REQUIRED":
        return True
    if isinstance(result.data, dict) and result.data.get("code") == "SECOND_CONFIRMATION_REQUIRED":
        return True
    return False


def _chunk_text(text: str, chunk_size: int = 80) -> list[str]:
    if not text:
        return []
    return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]


class AgentOrchestrator:
    """Coordinates Groq, Streamable HTTP MCP client, conversation state, and approval gate."""

    def __init__(
        self,
        *,
        llm: LLMClient,
        mcp_client: MCPClientProtocol,
        invalidate_confirmations: Callable[[], Awaitable[int]] | None = None,
        persist_state: Callable[[], Awaitable[None]] | None = None,
        max_tool_calls: int = MAX_TOOL_CALLS_PER_TURN,
    ) -> None:
        self.llm = llm
        self.mcp_client = mcp_client
        self._invalidate_confirmations = invalidate_confirmations
        self._persist_state = persist_state
        self.max_tool_calls = max_tool_calls

    async def _invalidate_pending(self, conv: Any) -> None:
        clear_active_preview(conv)
        if self._invalidate_confirmations is not None:
            await self._invalidate_confirmations()

    async def _save(self) -> None:
        if self._persist_state is not None:
            await self._persist_state()

    async def run_turn(
        self,
        *,
        conv: Any,
        profile: dict[str, Any],
        user_message: str | None = None,
        quick_action: QuickAction | None = None,
    ) -> AsyncIterator[SSEEvent]:
        emitter = _EventEmitter(uuid.uuid4().hex[:12])
        usage = TokenUsage()
        tool_calls_count = 0
        stopped_reason = "completed"

        try:
            if quick_action is not None:
                async for event in self._handle_quick_action(
                    emitter=emitter,
                    conv=conv,
                    action=quick_action,
                ):
                    if event.event == "tool_end":
                        tool_calls_count += 1
                    yield event
                await self._save()
                yield emitter.make(
                    "done",
                    {
                        "conversation_id": str(conv.id),
                        "usage": {
                            "prompt_tokens": usage.prompt_tokens,
                            "completion_tokens": usage.completion_tokens,
                            "total_tokens": usage.total_tokens,
                        },
                        "tool_calls": tool_calls_count,
                        "stopped_reason": stopped_reason,
                    },
                )
                return

            clean_message = (user_message or "").strip()
            if not clean_message:
                yield emitter.make(
                    "error",
                    {
                        "code": "VALIDATION_ERROR",
                        "message": "Please enter a message or choose an action.",
                        "retryable": False,
                    },
                )
                yield emitter.make(
                    "done",
                    {
                        "conversation_id": str(conv.id),
                        "usage": {
                            "prompt_tokens": 0,
                            "completion_tokens": 0,
                            "total_tokens": 0,
                        },
                        "tool_calls": 0,
                        "stopped_reason": "validation_error",
                    },
                )
                return

            gate = ApprovalGate.for_user_message(
                clean_message,
                getattr(conv, "active_preview_confirmation_id", None),
            )
            append_message(conv, "user", clean_message)

            # Rejection or modified affirmative immediately invalidates pending preview in DB.
            if gate.should_invalidate_pending() and getattr(conv, "active_preview_confirmation_id", None):
                await self._invalidate_pending(conv)
                if gate.intent == ApprovalIntent.REJECTION:
                    reply = "Okay, I cancelled that preview. No order was placed. What would you like instead?"
                    append_message(conv, "assistant", reply)
                    for chunk in _chunk_text(reply):
                        yield emitter.make("text_delta", {"delta": chunk})
                    await self._save()
                    yield emitter.make(
                        "done",
                        {
                            "conversation_id": str(conv.id),
                            "usage": {
                                "prompt_tokens": 0,
                                "completion_tokens": 0,
                                "total_tokens": 0,
                            },
                            "tool_calls": 0,
                            "stopped_reason": "preview_rejected",
                        },
                    )
                    return

            # Discover MCP tools dynamically and convert schemas to Groq format.
            try:
                tool_specs = await self.mcp_client.list_tools()
            except Exception:
                yield emitter.make(
                    "error",
                    {
                        "code": "MCP_UNAVAILABLE",
                        "message": "Unable to reach commerce tools right now. Please retry.",
                        "retryable": True,
                    },
                )
                await self._save()
                yield emitter.make(
                    "done",
                    {
                        "conversation_id": str(conv.id),
                        "usage": {
                            "prompt_tokens": 0,
                            "completion_tokens": 0,
                            "total_tokens": 0,
                        },
                        "tool_calls": 0,
                        "stopped_reason": "mcp_error",
                    },
                )
                return

            spec_map: dict[str, MCPToolSpec] = {s.name: s for s in tool_specs}
            groq_tools = [mcp_schema_to_groq_tool(s) for s in tool_specs]

            # Handle direct clean affirmative on an active preview deterministically when
            # there is no ambiguity — still executes through MCP with ApprovalGate!
            if gate.intent == ApprovalIntent.AFFIRMATIVE and gate.active_confirmation_id:
                confirm_id = gate.active_confirmation_id
                can_go, reason = gate.can_place_order(confirm_id)
                if can_go:
                    gate.consume()
                    tool_call_id = f"confirm_{uuid.uuid4().hex[:8]}"
                    args = {"confirmation_id": confirm_id}
                    yield emitter.make(
                        "tool_start",
                        {
                            "tool_call_id": tool_call_id,
                            "name": "place_order",
                            "args": sanitize_tool_args_for_trace(args),
                        },
                    )
                    res = await self.mcp_client.call_tool("place_order", args)
                    tool_calls_count += 1
                    async for ev in self._emit_tool_outcome(
                        emitter=emitter,
                        conv=conv,
                        tool_call_id=tool_call_id,
                        result=res,
                    ):
                        yield ev

                    if _is_preview_challenge(res):
                        reply = _build_preview_summary_text(res.data, stage2=True)
                        stopped_reason = "second_confirmation_required"
                    elif res.ok:
                        order_id = res.data.get("order_id") or res.data.get("id")
                        total = _extract_total(res.data)
                        status = res.data.get("status", "PLACED")
                        reply = (
                            f"Order placed! Status: {status}"
                            + (f", total ₹{total}" if total is not None else "")
                            + (f" (ID {str(order_id)[:8]})" if order_id else "")
                            + "."
                        )
                        stopped_reason = "order_placed"
                        refreshed = await _refresh_cart_silently(self.mcp_client)
                        if refreshed is not None:
                            yield emitter.make("cart", refreshed)
                    else:
                        if res.code == "INVALID_CONFIRMATION":
                            await self._invalidate_pending(conv)
                        reply = (
                            res.message
                            or "That confirmation is no longer valid. Please review a fresh preview."
                        )
                        stopped_reason = "order_rejected"

                    append_message(conv, "assistant", reply)
                    for chunk in _chunk_text(reply):
                        yield emitter.make("text_delta", {"delta": chunk})
                    await self._save()
                    yield emitter.make(
                        "done",
                        {
                            "conversation_id": str(conv.id),
                            "usage": {
                                "prompt_tokens": 0,
                                "completion_tokens": 0,
                                "total_tokens": 0,
                            },
                            "tool_calls": tool_calls_count,
                            "stopped_reason": stopped_reason,
                        },
                    )
                    return

            # Fetch authoritative cart snapshot for context (never from model memory).
            cart_snapshot = await _refresh_cart_silently(self.mcp_client)
            if cart_snapshot is not None:
                sole_dish = _extract_cart_dish_id(cart_snapshot)
                if sole_dish:
                    conv.selected_dish_id = sole_dish

            # Build messages for Groq (NO raw descriptions, NO private address, NO bearer token).
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "system",
                    "content": build_context_message(
                        profile=profile,
                        cart_summary=cart_snapshot,
                        state=snapshot_state(conv),
                    ),
                },
            ]
            history = get_recent_messages_for_model(conv, limit=12)
            messages.extend(history)

            has_executed_write = False
            preview_emitted_this_turn = False
            assistant_text_parts: list[str] = []

            for _step in range(MAX_LLM_STEPS_PER_TURN):
                try:
                    llm_resp = await self.llm.complete(
                        messages=messages,
                        tools=groq_tools if tool_calls_count < self.max_tool_calls else None,
                        # NEVER blindly retry LLM requests after a write tool ran in this turn.
                        retry_allowed=not has_executed_write,
                    )
                except LLMProviderError as exc:
                    stopped_reason = exc.code.lower()
                    if has_executed_write:
                        refreshed = await _refresh_cart_silently(self.mcp_client)
                        if refreshed is not None:
                            yield emitter.make("cart", refreshed)
                    yield emitter.make(
                        "error",
                        {
                            "code": exc.code,
                            "message": exc.message,
                            "retryable": exc.retryable,
                        },
                    )
                    retry_msg = (
                        "I couldn't reach the assistant right now. "
                        "No extra changes were made — please retry."
                    )
                    append_message(conv, "assistant", retry_msg)
                    for chunk in _chunk_text(retry_msg):
                        yield emitter.make("text_delta", {"delta": chunk})
                    await self._save()
                    yield emitter.make(
                        "done",
                        {
                            "conversation_id": str(conv.id),
                            "usage": {
                                "prompt_tokens": usage.prompt_tokens,
                                "completion_tokens": usage.completion_tokens,
                                "total_tokens": usage.total_tokens,
                            },
                            "tool_calls": tool_calls_count,
                            "stopped_reason": stopped_reason,
                        },
                    )
                    return

                usage = usage + llm_resp.usage

                if not llm_resp.tool_calls:
                    text = (llm_resp.content or "").strip()
                    if text:
                        assistant_text_parts.append(text)
                        for chunk in _chunk_text(text):
                            yield emitter.make("text_delta", {"delta": chunk})
                    elif preview_emitted_this_turn:
                        fallback = "Please review the preview above and confirm when ready."
                        assistant_text_parts.append(fallback)
                        yield emitter.make("text_delta", {"delta": fallback})
                    break

                # Record assistant tool-calling message in local loop context.
                messages.append(
                    {
                        "role": "assistant",
                        "content": llm_resp.content or "",
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {
                                    "name": tc.name,
                                    "arguments": tc.raw_arguments or json.dumps(tc.arguments),
                                },
                            }
                            for tc in llm_resp.tool_calls
                        ],
                    }
                )

                for tc in llm_resp.tool_calls:
                    if tool_calls_count >= self.max_tool_calls:
                        stopped_reason = "max_tool_calls"
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": json.dumps(
                                    {
                                        "ok": False,
                                        "code": "MAX_TOOL_CALLS",
                                        "message": "Tool call limit reached for this turn. Respond concisely to the user.",
                                    }
                                ),
                            }
                        )
                        continue

                    # Parse error check BEFORE invoking MCP.
                    if tc.parse_error:
                        tool_res = MCPToolResult(
                            tool_name=tc.name or "unknown",
                            ok=False,
                            code="VALIDATION_ERROR",
                            message=tc.parse_error,
                            duration_ms=0,
                        )
                        yield emitter.make(
                            "tool_start",
                            {
                                "tool_call_id": tc.id,
                                "name": tc.name or "unknown",
                                "args": {},
                            },
                        )
                        yield emitter.make(
                            "tool_end",
                            {
                                "tool_call_id": tc.id,
                                "name": tc.name or "unknown",
                                "ok": False,
                                "code": tool_res.code,
                                "duration_ms": 0,
                                "summary": summarize_tool_result(
                                    tc.name or "unknown", False, {}, tool_res.code
                                ),
                            },
                        )
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": _format_tool_payload_for_llm(tool_res),
                            }
                        )
                        continue

                    # Schema & forbidden-argument validation BEFORE invoking MCP.
                    valid, err_msg, clean_args = validate_tool_call_args(
                        tc.name, tc.arguments, spec_map
                    )
                    if not valid:
                        tool_res = MCPToolResult(
                            tool_name=tc.name,
                            ok=False,
                            code="VALIDATION_ERROR",
                            message=err_msg or "Invalid tool arguments.",
                            duration_ms=0,
                        )
                        yield emitter.make(
                            "tool_start",
                            {
                                "tool_call_id": tc.id,
                                "name": tc.name,
                                "args": sanitize_tool_args_for_trace(tc.arguments),
                            },
                        )
                        yield emitter.make(
                            "tool_end",
                            {
                                "tool_call_id": tc.id,
                                "name": tc.name,
                                "ok": False,
                                "code": tool_res.code,
                                "duration_ms": 0,
                                "summary": summarize_tool_result(
                                    tc.name, False, {}, tool_res.code
                                ),
                            },
                        )
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": _format_tool_payload_for_llm(tool_res),
                            }
                        )
                        continue

                    # Deterministic user-turn approval gate IN CODE for place_order.
                    if tc.name == "place_order":
                        allowed, deny_reason = gate.can_place_order(
                            clean_args.get("confirmation_id")
                        )
                        if not allowed:
                            tool_res = MCPToolResult(
                                tool_name="place_order",
                                ok=False,
                                code="APPROVAL_REQUIRED",
                                message=deny_reason,
                                duration_ms=0,
                            )
                            yield emitter.make(
                                "tool_start",
                                {
                                    "tool_call_id": tc.id,
                                    "name": "place_order",
                                    "args": {},
                                },
                            )
                            yield emitter.make(
                                "tool_end",
                                {
                                    "tool_call_id": tc.id,
                                    "name": "place_order",
                                    "ok": False,
                                    "code": "APPROVAL_REQUIRED",
                                    "duration_ms": 0,
                                    "summary": "Blocked: explicit user confirmation required",
                                },
                            )
                            messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc.id,
                                    "content": _format_tool_payload_for_llm(tool_res),
                                }
                            )
                            continue
                        gate.consume()

                    # Serial execution against the official HTTP MCP endpoint.
                    if tc.name in WRITE_TOOLS:
                        has_executed_write = True
                    if tc.name in {"search_restaurants", "get_menu"}:
                        update_constraints(conv, clean_args)

                    yield emitter.make(
                        "tool_start",
                        {
                            "tool_call_id": tc.id,
                            "name": tc.name,
                            "args": sanitize_tool_args_for_trace(clean_args),
                        },
                    )
                    res = await self.mcp_client.call_tool(tc.name, clean_args)
                    tool_calls_count += 1

                    if tc.name == "preview_order" and res.ok:
                        preview_emitted_this_turn = True
                    if _is_preview_challenge(res):
                        preview_emitted_this_turn = True

                    async for ev in self._emit_tool_outcome(
                        emitter=emitter,
                        conv=conv,
                        tool_call_id=tc.id,
                        result=res,
                    ):
                        yield ev

                    # If MCP timed out on a write tool, resync cart immediately and inform user.
                    if res.protocol_error and tc.name in WRITE_TOOLS:
                        refreshed = await _refresh_cart_silently(self.mcp_client)
                        if refreshed is not None:
                            yield emitter.make("cart", refreshed)

                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": _format_tool_payload_for_llm(res),
                        }
                    )

                if preview_emitted_this_turn:
                    # Wait for the user's fresh turn after showing preview (PRD §4.6).
                    stopped_reason = "awaiting_confirmation"
                    # Give Groq one text-only follow-up? Better yet: emit concise server-grounded
                    # preview prompt directly if no text yet, avoiding any risk of extra writes.
                    if not assistant_text_parts:
                        is_stage2 = (getattr(conv, "active_preview_stage", 1) == 2)
                        preview_data = {
                            "total": getattr(conv, "active_preview_total", 0),
                        }
                        summary = _build_preview_summary_text(preview_data, stage2=is_stage2)
                        assistant_text_parts.append(summary)
                        for chunk in _chunk_text(summary):
                            yield emitter.make("text_delta", {"delta": chunk})
                    break

            final_text = " ".join(p.strip() for p in assistant_text_parts if p.strip()).strip()
            if final_text:
                conv.pending_question = final_text if final_text.endswith("?") else None
                append_message(conv, "assistant", final_text)

            await self._save()
            yield emitter.make(
                "done",
                {
                    "conversation_id": str(conv.id),
                    "usage": {
                        "prompt_tokens": usage.prompt_tokens,
                        "completion_tokens": usage.completion_tokens,
                        "total_tokens": usage.total_tokens,
                    },
                    "tool_calls": tool_calls_count,
                    "stopped_reason": stopped_reason,
                },
            )
        except Exception:
            yield emitter.make(
                "error",
                {
                    "code": "INTERNAL_ERROR",
                    "message": "Something went wrong while processing your request. Please retry.",
                    "retryable": True,
                },
            )
            yield emitter.make(
                "done",
                {
                    "conversation_id": str(getattr(conv, "id", "")),
                    "usage": {
                        "prompt_tokens": usage.prompt_tokens,
                        "completion_tokens": usage.completion_tokens,
                        "total_tokens": usage.total_tokens,
                    },
                    "tool_calls": tool_calls_count,
                    "stopped_reason": "internal_error",
                },
            )

    async def _emit_tool_outcome(
        self,
        *,
        emitter: _EventEmitter,
        conv: Any,
        tool_call_id: str,
        result: MCPToolResult,
    ) -> AsyncIterator[SSEEvent]:
        name = result.tool_name
        summary = summarize_tool_result(name, result.ok, result.data, result.code)
        tool_end_payload: dict[str, Any] = {
            "tool_call_id": tool_call_id,
            "name": name,
            "ok": result.ok,
            "code": result.code,
            "duration_ms": result.duration_ms,
            "summary": summary,
        }
        if not result.ok and result.code == "BUDGET_EXCEEDED" and isinstance(result.data, dict):
            details = result.data.get("details") if isinstance(result.data.get("details"), dict) else result.data
            prospective = details.get("prospective_total")
            cap = details.get("cap")
            if isinstance(prospective, (int, float)) and not isinstance(prospective, bool):
                tool_end_payload["prospective_total"] = int(prospective)
            if isinstance(cap, (int, float)) and not isinstance(cap, bool):
                tool_end_payload["cap"] = int(cap)
        yield emitter.make("tool_end", tool_end_payload)

        if name in {"search_restaurants", "get_menu"} and result.ok:
            dish_ids = _extract_dish_ids_from_result(name, result.data)
            if dish_ids:
                update_recommendations(conv, dish_ids)
            yield emitter.make("recommendations", result.data)

        elif name in {"add_to_cart", "view_cart"} and result.ok:
            if name == "add_to_cart":
                await self._invalidate_pending(conv)
            sole = _extract_cart_dish_id(result.data)
            if sole:
                conv.selected_dish_id = sole
            yield emitter.make("cart", result.data)

        elif name == "preview_order" and result.ok:
            cid = result.data.get("confirmation_id")
            if isinstance(cid, str) and cid:
                stage = int(result.data.get("stage") or 1)
                set_active_preview(
                    conv,
                    confirmation_id=cid,
                    stage=stage,
                    total=_extract_total(result.data),
                    expires_at=result.data.get("expires_at"),
                )
            yield emitter.make("preview", result.data)

        elif name == "place_order":
            if _is_preview_challenge(result):
                cid = result.data.get("confirmation_id")
                if isinstance(cid, str) and cid:
                    set_active_preview(
                        conv,
                        confirmation_id=cid,
                        stage=2,
                        total=_extract_total(result.data),
                        expires_at=result.data.get("expires_at"),
                    )
                challenge_payload = dict(result.data)
                challenge_payload["requires_second_confirmation"] = True
                challenge_payload["stage"] = 2
                yield emitter.make("preview", challenge_payload)
            elif result.ok:
                clear_active_preview(conv)
                order_id = result.data.get("order_id") or result.data.get("id")
                if order_id:
                    conv.active_order_id = str(order_id)
                yield emitter.make("order", result.data)

        elif name in {"track_order", "cancel_order"} and result.ok:
            order_id = result.data.get("order_id") or result.data.get("id")
            if order_id:
                conv.active_order_id = str(order_id)
            yield emitter.make("order", result.data)

    async def _handle_quick_action(
        self,
        *,
        emitter: _EventEmitter,
        conv: Any,
        action: QuickAction,
    ) -> AsyncIterator[SSEEvent]:
        act_type = action.type.strip().lower()

        if act_type == "reject":
            await self._invalidate_pending(conv)
            msg = "Preview cancelled. No order was placed."
            append_message(conv, "assistant", msg)
            yield emitter.make("text_delta", {"delta": msg})
            return

        if act_type == "confirm":
            gate = ApprovalGate.for_ui_action(
                "confirm",
                getattr(conv, "active_preview_confirmation_id", None),
                action.confirmation_id,
            )
            allowed, reason = gate.can_place_order(action.confirmation_id)
            if not allowed:
                yield emitter.make(
                    "error",
                    {
                        "code": "INVALID_CONFIRMATION",
                        "message": reason,
                        "retryable": False,
                    },
                )
                return
            gate.consume()
            tool_call_id = f"ui_{uuid.uuid4().hex[:8]}"
            args = {"confirmation_id": action.confirmation_id}
            yield emitter.make(
                "tool_start",
                {
                    "tool_call_id": tool_call_id,
                    "name": "place_order",
                    "args": sanitize_tool_args_for_trace(args),
                },
            )
            res = await self.mcp_client.call_tool("place_order", args)
            async for ev in self._emit_tool_outcome(
                emitter=emitter, conv=conv, tool_call_id=tool_call_id, result=res
            ):
                yield ev
            if _is_preview_challenge(res):
                msg = _build_preview_summary_text(res.data, stage2=True)
                append_message(conv, "assistant", msg)
                yield emitter.make("text_delta", {"delta": msg})
            elif res.ok:
                refreshed = await _refresh_cart_silently(self.mcp_client)
                if refreshed is not None:
                    yield emitter.make("cart", refreshed)
                msg = f"Order placed ({res.data.get('status', 'PLACED')})."
                append_message(conv, "assistant", msg)
                yield emitter.make("text_delta", {"delta": msg})
            else:
                if res.code == "INVALID_CONFIRMATION":
                    await self._invalidate_pending(conv)
                yield emitter.make(
                    "error",
                    {
                        "code": res.code or "ORDER_ERROR",
                        "message": res.message or "Could not place order.",
                        "retryable": False,
                    },
                )
            return

        tool_name: str
        args = {}
        if act_type in {"add", "set_quantity", "remove", "clear", "swap"}:
            tool_name = "add_to_cart"
            args["action"] = act_type
            if action.dish_id is not None:
                args["dish_id"] = action.dish_id
            if action.replacement_dish_id is not None:
                args["replacement_dish_id"] = action.replacement_dish_id
            if action.quantity is not None:
                args["quantity"] = action.quantity
            if action.expected_version is not None:
                args["expected_version"] = action.expected_version
            if action.max_total is not None:
                args["max_total"] = action.max_total
            if action.replace_cart is not None:
                args["replace_cart"] = action.replace_cart
            args["request_id"] = action.request_id or f"ui-{uuid.uuid4().hex[:12]}"
        elif act_type == "preview":
            tool_name = "preview_order"
            if action.expected_version is not None:
                args["expected_version"] = action.expected_version
            if action.max_total is not None:
                args["max_total"] = action.max_total
        elif act_type == "view_cart":
            tool_name = "view_cart"
        elif act_type in {"track_order", "cancel_order"}:
            tool_name = act_type
            if not action.order_id:
                yield emitter.make(
                    "error",
                    {
                        "code": "VALIDATION_ERROR",
                        "message": "order_id is required.",
                        "retryable": False,
                    },
                )
                return
            args["order_id"] = action.order_id
        else:
            yield emitter.make(
                "error",
                {
                    "code": "VALIDATION_ERROR",
                    "message": f"Unsupported action: {act_type}",
                    "retryable": False,
                },
            )
            return

        # Validate against discovered MCP tool schema before calling.
        try:
            specs = await self.mcp_client.list_tools()
        except Exception:
            yield emitter.make(
                "error",
                {
                    "code": "MCP_UNAVAILABLE",
                    "message": "Unable to reach commerce tools right now.",
                    "retryable": True,
                },
            )
            return

        spec_map = {s.name: s for s in specs}
        valid, err_msg, clean_args = validate_tool_call_args(tool_name, args, spec_map)
        if not valid:
            yield emitter.make(
                "error",
                {
                    "code": "VALIDATION_ERROR",
                    "message": err_msg or "Invalid action arguments.",
                    "retryable": False,
                },
            )
            return

        tool_call_id = f"ui_{uuid.uuid4().hex[:8]}"
        yield emitter.make(
            "tool_start",
            {
                "tool_call_id": tool_call_id,
                "name": tool_name,
                "args": sanitize_tool_args_for_trace(clean_args),
            },
        )
        res = await self.mcp_client.call_tool(tool_name, clean_args)
        async for ev in self._emit_tool_outcome(
            emitter=emitter, conv=conv, tool_call_id=tool_call_id, result=res
        ):
            yield ev
        if not res.ok:
            yield emitter.make(
                "error",
                {
                    "code": res.code or "TOOL_ERROR",
                    "message": res.message or "Action could not be completed.",
                    "retryable": res.protocol_error,
                },
            )
        elif tool_name == "preview_order":
            msg = _build_preview_summary_text(res.data, stage2=False)
            append_message(conv, "assistant", msg)
            yield emitter.make("text_delta", {"delta": msg})
