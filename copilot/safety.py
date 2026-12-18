"""Privacy helpers for the QuickBasket support copilot."""

from __future__ import annotations

import re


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
