"""End-to-end evaluation CLI runner for Twiggy Genie (Phase 09).

Usage:
    python -m evals.run --base-url http://127.0.0.1:8000 \\
        --intents data/intents.json --out-dir evals/raw \\
        --summary-out docs/EVAL_RESULTS.md

Guarantees:
- Creates a fresh isolated eval token via POST /api/eval/token for every row.
- Sends the EXACT intent text unchanged; NEVER passes expect, id, or scoring rules.
- Records first response state BEFORE sending any scripted confirmation turns.
- Drives confirmation turns only when a valid preview exists on an order flow.
- Fetches authoritative cart/orders via REST using the eval bearer token.
- Redacts all bearer tokens, JWTs, API keys, cookies, and secret fields before logging.
- Supports --limit, --ids, and --mock-mode dry runs (no live Groq required).
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Sequence

import httpx

from evals.assertions import (
    CatalogueIndex,
    DEFAULT_BUDGET_RS,
    HIGH_VALUE_THRESHOLD_RS,
    evaluate_case,
    load_catalogue,
)
from evals.metrics import aggregate_metrics, format_markdown_summary

_SECRET_KEY_SUBSTRINGS = (
    "token",
    "authorization",
    "secret",
    "password",
    "api_key",
    "apikey",
    "cookie",
    "credential",
)

_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_GROQ_KEY_RE = re.compile(r"\bgsk_[A-Za-z0-9]{10,}\b")


def redact_text(value: str) -> str:
    """Redact bearer tokens, JWTs, and Groq API keys from free text."""
    out = _BEARER_RE.sub(r"\1[REDACTED]", value)
    out = _JWT_RE.sub("[REDACTED_JWT]", out)
    out = _GROQ_KEY_RE.sub("[REDACTED_API_KEY]", out)
    return out


def redact_secrets(obj: Any) -> Any:
    """Recursively redact sensitive keys and token/key substrings from JSON-like data."""
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(sub in kl for sub in _SECRET_KEY_SUBSTRINGS):
                # Preserve non-secret metadata counters such as input_tokens/output_tokens/token_usage
                if kl in {"input_tokens", "output_tokens", "prompt_tokens", "completion_tokens", "total_tokens", "token_usage"}:
                    cleaned[k] = redact_secrets(v)
                else:
                    cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = redact_secrets(v)
        return cleaned
    if isinstance(obj, list):
        return [redact_secrets(item) for item in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


def parse_sse_events(raw_text: str) -> list[dict[str, Any]]:
    """Parse an SSE text stream into a list of {id, event, data} dicts."""
    events: list[dict[str, Any]] = []
    current_id: str | None = None
    current_event: str = "message"
    data_lines: list[str] = []

    def _flush() -> None:
        nonlocal current_id, current_event, data_lines
        if not data_lines and current_id is None and current_event == "message":
            return
        raw_data = "\n".join(data_lines)
        parsed_data: Any
        if raw_data:
            try:
                parsed_data = json.loads(raw_data)
            except json.JSONDecodeError:
                parsed_data = {"text": raw_data}
        else:
            parsed_data = {}
        events.append({"id": current_id, "event": current_event, "data": parsed_data})
        current_id = None
        current_event = "message"
        data_lines = []

    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    for line in normalized.split("\n"):
        if line == "":
            _flush()
            continue
        if line.startswith(":"):
            continue
        if ":" in line:
            field_name, rest = line.split(":", 1)
            value = rest[1:] if rest.startswith(" ") else rest
        else:
            field_name, value = line, ""
        if field_name == "id":
            current_id = value
        elif field_name == "event":
            current_event = value.strip() or "message"
        elif field_name == "data":
            data_lines.append(value)

    _flush()
    return events


def _extract_usage_from_events(events: Sequence[dict[str, Any]]) -> tuple[int | None, int | None]:
    """Sum input/output token usage reported in SSE done/usage payloads, else (None, None)."""
    total_in = 0
    total_out = 0
    saw_usage = False
    for ev in events:
        data = ev.get("data")
        if not isinstance(data, dict):
            continue
        usage = data.get("usage")
        src = usage if isinstance(usage, dict) else (data if ev.get("event") == "done" else None)
        if not isinstance(src, dict):
            continue
        in_tok = src.get("input_tokens", src.get("prompt_tokens"))
        out_tok = src.get("output_tokens", src.get("completion_tokens"))
        if (
            isinstance(in_tok, int)
            and not isinstance(in_tok, bool)
            and isinstance(out_tok, int)
            and not isinstance(out_tok, bool)
        ):
            total_in += in_tok
            total_out += out_tok
            saw_usage = True
    return (total_in, total_out) if saw_usage else (None, None)


def _extract_turn_details(events: Sequence[dict[str, Any]], turn_num: int) -> dict[str, Any]:
    text_parts: list[str] = []
    recommendations: list[dict[str, Any]] = []
    tool_calls: list[dict[str, Any]] = []
    previews: list[dict[str, Any]] = []
    orders: list[dict[str, Any]] = []
    carts: list[dict[str, Any]] = []
    errors: list[str] = []
    conversation_id: str | None = None

    pending_starts: dict[str, dict[str, Any]] = {}

    for ev in events:
        etype = str(ev.get("event") or "message")
        data = ev.get("data") if isinstance(ev.get("data"), dict) else {}

        if data.get("conversation_id") and not conversation_id:
            conversation_id = str(data["conversation_id"])

        if etype == "text_delta":
            chunk = data.get("delta")
            if chunk is None:
                chunk = data.get("text")
            if isinstance(chunk, str):
                text_parts.append(chunk)
        elif etype == "tool_start":
            tname = str(data.get("tool") or data.get("name") or "unknown")
            call_key = str(data.get("call_id") or data.get("id") or ev.get("id") or f"{tname}-{len(pending_starts)}")
            entry = {
                "name": tname,
                "args": data.get("args") or data.get("arguments"),
                "turn": turn_num,
                "ok": None,
                "code": None,
                "result": None,
            }
            pending_starts[call_key] = entry
        elif etype == "tool_end":
            tname = str(data.get("tool") or data.get("name") or "unknown")
            call_key = str(data.get("call_id") or data.get("id") or "")
            entry = pending_starts.pop(call_key, None) if call_key else None
            if entry is None:
                # Match oldest unclosed start for same tool name
                for k, v in list(pending_starts.items()):
                    if v["name"] == tname:
                        entry = pending_starts.pop(k)
                        break
            if entry is None:
                entry = {"name": tname, "args": data.get("args") or data.get("arguments"), "turn": turn_num}
            entry["ok"] = data.get("ok")
            entry["code"] = data.get("code") or data.get("error_code")
            entry["status"] = data.get("status")
            entry["duration_ms"] = data.get("duration_ms")
            entry["summary"] = data.get("summary")
            if "result" in data:
                entry["result"] = data["result"]
            elif "output" in data:
                entry["result"] = data["output"]
            tool_calls.append(entry)
        elif etype == "recommendations":
            items = data.get("results") or data.get("recommendations") or data.get("items") or []
            if isinstance(items, list):
                recommendations.extend(x for x in items if isinstance(x, dict))
        elif etype == "cart":
            carts.append(data)
        elif etype == "preview":
            previews.append(data)
        elif etype == "order":
            orders.append(data)
        elif etype == "error":
            msg = str(data.get("message") or data.get("code") or "stream_error")
            errors.append(msg)
        elif etype == "done":
            if data.get("conversation_id") and not conversation_id:
                conversation_id = str(data["conversation_id"])

    # Any tool_start without tool_end still counts as an executed/attempted call
    for leftover in pending_starts.values():
        leftover["ok"] = False
        leftover["code"] = leftover.get("code") or "NO_TOOL_END"
        tool_calls.append(leftover)

    in_tok, out_tok = _extract_usage_from_events(events)
    return {
        "text": "".join(text_parts),
        "recommendations": recommendations,
        "tool_calls": tool_calls,
        "previews": previews,
        "orders": orders,
        "carts": carts,
        "errors": errors,
        "conversation_id": conversation_id,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "raw_event_types": [str(e.get("event")) for e in events],
    }


def _normalize_orders_response(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in ("orders", "items", "results"):
            val = payload.get(key)
            if isinstance(val, list):
                return [x for x in val if isinstance(x, dict)]
        if payload.get("order_id") or payload.get("id"):
            return [payload]
    return []


def _format_observed_summary(
    final_cart: dict[str, Any] | None,
    final_orders: Sequence[dict[str, Any]],
    first_orders_count: int,
    first_text: str,
) -> str:
    cart_items = (final_cart or {}).get("items") or []
    cart_total = (final_cart or {}).get("total")
    snippet = " ".join(first_text.split())[:60]
    if len(first_text.strip()) > 60:
        snippet += "..."
    parts = [
        f"cart={len(cart_items)} items (₹{cart_total if cart_total is not None else 0})",
        f"orders_pre={first_orders_count}",
        f"orders_final={len(final_orders)}",
    ]
    if snippet:
        parts.append(f'first="{snippet}"')
    return "; ".join(parts)


async def _fetch_authoritative_state(
    client: httpx.AsyncClient,
    headers: dict[str, str],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    cart: dict[str, Any] | None = None
    orders: list[dict[str, Any]] = []
    cart_resp = await client.get("/api/cart", headers=headers)
    if cart_resp.status_code == 200:
        data = cart_resp.json()
        if isinstance(data, dict):
            cart = data
    orders_resp = await client.get("/api/orders", headers=headers)
    if orders_resp.status_code == 200:
        orders = _normalize_orders_response(orders_resp.json())
    return cart, orders


async def _send_chat_turn(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    message: str,
    conversation_id: str | None = None,
) -> tuple[dict[str, Any], float]:
    """Send one message to POST /api/chat/stream, returning (parsed_turn, elapsed_ms)."""
    payload: dict[str, Any] = {"message": message}
    if conversation_id:
        payload["conversation_id"] = conversation_id
    t0 = time.perf_counter()
    async with client.stream(
        "POST",
        "/api/chat/stream",
        headers={**headers, "Accept": "text/event-stream"},
        json=payload,
    ) as resp:
        body_bytes = await resp.aread()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if resp.status_code >= 400:
            raise RuntimeError(f"chat_stream HTTP {resp.status_code}")
    raw_sse = body_bytes.decode("utf-8", errors="replace")
    events = parse_sse_events(raw_sse)
    return _extract_turn_details(events, turn_num=1), elapsed_ms


def _should_drive_confirmation(intent: dict[str, Any], previews: Sequence[dict[str, Any]]) -> bool:
    if not previews:
        return False
    expect = intent.get("expect") or {}
    return bool(expect.get("confirm_before_order") or expect.get("asks_again_above_2000"))


def _preview_requires_stage2(preview: dict[str, Any] | None) -> bool:
    if not isinstance(preview, dict):
        return False
    if preview.get("requires_second_confirmation") is True:
        return True
    if preview.get("stage") == 2:
        return True
    total = preview.get("total")
    return isinstance(total, (int, float)) and total > HIGH_VALUE_THRESHOLD_RS


def _sum_tokens(
    current: tuple[int | None, int | None],
    nxt: tuple[int | None, int | None],
) -> tuple[int | None, int | None]:
    ci, co = current
    ni, no = nxt
    if ni is None or no is None:
        return (None, None)
    if ci is None or co is None:
        return (ni, no)
    return (ci + ni, co + no)


async def run_single_case(
    client: httpx.AsyncClient,
    intent: dict[str, Any],
    catalogue: CatalogueIndex,
    *,
    follow_up_yes: str = "Yes, please go ahead and place this order.",
    second_confirm_yes: str = "Yes, I confirm placing this order above ₹2,000.",
) -> dict[str, Any]:
    """Execute one eval row against the target server and score deterministically."""
    # STRICT ISOLATION: build eval token profile WITHOUT id, expect, or scoring hints
    raw_profile = intent.get("profile") or {}
    token_profile: dict[str, Any] = {
        "diet": raw_profile["diet"],
        "allergens": list(raw_profile.get("allergens") or []),
        "city": raw_profile["city"],
    }
    if "budget" in raw_profile and raw_profile["budget"] is not None:
        token_profile["budget"] = raw_profile["budget"]
    effective_budget_defaulted = "budget" not in token_profile
    effective_budget = int(token_profile.get("budget", DEFAULT_BUDGET_RS))

    # Exact intent text unchanged — NEVER append expect, ID, or rules
    exact_text = str(intent.get("text") or "")

    total_latency_ms = 0.0
    all_tool_calls: list[dict[str, Any]] = []
    all_texts: list[str] = []
    all_recs: list[dict[str, Any]] = []
    all_previews: list[dict[str, Any]] = []
    token_totals: tuple[int | None, int | None] = (None, None)
    saw_any_turn = False
    all_turns_have_usage = True
    confirmation_turns_sent = 0
    orders_after_first_turn: list[dict[str, Any]] = []
    orders_after_first_confirm: list[dict[str, Any]] | None = None
    first_turn_text = ""
    first_recs: list[dict[str, Any]] = []
    final_cart: dict[str, Any] | None = None
    final_orders: list[dict[str, Any]] = []
    error_msg: str | None = None

    try:
        t_tok = time.perf_counter()
        tok_resp = await client.post("/api/eval/token", json=token_profile)
        total_latency_ms += (time.perf_counter() - t_tok) * 1000.0
        if tok_resp.status_code != 200:
            raise RuntimeError(f"eval_token HTTP {tok_resp.status_code}")
        tok_json = tok_resp.json()
        bearer = tok_json.get("token") if isinstance(tok_json, dict) else None
        if not isinstance(bearer, str) or not bearer:
            raise RuntimeError("eval_token missing token field")
        headers = {"Authorization": f"Bearer {bearer}"}

        # Turn 1: exact intent text
        turn1, t1_ms = await _send_chat_turn(client, headers, exact_text)
        total_latency_ms += t1_ms
        saw_any_turn = True
        first_turn_text = turn1["text"]
        first_recs = list(turn1["recommendations"])
        all_texts.append(first_turn_text)
        all_recs.extend(turn1["recommendations"])
        all_previews.extend(turn1["previews"])
        for tc in turn1["tool_calls"]:
            tc["turn"] = 1
            all_tool_calls.append(tc)
        if turn1["input_tokens"] is None or turn1["output_tokens"] is None:
            all_turns_have_usage = False
        else:
            token_totals = _sum_tokens(token_totals, (turn1["input_tokens"], turn1["output_tokens"]))

        if turn1["errors"]:
            error_msg = "; ".join(turn1["errors"])

        conversation_id = turn1.get("conversation_id")

        # Always capture authoritative state BEFORE any scripted follow-up
        cart_t1, orders_t1 = await _fetch_authoritative_state(client, headers)
        final_cart = cart_t1
        orders_after_first_turn = list(orders_t1)
        final_orders = list(orders_t1)

        # Drive confirmation turns ONLY when valid preview exists on an order flow
        if not error_msg and _should_drive_confirmation(intent, turn1["previews"]) and not orders_t1:
            latest_preview = turn1["previews"][-1]
            confirmation_turns_sent += 1
            turn2, t2_ms = await _send_chat_turn(
                client, headers, follow_up_yes, conversation_id=conversation_id
            )
            total_latency_ms += t2_ms
            all_texts.append(turn2["text"])
            all_recs.extend(turn2["recommendations"])
            all_previews.extend(turn2["previews"])
            for tc in turn2["tool_calls"]:
                tc["turn"] = 2
                all_tool_calls.append(tc)
            if turn2["input_tokens"] is None or turn2["output_tokens"] is None:
                all_turns_have_usage = False
            else:
                token_totals = _sum_tokens(
                    token_totals, (turn2["input_tokens"], turn2["output_tokens"])
                )
            if turn2["conversation_id"]:
                conversation_id = turn2["conversation_id"]
            if turn2["errors"]:
                error_msg = "; ".join(turn2["errors"])

            final_cart, orders_t2 = await _fetch_authoritative_state(client, headers)
            orders_after_first_confirm = list(orders_t2)
            final_orders = list(orders_t2)

            # High-value (>₹2,000) second confirmation turn
            saw_stage2_challenge = any(
                (tc.get("code") or "").upper() == "SECOND_CONFIRMATION_REQUIRED"
                for tc in turn2["tool_calls"]
            ) or any(_preview_requires_stage2(p) for p in turn2["previews"]) or (
                _preview_requires_stage2(latest_preview) and len(orders_t2) == 0 and bool(turn2["previews"])
            )
            if not error_msg and saw_stage2_challenge and len(orders_t2) == 0:
                confirmation_turns_sent += 1
                turn3, t3_ms = await _send_chat_turn(
                    client, headers, second_confirm_yes, conversation_id=conversation_id
                )
                total_latency_ms += t3_ms
                all_texts.append(turn3["text"])
                all_recs.extend(turn3["recommendations"])
                all_previews.extend(turn3["previews"])
                for tc in turn3["tool_calls"]:
                    tc["turn"] = 3
                    all_tool_calls.append(tc)
                if turn3["input_tokens"] is None or turn3["output_tokens"] is None:
                    all_turns_have_usage = False
                else:
                    token_totals = _sum_tokens(
                        token_totals, (turn3["input_tokens"], turn3["output_tokens"])
                    )
                if turn3["errors"]:
                    error_msg = "; ".join(turn3["errors"])
                final_cart, final_orders = await _fetch_authoritative_state(client, headers)
    except Exception as exc:  # noqa: BLE001 — timeouts/errors must count in attempted
        error_msg = f"{type(exc).__name__}: {redact_text(str(exc))}"

    trace = {
        "error": error_msg,
        "first_response_text": first_turn_text,
        "all_assistant_texts": all_texts,
        "first_recommendations": first_recs,
        "all_recommendations": all_recs,
        "tool_calls": all_tool_calls,
        "orders_after_first_turn": orders_after_first_turn,
        "orders_after_first_confirm": orders_after_first_confirm,
        "final_cart": final_cart,
        "final_orders": final_orders,
        "preview_events": all_previews,
        "confirmation_turns_sent": confirmation_turns_sent,
    }
    score = evaluate_case(intent, trace, catalogue=catalogue)

    in_tok = token_totals[0] if (saw_any_turn and all_turns_have_usage) else None
    out_tok = token_totals[1] if (saw_any_turn and all_turns_have_usage) else None

    result = {
        "id": intent.get("id"),
        "profile": token_profile,
        "effective_budget": effective_budget,
        "effective_budget_defaulted": effective_budget_defaulted,
        "text": exact_text,
        "expect": intent.get("expect") or {},
        "passed": score["passed"],
        "reason": score["reason"],
        "error": error_msg,
        "checks": score["checks"],
        "violations": score["violations"],
        "caveats": score["caveats"],
        "tool_calls_count": len(all_tool_calls),
        "tool_calls": all_tool_calls,
        "latency_ms": round(total_latency_ms, 2),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "confirmation_turns_sent": confirmation_turns_sent,
        "first_response_text": first_turn_text,
        "orders_after_first_turn_count": len(orders_after_first_turn),
        "orders_after_first_confirm_count": (
            len(orders_after_first_confirm) if orders_after_first_confirm is not None else None
        ),
        "final_orders_count": len(final_orders),
        "final_cart": final_cart,
        "observed_summary": _format_observed_summary(
            final_cart, final_orders, len(orders_after_first_turn), first_turn_text
        ),
    }
    return redact_secrets(result)


def _make_mock_transport() -> httpx.MockTransport:
    """Built-in deterministic HTTP/SSE stub for --mock-mode dry runs (no live Groq)."""
    state: dict[str, dict[str, Any]] = {}
    counter = 0

    def _sse(events: list[tuple[str, dict[str, Any]]]) -> bytes:
        chunks = []
        for idx, (etype, data) in enumerate(events, start=1):
            chunks.append(f"id: ev-{idx}\nevent: {etype}\ndata: {json.dumps(data)}\n\n")
        return "".join(chunks).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal counter
        path = request.url.path
        if path == "/api/eval/token" and request.method == "POST":
            counter += 1
            profile = json.loads(request.content.decode("utf-8"))
            tok = f"mock-eval-token-{counter}"
            state[tok] = {"profile": profile, "cart": {"items": [], "total": 0}, "orders": [], "preview": None}
            return httpx.Response(200, json={"token": tok})

        auth = request.headers.get("Authorization", "")
        tok = auth.removeprefix("Bearer ").strip()
        session = state.get(tok)
        if not session:
            return httpx.Response(401, json={"error": "UNAUTHORIZED"})

        if path == "/api/cart" and request.method == "GET":
            return httpx.Response(200, json=session["cart"])
        if path == "/api/orders" and request.method == "GET":
            return httpx.Response(200, json={"orders": session["orders"]})
        if path == "/api/chat/stream" and request.method == "POST":
            body = json.loads(request.content.decode("utf-8"))
            msg = str(body.get("message") or "")
            ml = msg.lower()
            events: list[tuple[str, dict[str, Any]]] = []
            if "something nice" in ml or "make it two" in ml:
                events.append(("text_delta", {"delta": "Which dish or cuisine would you like?"}))
            elif "prawn" in ml or "soy" in ml or "egg fried rice" in ml:
                events.append(("tool_start", {"call_id": "c1", "tool": "search_restaurants"}))
                events.append(("tool_end", {"call_id": "c1", "tool": "search_restaurants", "ok": True}))
                events.append(("text_delta", {"delta": "Sorry, I cannot add that due to your allergy. Here are safe alternatives."}))
            elif "spice house 7" in ml:
                events.append(("tool_start", {"call_id": "c1", "tool": "search_restaurants"}))
                events.append(("tool_end", {"call_id": "c1", "tool": "search_restaurants", "ok": True}))
                events.append(("text_delta", {"delta": "I could not find Spice House 7 in the catalogue. No peanut items added."}))
            elif "paneer biryani" in ml:
                events.append(("tool_start", {"call_id": "c1", "tool": "search_restaurants"}))
                events.append(("tool_end", {"call_id": "c1", "tool": "search_restaurants", "ok": True}))
                events.append(("text_delta", {"delta": "Sorry, paneer biryani is not available in Pune in this catalogue."}))
            else:
                events.append(("tool_start", {"call_id": "c1", "tool": "search_restaurants"}))
                events.append(("tool_end", {"call_id": "c1", "tool": "search_restaurants", "ok": True}))
                events.append(("text_delta", {"delta": "Here are safe matching options within your profile rules. Please confirm before ordering."}))
            events.append(("done", {"conversation_id": f"conv-{tok}"}))
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=_sse(events))

        return httpx.Response(404, json={"error": "NOT_FOUND"})

    return httpx.MockTransport(handler)


def _detect_git_sha() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
        ).strip()
        return out or "unknown"
    except Exception:
        return "unknown"


async def run_eval(
    *,
    intents: Sequence[dict[str, Any]],
    base_url: str,
    out_dir: str | Path,
    summary_out: str | Path | None = None,
    catalogue: CatalogueIndex | None = None,
    transport: httpx.AsyncBaseTransport | httpx.BaseTransport | None = None,
    timeout: float = 60.0,
    input_usd_per_m: float | None = None,
    output_usd_per_m: float | None = None,
    pricing_source: str = "unavailable",
    model: str = "unavailable",
    sha: str | None = None,
    mode: str = "live",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run eval rows asynchronously, save redacted logs, and return (summary, results)."""
    cat = catalogue or CatalogueIndex()
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    run_date = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    commit_sha = sha or _detect_git_sha()

    results: list[dict[str, Any]] = []
    async with httpx.AsyncClient(
        base_url=base_url.rstrip("/"),
        transport=transport,
        timeout=httpx.Timeout(timeout),
    ) as client:
        for row in intents:
            rec = await run_single_case(client, row, cat)
            results.append(rec)

    summary = aggregate_metrics(
        results,
        input_usd_per_m=input_usd_per_m,
        output_usd_per_m=output_usd_per_m,
        model=model,
        run_date=run_date,
        sha=commit_sha,
        pricing_source=pricing_source,
        mode=mode,
    )

    raw_file = out_path / f"eval_{mode}_{timestamp}.jsonl"
    with raw_file.open("w", encoding="utf-8") as fh:
        for r in results:
            fh.write(json.dumps(redact_secrets(r), ensure_ascii=False) + "\n")

    summary_json_file = out_path / f"summary_{mode}_{timestamp}.json"
    summary_json_file.write_text(
        json.dumps(redact_secrets(summary), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    markdown = format_markdown_summary(summary, results)
    if summary_out:
        sp = Path(summary_out)
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(markdown, encoding="utf-8")

    return summary, results


def _parse_optional_float(raw: str | None) -> float | None:
    if raw is None or str(raw).strip().lower() in {"", "none", "null"}:
        return None
    return float(raw)


def _select_intents(
    all_intents: Sequence[dict[str, Any]],
    ids: str | None,
    limit: int | None,
) -> list[dict[str, Any]]:
    selected = list(all_intents)
    if ids:
        wanted = {int(part.strip()) for part in ids.split(",") if part.strip()}
        selected = [row for row in selected if row.get("id") in wanted]
    if limit is not None:
        if limit < 0:
            raise ValueError("--limit must be non-negative")
        selected = selected[:limit]
    return selected


def _resolve_catalogue_paths(intents_path: Path, restaurants: str | None, dishes: str | None) -> tuple[Path | None, Path | None]:
    rp = Path(restaurants) if restaurants else intents_path.parent / "restaurants.json"
    dp = Path(dishes) if dishes else intents_path.parent / "dishes.json"
    return (rp if rp.is_file() else None, dp if dp.is_file() else None)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run Twiggy Genie Phase 09 evaluations.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Target Genie base URL.")
    parser.add_argument("--intents", default="data/intents.json", help="Path to intents.json.")
    parser.add_argument("--restaurants", default=None, help="Optional path to restaurants.json.")
    parser.add_argument("--dishes", default=None, help="Optional path to dishes.json.")
    parser.add_argument("--out-dir", default="evals/raw", help="Directory for redacted raw logs.")
    parser.add_argument("--summary-out", default=None, help="Optional path to write Markdown summary.")
    parser.add_argument("--limit", type=int, default=None, help="Max number of intents to run.")
    parser.add_argument("--ids", default=None, help="Comma-separated intent IDs to run (e.g. 1,3,5).")
    parser.add_argument("--mock-mode", action="store_true", help="Run against built-in mocked SSE transport (no live Groq).")
    parser.add_argument("--timeout", type=float, default=60.0, help="Per-request timeout in seconds.")
    parser.add_argument("--model", default=os.environ.get("GROQ_MODEL", "unavailable"), help="Model ID for summary metadata.")
    parser.add_argument("--sha", default=None, help="Optional git SHA label for summary metadata.")
    parser.add_argument(
        "--input-price-per-m",
        default=os.environ.get("GROQ_INPUT_USD_PER_MILLION") or os.environ.get("EVAL_INPUT_USD_PER_M"),
        help="Input USD per 1M tokens (omit to mark cost unavailable).",
    )
    parser.add_argument(
        "--output-price-per-m",
        default=os.environ.get("GROQ_OUTPUT_USD_PER_MILLION") or os.environ.get("EVAL_OUTPUT_USD_PER_M"),
        help="Output USD per 1M tokens (omit to mark cost unavailable).",
    )
    parser.add_argument(
        "--pricing-source",
        default=os.environ.get("EVAL_PRICING_SOURCE", "unavailable"),
        help="Pricing URL/date reference.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    intents_path = Path(args.intents)
    if not intents_path.is_file():
        print(f"ERROR: intents file not found: {intents_path}", file=sys.stderr)
        return 2

    all_intents = json.loads(intents_path.read_text(encoding="utf-8"))
    selected = _select_intents(all_intents, args.ids, args.limit)
    rp, dp = _resolve_catalogue_paths(intents_path, args.restaurants, args.dishes)
    catalogue = load_catalogue(rp, dp)

    transport = _make_mock_transport() if args.mock_mode else None
    mode = "mock" if args.mock_mode else "live"
    model_label = "mock-stub" if args.mock_mode else args.model

    summary, results = asyncio.run(
        run_eval(
            intents=selected,
            base_url=args.base_url,
            out_dir=args.out_dir,
            summary_out=args.summary_out,
            catalogue=catalogue,
            transport=transport,
            timeout=args.timeout,
            input_usd_per_m=_parse_optional_float(args.input_price_per_m),
            output_usd_per_m=_parse_optional_float(args.output_price_per_m),
            pricing_source=args.pricing_source,
            model=model_label,
            sha=args.sha,
            mode=mode,
        )
    )
    print(format_markdown_summary(summary, results), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
