"""Async Groq wrapper with bounded read-only retries and exact token tracking."""

from __future__ import annotations

import asyncio
import json
import logging
import random
from dataclasses import dataclass, field
from typing import Any, Protocol

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    raw_arguments: str = ""
    parse_error: str | None = None


@dataclass(frozen=True)
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def __add__(self, other: "TokenUsage") -> "TokenUsage":
        return TokenUsage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            total_tokens=self.total_tokens + other.total_tokens,
        )


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: TokenUsage = field(default_factory=TokenUsage)
    model: str = ""
    finish_reason: str | None = None


class LLMProviderError(Exception):
    """Sanitized provider error safe to surface to orchestrator/UI."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.status_code = status_code


class LLMTimeoutError(LLMProviderError):
    def __init__(self, message: str = "Language model request timed out.") -> None:
        super().__init__("LLM_TIMEOUT", message, retryable=True)


class LLMClient(Protocol):
    """Mockable interface used by the orchestrator."""

    model: str

    async def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        retry_allowed: bool = True,
    ) -> LLMResponse: ...


def _extract_status_code(exc: BaseException) -> int | None:
    for attr in ("status_code", "status"):
        val = getattr(exc, attr, None)
        if isinstance(val, int):
            return val
    resp = getattr(exc, "response", None)
    if resp is not None:
        code = getattr(resp, "status_code", None)
        if isinstance(code, int):
            return code
    return None


def _extract_retry_after(exc: BaseException) -> float | None:
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None) if resp is not None else None
    if not headers:
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if not raw:
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return max(0.0, min(val, 2.0))


def _is_timeout_error(exc: BaseException) -> bool:
    name = type(exc).__name__.lower()
    return isinstance(exc, (TimeoutError, asyncio.TimeoutError)) or "timeout" in name


def _is_transient_error(exc: BaseException) -> bool:
    status = _extract_status_code(exc)
    if status is not None:
        if status == 429 or 500 <= status <= 599:
            return True
        if status == 400 and "tool_use_failed" in str(exc).lower():
            return True
        return False
    if _is_timeout_error(exc):
        return True
    name = type(exc).__name__.lower()
    return any(tok in name for tok in ("ratelimit", "internalserver", "apiconnection", "serviceunavailable"))


def _parse_tool_calls(raw_calls: Any) -> list[ToolCall]:
    parsed: list[ToolCall] = []
    for idx, call in enumerate(raw_calls or []):
        call_id = str(getattr(call, "id", None) or (call.get("id") if isinstance(call, dict) else f"call_{idx}"))
        fn = getattr(call, "function", None) or (call.get("function") if isinstance(call, dict) else None)
        if fn is None:
            continue
        name = str(getattr(fn, "name", None) or (fn.get("name") if isinstance(fn, dict) else "") or "")
        raw_args = getattr(fn, "arguments", None) if not isinstance(fn, dict) else fn.get("arguments")
        if raw_args is None:
            raw_args_str = "{}"
            args_dict: dict[str, Any] = {}
            parse_err: str | None = None
        elif isinstance(raw_args, dict):
            raw_args_str = json.dumps(raw_args)
            args_dict = dict(raw_args)
            parse_err = None
        else:
            raw_args_str = str(raw_args)
            try:
                loaded = json.loads(raw_args_str) if raw_args_str.strip() else {}
                if not isinstance(loaded, dict):
                    args_dict = {}
                    parse_err = "Tool arguments must be a JSON object."
                else:
                    args_dict = loaded
                    parse_err = None
            except json.JSONDecodeError as exc:
                args_dict = {}
                parse_err = f"Invalid JSON tool arguments: {exc.msg}"
        parsed.append(
            ToolCall(
                id=call_id,
                name=name,
                arguments=args_dict,
                raw_arguments=raw_args_str,
                parse_error=parse_err,
            )
        )
    return parsed


class GroqClient:
    """Wrapper around groq.AsyncGroq. Never receives bearer tokens or DB creds."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        temperature: float = 0.1,
        timeout_seconds: float = 25.0,
        max_retries: int = 2,
        base_backoff_seconds: float = 0.4,
        client: Any | None = None,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self.temperature = temperature
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.base_backoff_seconds = base_backoff_seconds
        self._client = client

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self._api_key:
            raise LLMProviderError(
                "LLM_NOT_CONFIGURED",
                "GROQ_API_KEY is not configured.",
                retryable=False,
            )
        if not self.model:
            raise LLMProviderError(
                "LLM_NOT_CONFIGURED",
                "GROQ_MODEL is not configured.",
                retryable=False,
            )
        from groq import AsyncGroq  # lazy import so tests work cleanly

        # Disable SDK's hidden retry loop so we control read-only retries explicitly.
        self._client = AsyncGroq(
            api_key=self._api_key,
            timeout=self.timeout_seconds,
            max_retries=0,
        )
        return self._client

    async def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        retry_allowed: bool = True,
    ) -> LLMResponse:
        client = self._get_client()
        attempts = 1 + (self.max_retries if retry_allowed else 0)
        last_exc: BaseException | None = None

        for attempt in range(attempts):
            try:
                kwargs: dict[str, Any] = {
                    "model": self.model,
                    "messages": messages,
                    "temperature": self.temperature,
                }
                if tools:
                    kwargs["tools"] = tools
                    kwargs["tool_choice"] = "auto"

                response = await asyncio.wait_for(
                    client.chat.completions.create(**kwargs),
                    timeout=self.timeout_seconds,
                )
                return self._normalize_response(response)
            except BaseException as exc:
                last_exc = exc
                status = _extract_status_code(exc)
                transient = _is_transient_error(exc)
                if not retry_allowed or not transient or attempt >= attempts - 1:
                    logger.warning(
                        "Groq call failed (model=%s, status=%s, retryable=%s, type=%s, detail=%s)",
                        self.model,
                        status,
                        transient,
                        type(exc).__name__,
                        str(exc)[:240],
                    )
                    if _is_timeout_error(exc):
                        raise LLMTimeoutError() from exc
                    code = "RATE_LIMITED" if status == 429 else "LLM_PROVIDER_ERROR"
                    msg = (
                        "The assistant is temporarily rate-limited. Please retry in a moment."
                        if status == 429
                        else "The assistant provider encountered an error. Please retry."
                    )
                    raise LLMProviderError(
                        code,
                        msg,
                        retryable=transient,
                        status_code=status,
                    ) from exc

                retry_after = _extract_retry_after(exc)
                delay = (
                    retry_after
                    if retry_after is not None
                    else self.base_backoff_seconds * (2**attempt) + random.uniform(0.0, 0.15)
                )
                await asyncio.sleep(min(delay, 2.0))

        # Should be unreachable
        raise LLMProviderError(
            "LLM_PROVIDER_ERROR",
            "Assistant request failed after retries.",
            retryable=True,
            status_code=_extract_status_code(last_exc) if last_exc else None,
        )

    def _normalize_response(self, response: Any) -> LLMResponse:
        choice = response.choices[0]
        message = choice.message
        content = getattr(message, "content", None) or ""
        tool_calls = _parse_tool_calls(getattr(message, "tool_calls", None))
        usage_obj = getattr(response, "usage", None)
        prompt_tokens = int(getattr(usage_obj, "prompt_tokens", 0) or 0) if usage_obj else 0
        completion_tokens = int(getattr(usage_obj, "completion_tokens", 0) or 0) if usage_obj else 0
        total_tokens = (
            int(getattr(usage_obj, "total_tokens", 0) or 0)
            if usage_obj
            else prompt_tokens + completion_tokens
        )
        if total_tokens == 0 and (prompt_tokens or completion_tokens):
            total_tokens = prompt_tokens + completion_tokens
        return LLMResponse(
            content=str(content),
            tool_calls=tool_calls,
            usage=TokenUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
            ),
            model=str(getattr(response, "model", None) or self.model),
            finish_reason=getattr(choice, "finish_reason", None),
        )
