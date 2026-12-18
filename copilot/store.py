"""Plain-Python store rules for the QuickBasket support copilot."""

from __future__ import annotations

import re


def normalize_order_id(text: object) -> str | None:
    """Return the canonical QB order ID for a loosely typed customer value."""
    if not isinstance(text, str):
        return None

    match = re.fullmatch(
        r"#*\s*qb(?:\s+-\s*|\s+|-\s*)?(\d{4})",
        text.strip(),
        flags=re.IGNORECASE,
    )
    if match is None:
        return None
    return f"QB-{match.group(1)}"
