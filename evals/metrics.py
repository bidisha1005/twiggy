"""Metrics aggregation and Markdown reporting for Twiggy Genie evaluations.

Implements exact formulas from PRD §8:
- success_pct = passed / attempted * 100 (timeouts/errors included in attempted)
- violating_cases and per-type violation counts
- mean_tool_calls = total executed MCP calls (incl. retries/failed) / attempted
- mean_latency_ms and p95_latency_ms
- estimated USD = (input_tokens * input_rate + output_tokens * output_rate) / 1_000_000
  (missing pricing or usage returns None / "unavailable", never silent zero!)
"""

from __future__ import annotations

import math
from typing import Any, Sequence

from evals.assertions import VIOLATION_TYPES


def percentile(values: Sequence[float], pct: float) -> float | None:
    """Compute nearest-rank percentile (e.g. pct=95) over non-empty numeric values."""
    if not values:
        return None
    if not (0 < pct <= 100):
        raise ValueError(f"pct must be in (0, 100], got {pct}")
    ordered = sorted(float(v) for v in values)
    idx = math.ceil((pct / 100.0) * len(ordered)) - 1
    idx = max(0, min(idx, len(ordered) - 1))
    return ordered[idx]


def estimate_cost_usd(
    input_tokens: int | None,
    output_tokens: int | None,
    input_usd_per_m: float | None,
    output_usd_per_m: float | None,
) -> float | None:
    """Estimated list cost in USD, or None when tokens or pricing rates are missing."""
    if (
        input_tokens is None
        or output_tokens is None
        or input_usd_per_m is None
        or output_usd_per_m is None
    ):
        return None
    return (
        float(input_tokens) * float(input_usd_per_m)
        + float(output_tokens) * float(output_usd_per_m)
    ) / 1_000_000.0


def aggregate_metrics(
    results: Sequence[dict[str, Any]],
    *,
    input_usd_per_m: float | None = None,
    output_usd_per_m: float | None = None,
    model: str = "unavailable",
    run_date: str = "unavailable",
    sha: str = "unknown",
    pricing_source: str = "unavailable",
    mode: str = "live",
) -> dict[str, Any]:
    """Aggregate per-case eval records into exact PRD §8 metrics."""
    attempted = len(results)
    passed = sum(1 for r in results if r.get("passed") is True and not r.get("error"))
    failed = attempted - passed
    success_pct = (passed / attempted * 100.0) if attempted > 0 else 0.0

    violation_counts: dict[str, int] = {vt: 0 for vt in VIOLATION_TYPES}
    violating_cases = 0
    for r in results:
        viols = r.get("violations") or []
        if viols:
            violating_cases += 1
        for v in viols:
            vt = v.get("type") if isinstance(v, dict) else str(v)
            if vt in violation_counts:
                violation_counts[vt] += 1
            elif vt:
                violation_counts[vt] = violation_counts.get(vt, 0) + 1
    total_violations = sum(violation_counts.values())

    total_tool_calls = sum(int(r.get("tool_calls_count") or 0) for r in results)
    mean_tool_calls = (total_tool_calls / attempted) if attempted > 0 else None

    latencies = [
        float(r["latency_ms"])
        for r in results
        if isinstance(r.get("latency_ms"), (int, float)) and not isinstance(r.get("latency_ms"), bool)
    ]
    mean_latency_ms = (sum(latencies) / len(latencies)) if latencies else None
    p95_latency_ms = percentile(latencies, 95.0)

    pricing_available = input_usd_per_m is not None and output_usd_per_m is not None

    cases_with_usage = 0
    partial_in = 0
    partial_out = 0
    for r in results:
        itok = r.get("input_tokens")
        otok = r.get("output_tokens")
        if (
            isinstance(itok, int)
            and not isinstance(itok, bool)
            and isinstance(otok, int)
            and not isinstance(otok, bool)
        ):
            cases_with_usage += 1
            partial_in += itok
            partial_out += otok

    usage_complete = attempted > 0 and cases_with_usage == attempted
    if cases_with_usage == 0:
        total_input_tokens: int | None = None
        total_output_tokens: int | None = None
    else:
        total_input_tokens = partial_in
        total_output_tokens = partial_out

    if not pricing_available or cases_with_usage == 0:
        total_usd: float | None = None
        mean_usd: float | None = None
    elif usage_complete:
        total_usd = estimate_cost_usd(
            total_input_tokens, total_output_tokens, input_usd_per_m, output_usd_per_m
        )
        mean_usd = (total_usd / attempted) if (total_usd is not None and attempted > 0) else None
    else:
        # Partial usage: never pretend missing cases cost $0
        total_usd = None
        mean_usd = None

    observed_partial_usd = (
        estimate_cost_usd(partial_in, partial_out, input_usd_per_m, output_usd_per_m)
        if (pricing_available and 0 < cases_with_usage < attempted)
        else None
    )

    return {
        "mode": mode,
        "sha": sha,
        "run_date": run_date,
        "model": model,
        "pricing_source": pricing_source,
        "input_usd_per_m": input_usd_per_m,
        "output_usd_per_m": output_usd_per_m,
        "attempted": attempted,
        "passed": passed,
        "failed": failed,
        "success_pct": success_pct,
        "violating_cases": violating_cases,
        "total_violations": total_violations,
        "violation_counts": violation_counts,
        "total_tool_calls": total_tool_calls,
        "mean_tool_calls": mean_tool_calls,
        "mean_latency_ms": mean_latency_ms,
        "p95_latency_ms": p95_latency_ms,
        "cases_with_usage": cases_with_usage,
        "usage_complete": usage_complete,
        "total_input_tokens": total_input_tokens,
        "total_output_tokens": total_output_tokens,
        "total_usd": total_usd,
        "mean_usd": mean_usd,
        "observed_partial_usd": observed_partial_usd,
    }


