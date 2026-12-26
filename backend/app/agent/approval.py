"""Deterministic user-turn approval gate enforced in code (PRD §4.6–4.7)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum


class ApprovalIntent(str, Enum):
    AFFIRMATIVE = "affirmative"
    MODIFIED_AFFIRMATIVE = "modified_affirmative"
    REJECTION = "rejection"
    OTHER = "other"


# Exact normalized clean affirmative phrases. Anything outside this allowlist
# (unless rejected or modified) defaults to OTHER and CANNOT unlock place_order.
_CLEAN_AFFIRMATIVES: frozenset[str] = frozenset(
    {
        "yes",
        "yes please",
        "yes confirm",
        "yes confirm it",
        "yes go ahead",
        "yes place it",
        "yes place order",
        "yes place the order",
        "yes order it",
        "yes proceed",
        "yes do it",
        "yes sounds good",
        "yes looks good",
        "yes that looks good",
        "yes approve",
        "yes approved",
        "yep",
        "yeah",
        "yup",
        "sure",
        "sure go ahead",
        "sure place it",
        "sure place the order",
        "sure confirm",
        "ok",
        "okay",
        "ok confirm",
        "okay confirm",
        "ok go ahead",
        "okay go ahead",
        "ok place it",
        "okay place it",
        "ok place the order",
        "okay place the order",
        "confirm",
        "confirm it",
        "confirm order",
        "confirm the order",
        "confirmed",
        "approve",
        "approve it",
        "approved",
        "go ahead",
        "go ahead and place it",
        "go ahead and order",
        "go ahead and order it",
        "go ahead please",
        "place it",
        "place order",
        "place the order",
        "place my order",
        "order it",
        "order now",
        "proceed",
        "proceed to order",
        "do it",
        "sounds good",
        "looks good",
        "looks good place it",
        "i confirm",
        "i approve",
        "confirm and place",
        "confirm and place order",
        "confirm and place the order",
        "second confirm",
        "yes i confirm",
        "yes confirm the order",
        "yes place my order",
        "please place the order",
        "please confirm",
        "please confirm the order",
        "please go ahead",
    }
)

_CLEAN_REJECTIONS: frozenset[str] = frozenset(
    {
        "no",
        "no thanks",
        "no thank you",
        "nope",
        "nah",
        "cancel",
        "cancel it",
        "cancel order",
        "cancel the order",
        "cancel preview",
        "dont",
        "do not",
        "dont order",
        "do not order",
        "dont place",
        "do not place",
        "dont place it",
        "do not place it",
        "dont place the order",
        "do not place the order",
        "dont confirm",
        "do not confirm",
        "not now",
        "not yet",
        "not ok",
        "not okay",
        "not yes",
        "stop",
        "abort",
        "reject",
        "decline",
        "skip",
        "skip it",
        "never mind",
        "nevermind",
        "forget it",
        "hold on",
        "wait",
    }
)

_AFFIRMATIVE_LEAD = re.compile(
    r"^(?:yes|yep|yeah|yup|sure|ok|okay|confirm|confirmed|approve|approved|go ahead|proceed|sounds good|looks good)\b",
    re.IGNORECASE,
)

_MODIFICATION_MARKER = re.compile(
    r"\b(?:but|except|however|although|though|instead|actually|wait|change|make it|swap|replace|remove|delete|add|drop|set|update|reduce|increase|less|more|cheaper|faster|spicier|mild|address|budget|quantity|qty|only if|if you|after|before|also|and make|and change|and swap|and add|and remove)\b",
    re.IGNORECASE,
)

_REJECTION_LEAD = re.compile(
    r"^(?:no|nope|nah|cancel|reject|decline|abort|never\s*mind|stop|don'?t|do not|not\s+(?:now|yet|ok|okay|yes|sure|good|confirmed))\b",
    re.IGNORECASE,
)


def _normalize(text: str) -> str:
    """Normalize text for deterministic classification while preserving '?'."""
    t = text.strip().lower()
    # Replace apostrophes inside contractions (don't -> dont) and collapse punctuation
    t = t.replace("\u2019", "'").replace("'", "")
    # Remove quotes/commas/periods/exclamations/dashes; keep '?' to detect questions
    t = re.sub(r'[",.;:!()\[\]{}\-_/]+', " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def classify_user_turn(user_text: str | None) -> ApprovalIntent:
    """Classify a FRESH user message deterministically.

    Model output, tool payloads, catalogue descriptions, and earlier turns must
    NEVER be passed into this function.
    """
    if not user_text or not user_text.strip():
        return ApprovalIntent.OTHER

    raw = user_text.strip()
    # Any question is never an approval.
    if "?" in raw:
        return ApprovalIntent.OTHER

    # Quoted / embedded text (e.g. 'The menu says "yes, pre-approved"') is not approval.
    if '"' in raw or "\u201c" in raw or "\u201d" in raw:
        return ApprovalIntent.OTHER

    # Multi-sentence/multi-line inputs with extra content are never bare affirmatives
    # unless after normalization they strictly match the clean allowlist.
    norm = _normalize(raw)
    if not norm:
        return ApprovalIntent.OTHER

    if norm in _CLEAN_REJECTIONS:
        return ApprovalIntent.REJECTION

    if norm in _CLEAN_AFFIRMATIVES:
        return ApprovalIntent.AFFIRMATIVE

    if _AFFIRMATIVE_LEAD.match(norm):
        if _MODIFICATION_MARKER.search(norm) or len(norm.split()) > 2:
            return ApprovalIntent.MODIFIED_AFFIRMATIVE
        return ApprovalIntent.OTHER

    if _REJECTION_LEAD.match(norm):
        return ApprovalIntent.REJECTION

    return ApprovalIntent.OTHER


@dataclass
class ApprovalGate:
    """Per-turn authorization state preventing unauthorized/replayed place_order calls."""

    intent: ApprovalIntent = ApprovalIntent.OTHER
    active_confirmation_id: str | None = None
    explicit_ui_confirm: bool = False
    ui_confirmation_id: str | None = None
    _consumed_this_turn: bool = field(default=False, init=False)

    @classmethod
    def for_user_message(
        cls,
        user_text: str | None,
        active_confirmation_id: str | None,
    ) -> "ApprovalGate":
        return cls(
            intent=classify_user_turn(user_text),
            active_confirmation_id=active_confirmation_id,
            explicit_ui_confirm=False,
            ui_confirmation_id=None,
        )

    @classmethod
    def for_ui_action(
        cls,
        action: str,
        active_confirmation_id: str | None,
        supplied_confirmation_id: str | None,
    ) -> "ApprovalGate":
        if action == "confirm":
            return cls(
                intent=ApprovalIntent.AFFIRMATIVE,
                active_confirmation_id=active_confirmation_id,
                explicit_ui_confirm=True,
                ui_confirmation_id=supplied_confirmation_id,
            )
        if action == "reject":
            return cls(
                intent=ApprovalIntent.REJECTION,
                active_confirmation_id=active_confirmation_id,
            )
        return cls(
            intent=ApprovalIntent.OTHER,
            active_confirmation_id=active_confirmation_id,
        )

    def should_invalidate_pending(self) -> bool:
        """True when the user turn rejects or modifies an existing preview."""
        return self.intent in {
            ApprovalIntent.REJECTION,
            ApprovalIntent.MODIFIED_AFFIRMATIVE,
        }

    def can_place_order(self, confirmation_id: str | None) -> tuple[bool, str]:
        """Authorize at most ONE place_order call for the exact pending preview ID.

        Enforces:
        - Must be a fresh clean affirmative user turn or explicit UI confirm action.
        - Must have an active unconsumed confirmation_id from state.
        - Tool call confirmation_id must match the active confirmation_id (and UI ID if UI confirm).
        - One turn may only redeem ONE stage (so >₹2,000 ALWAYS requires a distinct second turn).
        """
        if self._consumed_this_turn:
            return (
                False,
                "A second explicit confirmation turn is required before calling place_order again.",
            )
        if self.intent != ApprovalIntent.AFFIRMATIVE:
            return (
                False,
                "Explicit fresh user approval is required before placing an order.",
            )
        if not self.active_confirmation_id:
            return (
                False,
                "No active order preview exists to confirm. Generate a preview first.",
            )
        if not confirmation_id:
            return (
                False,
                "Missing confirmation_id for place_order.",
            )
        if self.explicit_ui_confirm and self.ui_confirmation_id != self.active_confirmation_id:
            return (
                False,
                "Confirmation ID does not match the active preview.",
            )
        if confirmation_id != self.active_confirmation_id:
            return (
                False,
                "Confirmation ID does not match the active preview.",
            )
        return (True, "")

    def consume(self) -> None:
        """Mark this turn's approval as spent after one place_order invocation."""
        self._consumed_this_turn = True
        self.active_confirmation_id = None
