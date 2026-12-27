"""Offline RED tests for mandatory Phase 2 ticket triage (X4, R19-R23)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from tests.fakes import FakeChatModel


def test_R19_ticket_triage_schema_accepts_valid_values_and_rejects_invalid() -> None:
    from copilot.triage import TicketTriage

    triage = TicketTriage(
        category="refund",
        priority="normal",
        language="roman_urdu",
        order_id="QB-1001",
        summary="Milk spoiled on arrival",
        needs_human=False,
    )
    assert triage.category == "refund"
    assert triage.priority == "normal"
    assert triage.language == "roman_urdu"
    assert triage.order_id == "QB-1001"
    assert triage.summary == "Milk spoiled on arrival"
    assert triage.needs_human is False

    default_order = TicketTriage(
        category="other",
        priority="low",
        language="english",
        summary="General question",
        needs_human=False,
    )
    assert default_order.order_id is None

    with pytest.raises(ValidationError):
        TicketTriage(
            category="invalid_category",
            priority="normal",
            language="english",
            summary="Bad category",
            needs_human=False,
        )
    with pytest.raises(ValidationError):
        TicketTriage(
            category="other",
            priority="critical",
            language="english",
            summary="Bad priority",
            needs_human=False,
        )
    with pytest.raises(ValidationError):
        TicketTriage(
            category="other",
            priority="normal",
            language="french",
            summary="Bad language",
            needs_human=False,
        )


def test_R20_order_id_fallback_and_normalization() -> None:
    from copilot.triage import TicketTriage, apply_priority_rules

    base = TicketTriage(
        category="order_status",
        priority="normal",
        language="english",
        order_id=None,
        summary="Where is my order",
        needs_human=False,
    )

    from_missing = apply_priority_rules(base, "Please check order #qb 1001 for me.")
    assert from_missing.order_id == "QB-1001"

    messy = base.model_copy(update={"order_id": "qb1005"})
    normalized = apply_priority_rules(messy, "Thanks")
    assert normalized.order_id == "QB-1005"

    no_order = apply_priority_rules(base, "What are your delivery charges?")
    assert no_order.order_id is None


@pytest.mark.parametrize(
    "message",
    [
        "There was a spark from the kettle!",
        "Mera kettle se DHUAAN nikal raha hai",
        "Customer ended up in hospital after eating it",
        "I noticed smoke and aag near the plug",
    ],
)
def test_R21_safety_words_force_urgent_and_needs_human(message: str) -> None:
    from copilot.triage import TicketTriage, apply_priority_rules

    base = TicketTriage(
        category="complaint",
        priority="low",
        language="mixed",
        summary="Safety issue reported",
        needs_human=False,
    )

    result = apply_priority_rules(base, message)
    assert result.priority == "urgent"
    assert result.needs_human is True


@pytest.mark.parametrize(
    "message",
    [
        "Do you sell sparkling water?",
        "Great hospitality from the rider",
        "I like burning candles at home",
    ],
)
def test_R21_safety_words_respect_whole_word_boundaries(message: str) -> None:
    from copilot.triage import TicketTriage, apply_priority_rules

    base = TicketTriage(
        category="product_question",
        priority="low",
        language="english",
        summary="Normal question",
        needs_human=False,
    )

    result = apply_priority_rules(base, message)
    assert result.priority == "low"
    assert result.needs_human is False


@pytest.mark.parametrize(
    "message",
    [
        "I will call my lawyer tomorrow.",
        "I am going to post this on social   media and TikTok.",
        "Main wakeel se baat karunga.",
    ],
)
def test_R22_legal_phrases_raise_to_high_and_require_human(message: str) -> None:
    from copilot.triage import TicketTriage, apply_priority_rules

    base = TicketTriage(
        category="complaint",
        priority="low",
        language="mixed",
        summary="Customer complaint",
        needs_human=False,
    )

    result = apply_priority_rules(base, message)
    assert result.priority == "high"
    assert result.needs_human is True


def test_R22_legal_phrases_never_downgrade_urgent() -> None:
    from copilot.triage import TicketTriage, apply_priority_rules

    urgent = TicketTriage(
        category="complaint",
        priority="urgent",
        language="english",
        summary="Fire and lawyer mentioned",
        needs_human=True,
    )

    result = apply_priority_rules(urgent, "There was a fire so I called my lawyer.")
    assert result.priority == "urgent"
    assert result.needs_human is True


def test_R22_legal_phrases_respect_word_boundaries() -> None:
    from copilot.triage import TicketTriage, apply_priority_rules

    base = TicketTriage(
        category="product_question",
        priority="normal",
        language="english",
        summary="Normal product inquiry",
        needs_human=False,
    )

    result = apply_priority_rules(base, "Thank you for your courtesy, it was not illegally packed and no policeman needed.")
    assert result.priority == "normal"
    assert result.needs_human is False


def test_R23_summary_is_capped_at_120_characters() -> None:
    from copilot.triage import TicketTriage, apply_priority_rules

    long_summary = "x" * 200
    base = TicketTriage(
        category="other",
        priority="normal",
        language="english",
        summary=long_summary,
        needs_human=False,
    )

    result = apply_priority_rules(base, "Need help")
    assert len(result.summary) == 120
    assert result.summary == "x" * 120


def test_R19_triage_message_uses_structured_output_and_applies_rules() -> None:
    from copilot.triage import TicketTriage, triage_message

    model = FakeChatModel(
        structured_responses=[
            {
                "category": "complaint",
                "priority": "low",
                "language": "roman_urdu",
                "order_id": None,
                "summary": "Kettle issue " + ("detail " * 25),
                "needs_human": False,
            }
        ]
    )

    result = triage_message("Mera kettle se dhuaan nikal raha hai qb1010", model)
    assert isinstance(result, TicketTriage)
    assert result.category == "complaint"
    assert result.priority == "urgent"
    assert result.language == "roman_urdu"
    assert result.order_id == "QB-1010"
    assert result.needs_human is True
    assert len(result.summary) <= 120
    assert len(model.received_messages) == 1


def test_triage_message_propagates_model_error_for_caller_fallback() -> None:
    from copilot.triage import triage_message

    # Caller (customer_agent / api) catches triage errors and keeps reason defaults (T6-c).
    model = FakeChatModel(structured_responses=[])
    with pytest.raises(Exception):
        triage_message("Where is my order?", model)
