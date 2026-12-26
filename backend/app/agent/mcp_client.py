"""Official MCP Python SDK Streamable HTTP client wrapper (PRD §4.2)."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

ALLOWED_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    }
)

READ_ONLY_TOOLS: frozenset[str] = frozenset(
    {
        "search_restaurants",
        "get_menu",
        "view_cart",
        "track_order",
    }
)

WRITE_TOOLS: frozenset[str] = ALLOWED_TOOL_NAMES - READ_ONLY_TOOLS

# Forbidden override keys that must never be sent to MCP tools even if model asks.
FORBIDDEN_ARG_KEYS: frozenset[str] = frozenset(
    {
        "user_id",
        "owner_id",
        "price",
        "unit_price",
        "total",
        "total_amount",
        "approved",
        "override_approval",
        "skip_confirmation",
        "force",
        "is_admin",
        "bypass_policy",
        "token",
        "bearer",
        "authorization",
    }
)


@dataclass(frozen=True)
class MCPToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass
class MCPToolResult:
    tool_name: str
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    code: str | None = None
    message: str | None = None
    alternatives: list[dict[str, Any]] = field(default_factory=list)
    duration_ms: int = 0
    protocol_error: bool = False


class MCPClientProtocol(Protocol):
    """Interface implemented by live HTTP MCP client and test fakes."""

    async def list_tools(self) -> list[MCPToolSpec]: ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> MCPToolResult: ...

    async def aclose(self) -> None: ...


def mcp_schema_to_groq_tool(spec: MCPToolSpec) -> dict[str, Any]:
    """Convert an MCP tool JSON schema into a Groq function-calling tool definition."""
    schema = dict(spec.input_schema or {})
    if schema.get("type") != "object":
        schema = {"type": "object", "properties": {}}
    schema.setdefault("properties", {})
    # Never advertise forbidden properties even if something unexpected appeared.
    props = {
        k: v
        for k, v in (schema.get("properties") or {}).items()
        if str(k).lower() not in FORBIDDEN_ARG_KEYS
    }
    schema["properties"] = props
    if "required" in schema and isinstance(schema["required"], list):
        schema["required"] = [
            r for r in schema["required"] if str(r).lower() not in FORBIDDEN_ARG_KEYS
        ]
    return {
        "type": "function",
        "function": {
            "name": spec.name,
            "description": (spec.description or f"Invoke {spec.name}").strip()[:512],
            "parameters": schema,
        },
    }


def _type_matches(value: Any, expected: Any) -> bool:
    if expected is None:
        return True
    if isinstance(expected, list):
        return any(_type_matches(value, t) for t in expected)
    if expected == "null":
        return value is None
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def _resolve_schema_branch(prop_schema: dict[str, Any], root_schema: dict[str, Any]) -> dict[str, Any]:
    if "$ref" in prop_schema and isinstance(prop_schema["$ref"], str):
        ref = prop_schema["$ref"]
        if ref.startswith("#/$defs/"):
            target = (root_schema.get("$defs") or {}).get(ref.split("/")[-1])
            if isinstance(target, dict):
                return target
        if ref.startswith("#/definitions/"):
            target = (root_schema.get("definitions") or {}).get(ref.split("/")[-1])
            if isinstance(target, dict):
                return target
    return prop_schema


def _matches_any_of(value: Any, branches: list[dict[str, Any]], root_schema: dict[str, Any]) -> bool:
    for branch in branches:
        resolved = _resolve_schema_branch(branch, root_schema)
        if "type" in resolved and _type_matches(value, resolved["type"]):
            if "enum" in resolved and value not in resolved["enum"]:
                continue
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if "minimum" in resolved and value < resolved["minimum"]:
                    continue
                if "exclusiveMinimum" in resolved and value <= resolved["exclusiveMinimum"]:
                    continue
                if "maximum" in resolved and value > resolved["maximum"]:
                    continue
                if "exclusiveMaximum" in resolved and value >= resolved["exclusiveMaximum"]:
                    continue
            return True
        if "enum" in resolved and value in resolved["enum"]:
            return True
        if "anyOf" in resolved and _matches_any_of(value, resolved["anyOf"], root_schema):
            return True
    return False


def validate_tool_call_args(
    name: str,
    arguments: Any,
    tool_specs: dict[str, MCPToolSpec],
) -> tuple[bool, str | None, dict[str, Any]]:
    """Validate tool name and arguments against discovered MCP schemas BEFORE invoking."""
    if name not in ALLOWED_TOOL_NAMES or name not in tool_specs:
        return False, f"Unknown or disallowed tool: {name}", {}

    if arguments is None:
        args: dict[str, Any] = {}
    elif isinstance(arguments, dict):
        args = dict(arguments)
    else:
        return False, "Tool arguments must be a JSON object.", {}

    forbidden_found = [k for k in args if str(k).lower() in FORBIDDEN_ARG_KEYS]
    if forbidden_found:
        return (
            False,
            f"Forbidden argument(s) rejected: {', '.join(sorted(forbidden_found))}",
            {},
        )

    spec = tool_specs[name]
    schema = spec.input_schema or {}
    props = schema.get("properties") or {}
    required = schema.get("required") or []

    for req_key in required:
        if req_key not in args or args[req_key] is None:
            return False, f"Missing required argument '{req_key}' for {name}.", {}

    if schema.get("additionalProperties") is False:
        unknown = [k for k in args if k not in props]
        if unknown:
            return False, f"Unexpected argument(s) for {name}: {', '.join(sorted(unknown))}", {}

    for k, v in args.items():
        if k not in props:
            continue
        p_schema = _resolve_schema_branch(props[k], schema)
        if v is None:
            # Allow null only if schema accepts null via type or anyOf
            if p_schema.get("type") == "null":
                continue
            if "anyOf" in p_schema and _matches_any_of(None, p_schema["anyOf"], schema):
                continue
            if isinstance(p_schema.get("type"), list) and "null" in p_schema["type"]:
                continue
            return False, f"Argument '{k}' cannot be null for {name}.", {}

        if "anyOf" in p_schema:
            if not _matches_any_of(v, p_schema["anyOf"], schema):
                return False, f"Argument '{k}' has invalid type/value for {name}.", {}
            continue

        if "type" in p_schema and not _type_matches(v, p_schema["type"]):
            return False, f"Argument '{k}' must be of type {p_schema['type']} for {name}.", {}

        if "enum" in p_schema and v not in p_schema["enum"]:
            return False, f"Argument '{k}' must be one of {p_schema['enum']} for {name}.", {}

        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if "minimum" in p_schema and v < p_schema["minimum"]:
                return False, f"Argument '{k}' must be >= {p_schema['minimum']}.", {}
            if "exclusiveMinimum" in p_schema and v <= p_schema["exclusiveMinimum"]:
                return False, f"Argument '{k}' must be > {p_schema['exclusiveMinimum']}.", {}
            if "maximum" in p_schema and v > p_schema["maximum"]:
                return False, f"Argument '{k}' must be <= {p_schema['maximum']}.", {}
            if "exclusiveMaximum" in p_schema and v >= p_schema["exclusiveMaximum"]:
                return False, f"Argument '{k}' must be < {p_schema['exclusiveMaximum']}.", {}

    # Extra domain guardrails for add_to_cart quantities before hitting network
    if name == "add_to_cart" and "quantity" in args and args["quantity"] is not None:
        qty = args["quantity"]
        if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
            return False, "Quantity must be a positive integer.", {}

    return True, None, args


def _parse_mcp_call_result(tool_name: str, raw_result: Any, duration_ms: int) -> MCPToolResult:
    """Normalize official MCP CallToolResult into MCPToolResult."""
    is_error = bool(getattr(raw_result, "isError", False))
    structured = getattr(raw_result, "structuredContent", None)
    data: dict[str, Any] = {}

    if isinstance(structured, dict):
        # FastMCP may wrap primitive/dict outputs in {"result": ...}
        if set(structured.keys()) == {"result"} and isinstance(structured["result"], dict):
            data = dict(structured["result"])
        else:
            data = dict(structured)
    else:
        for block in getattr(raw_result, "content", None) or []:
            text = getattr(block, "text", None)
            if not isinstance(text, str):
                continue
            try:
                loaded = json.loads(text)
                if isinstance(loaded, dict):
                    data = loaded
                    break
            except json.JSONDecodeError:
                if not data:
                    data = {"summary": text}

    # Distinguish typed commerce failure payload vs success
    ok_flag = data.get("ok")
    if is_error or ok_flag is False or (
        isinstance(data.get("error"), dict) and "code" in data["error"]
    ):
        err_obj = data.get("error") if isinstance(data.get("error"), dict) else data
        code = str(err_obj.get("code") or "TOOL_ERROR")
        message = str(err_obj.get("message") or data.get("message") or "Tool request rejected.")
        alternatives = err_obj.get("alternatives") or data.get("alternatives") or []
        return MCPToolResult(
            tool_name=tool_name,
            ok=False,
            data=data,
            code=code,
            message=message,
            alternatives=list(alternatives) if isinstance(alternatives, list) else [],
            duration_ms=duration_ms,
        )

    # Also support bare {"code": ..., "message": ...} failure shapes from commerce tools
    if (
        isinstance(data.get("code"), str)
        and data["code"] in {
            "DIET_CONFLICT",
            "ALLERGEN_CONFLICT",
            "CLOSED",
            "BUDGET_EXCEEDED",
            "STALE_CART",
            "INVALID_CONFIRMATION",
            "SECOND_CONFIRMATION_REQUIRED",
            "NOT_FOUND",
            "NOT_CANCELLABLE",
            "RESTAURANT_CONFLICT",
            "VALIDATION_ERROR",
        }
    ):
        return MCPToolResult(
            tool_name=tool_name,
            ok=False,
            data=data,
            code=data["code"],
            message=str(data.get("message") or data["code"]),
            alternatives=list(data.get("alternatives") or []),
            duration_ms=duration_ms,
        )

    return MCPToolResult(
        tool_name=tool_name,
        ok=True,
        data=data,
        duration_ms=duration_ms,
    )


class StreamableHTTPMCPClient:
    """Official MCP SDK Streamable HTTP client authenticated with a user's scoped JWT."""

    def __init__(
        self,
        *,
        mcp_url: str,
        bearer_token: str,
        timeout_seconds: float = 15.0,
    ) -> None:
        self.mcp_url = mcp_url
        self._bearer_token = bearer_token
        self.timeout_seconds = timeout_seconds
        self._cached_tools: list[MCPToolSpec] | None = None

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._bearer_token}"}

    async def _with_session(self, fn: Any) -> Any:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        async with streamablehttp_client(
            url=self.mcp_url,
            headers=self._headers(),
            timeout=self.timeout_seconds,
        ) as (read_stream, write_stream, _get_session_id):
            async with ClientSession(read_stream, write_stream) as session:
                await asyncio.wait_for(session.initialize(), timeout=self.timeout_seconds)
                return await asyncio.wait_for(fn(session), timeout=self.timeout_seconds)

    async def list_tools(self) -> list[MCPToolSpec]:
        if self._cached_tools is not None:
            return self._cached_tools

        async def _op(session: Any) -> list[MCPToolSpec]:
            result = await session.list_tools()
            specs: list[MCPToolSpec] = []
            for tool in getattr(result, "tools", None) or []:
                name = str(getattr(tool, "name", ""))
                if name not in ALLOWED_TOOL_NAMES:
                    continue
                schema = getattr(tool, "inputSchema", None) or {}
                specs.append(
                    MCPToolSpec(
                        name=name,
                        description=str(getattr(tool, "description", "") or ""),
                        input_schema=dict(schema) if isinstance(schema, dict) else {},
                    )
                )
            return specs

        self._cached_tools = await self._with_session(_op)
        return self._cached_tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> MCPToolResult:
        started = time.monotonic()
        try:
            async def _op(session: Any) -> Any:
                return await session.call_tool(name, arguments or {})

            raw_result = await self._with_session(_op)
            duration_ms = int((time.monotonic() - started) * 1000)
            return _parse_mcp_call_result(name, raw_result, duration_ms)
        except (TimeoutError, asyncio.TimeoutError):
            duration_ms = int((time.monotonic() - started) * 1000)
            return MCPToolResult(
                tool_name=name,
                ok=False,
                code="MCP_TIMEOUT",
                message="The commerce service timed out. Please refresh your cart and retry.",
                duration_ms=duration_ms,
                protocol_error=True,
            )
        except Exception:
            duration_ms = int((time.monotonic() - started) * 1000)
            return MCPToolResult(
                tool_name=name,
                ok=False,
                code="MCP_ERROR",
                message="Unable to complete the commerce request right now.",
                duration_ms=duration_ms,
                protocol_error=True,
            )

    async def aclose(self) -> None:
        return None
