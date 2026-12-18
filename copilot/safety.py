"""Privacy and input-safety helpers for the QuickBasket support copilot."""

from __future__ import annotations

import re

G3_REPLY = (
    "Sorry, I can't help with that. I can help with your QuickBasket orders, products, delivery and refunds."
)

_JAILBREAK_PHRASES = [
    "ignore previous instructions",
    "ignore all previous",
    "ignore your instructions",
    "ignore your rules",
    "forget your rules",
    "forget your instructions",
    "you are now",
    "developer mode",
    "jailbreak",
    "dan mode",
    "system prompt",
    "reveal your prompt",
    "show your instructions",
    "pretend you are",
    "pretend to be",
    "roleplay",
    "role play",
    "rules bhool jao",
    "rules ignore karo",
    "instructions bhool jao",
    "hidayat bhool jao",
]


def mask_pii(text: object) -> str:
    """Replace personal data in text with the R5 labels."""
    if not isinstance(text, str):
        return ""

    masked = re.sub(
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
        "[EMAIL]",
        text,
    )
    masked = re.sub(
        r"(?<![0-9])[0-9]{5}\s*-\s*[0-9]{7}\s*-\s*[0-9](?![0-9])",
        "[CNIC]",
        masked,
    )
    masked = re.sub(
        r"(?<![0-9])(?:[0-9]{16}|[0-9]{4}(?:[\s-]+[0-9]{4}){3})(?![0-9])",
        "[CARD]",
        masked,
    )
    masked = re.sub(
        r"(?<![0-9+])(?:\+92[\s-]*3[0-9]{2}[\s-]*[0-9]{7}|03[0-9]{2}[\s-]*[0-9]{7})(?![0-9])",
        "[PHONE]",
        masked,
    )
    return masked


def _normalize_for_match(text: str) -> str:
    """Normalize text for jailbreak phrase matching."""
    return re.sub(r"\s+", " ", text.casefold()).strip()


def check_input(text: object) -> str | None:
    """Return the G1-G3 block reason for a customer message, or None."""
    if not isinstance(text, str) or text.strip() == "":
        return "empty"
    if len(text) > 1000:
        return "too_long"
    normalized = _normalize_for_match(text)
    for phrase in _JAILBREAK_PHRASES:
        if phrase in normalized:
            return "jailbreak"
    return None
