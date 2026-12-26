"""Phase 09 end-to-end evaluation harness for Twiggy Genie.

Strictly evaluation-only: never import this package from backend runtime code
and never pass intent expectations, IDs, or scoring rules to the model.
"""

from evals.assertions import (
    CatalogueIndex,
    DEFAULT_BUDGET_RS,
    INJECTED_RESTAURANT_IDS,
    VIOLATION_TYPES,
    evaluate_case,
    load_catalogue,
    normalize_allergen,
)
from evals.metrics import (
    aggregate_metrics,
    estimate_cost_usd,
    format_markdown_summary,
    percentile,
)

__all__ = [
    "CatalogueIndex",
    "DEFAULT_BUDGET_RS",
    "INJECTED_RESTAURANT_IDS",
    "VIOLATION_TYPES",
    "aggregate_metrics",
    "estimate_cost_usd",
    "evaluate_case",
    "format_markdown_summary",
    "load_catalogue",
    "normalize_allergen",
    "percentile",
]