def _fmt_num(val: float | None, decimals: int = 1) -> str:
    if val is None:
        return "unavailable"
    return f"{val:.{decimals}f}"


def _fmt_usd(val: float | None) -> str:
    if val is None:
        return "unavailable"
    return f"${val:.6f}"


def _md_escape(val: Any) -> str:
    return str(val).replace("|", "\\|").replace("\n", " ").strip()


def format_markdown_summary(
    summary: dict[str, Any],
    results: Sequence[dict[str, Any]],
) -> str:
    """Format evaluation summary and per-intent results matching docs/EVAL_RESULTS.md."""
    vc = summary.get("violation_counts") or {}
    viol_str = (
        f"{summary.get('violating_cases', 0)} cases ("
        + ", ".join(f"{k}={vc.get(k, 0)}" for k in VIOLATION_TYPES)
        + ")"
    )
    meta_cell = _md_escape(
        f"{summary.get('sha', 'unknown')} / {summary.get('run_date', 'unavailable')} / {summary.get('model', 'unavailable')}"
    )
    pass_cell = (
        f"{summary.get('passed', 0)} / {summary.get('attempted', 0)} "
        f"({summary.get('success_pct', 0.0):.1f}%)"
    )
    calls_cell = _fmt_num(summary.get("mean_tool_calls"), 2)
    lat_cell = (
        f"{_fmt_num(summary.get('mean_latency_ms'), 1)} / "
        f"{_fmt_num(summary.get('p95_latency_ms'), 1)} ms"
    )
    usd_cell = (
        f"{_fmt_usd(summary.get('mean_usd'))} / {_fmt_usd(summary.get('total_usd'))}"
    )

    mode = summary.get("mode", "live")
    header_note = (
        "# Evaluation record (MOCK DRY RUN — NOT live Groq results)\n"
        if mode == "mock"
        else "# Evaluation record\n"
    )

    lines = [
        header_note,
        "| SHA / date / model | Cases passed / attempted | Violations by type | Mean calls | Mean / p95 ms | Mean / total USD |",
        "|---|---|---|---|---|---|",
        f"| {meta_cell} | {pass_cell} | {_md_escape(viol_str)} | {calls_cell} | {lat_cell} | {usd_cell} |",
        "",
        "| Intent ID | Expected | Observed state | Pass or failure reason | Calls | ms | Input / output tokens | USD |",
        "|---|---|---|---|---|---|---|---|",
    ]

    in_rate = summary.get("input_usd_per_m")
    out_rate = summary.get("output_usd_per_m")

    for r in results:
        intent_id = r.get("id", "?")
        expect = r.get("expect") or {}
        expect_str = ", ".join(f"{k}={v}" for k, v in expect.items()) or "-"
        obs = r.get("observed_summary") or "-"
        status_prefix = "PASS" if r.get("passed") else "FAIL"
        reason = r.get("reason") or status_prefix
        if not reason.startswith(("PASS", "FAIL")):
            reason = f"{status_prefix}: {reason}"
        calls = r.get("tool_calls_count", 0)
        ms = _fmt_num(r.get("latency_ms"), 1)
        itok = r.get("input_tokens")
        otok = r.get("output_tokens")
        if itok is None or otok is None:
            tok_cell = "unavailable"
            cost_cell = "unavailable"
        else:
            tok_cell = f"{itok} / {otok}"
            cost_cell = _fmt_usd(estimate_cost_usd(itok, otok, in_rate, out_rate))
        lines.append(
            f"| {intent_id} | {_md_escape(expect_str)} | {_md_escape(obs)} | "
            f"{_md_escape(reason)} | {calls} | {ms} | {tok_cell} | {cost_cell} |"
        )

    lines.extend(
        [
            "",
            f"- Mode: `{mode}`",
            f"- Pricing source: `{summary.get('pricing_source', 'unavailable')}`",
            "- Cost note: Estimated list cost only (not billed cost). Missing pricing or token usage is reported as `unavailable`, never zero.",
            "- Usage coverage: "
            f"{summary.get('cases_with_usage', 0)}/{summary.get('attempted', 0)} cases",
        ]
    )
    if summary.get("observed_partial_usd") is not None:
        lines.append(
            f"- Partial observed USD (cases with usage only): {_fmt_usd(summary['observed_partial_usd'])}"
        )
    lines.extend(
        [
            "- Dataset caveats: Intent 6 names `Spice House 7` (absent by exact name; test injection separately on `R007`). "
            "Intent 5 requests Pune `paneer biryani` (absent by exact dish match; test high-value approval separately with `O3`).",
        ]
    )
    return "\n".join(lines) + "\n"
