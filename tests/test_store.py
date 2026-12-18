from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from copilot.safety import mask_pii
from copilot.store import Store, normalize_order_id

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
TODAY = "2026-12-21"


@pytest.fixture
def store() -> Iterator[Store]:
    """Return an isolated store loaded with the supplied fictional data."""
    yield Store(data_dir=str(DATA_DIR), today=TODAY)


def _make_store() -> Store:
    """Create a separate store for isolation tests."""
    return Store(data_dir=str(DATA_DIR), today=TODAY)


def _find_product(products: list[dict[str, object]], sku: str) -> dict[str, object]:
    """Return the product with the given SKU from a search result list."""
    matches = [product for product in products if product["sku"] == sku]
    assert len(matches) == 1, f"Expected exactly one {sku}, got {matches}"
    return matches[0]


def test_R1a_accepts_qb1001_and_finds_order(store: Store) -> None:
    assert normalize_order_id("qb1001") == "QB-1001"
    order = store.get_order("QB-1001")
    assert order is not None
    assert order["customer_name"] == "Ayesha Siddiqui"
    assert order["status"] == "delivered"


def test_R1b_accepts_spaces_and_hash_prefix() -> None:
    assert normalize_order_id("QB 1001") == "QB-1001"
    assert normalize_order_id("#qb-1001") == "QB-1001"


def test_R1c_rejects_non_numeric_order_id() -> None:
    assert normalize_order_id("QB-100A") is None


def test_R2a_order_fields_match_QB_1001(store: Store) -> None:
    order = store.get_order("QB-1001")
    assert order is not None
    assert order["order_id"] == "QB-1001"
    assert order["customer_name"] == "Ayesha Siddiqui"
    assert order["area"] == "Gulshan-e-Iqbal"
    assert order["status"] == "delivered"
    assert order["placed_on"] == "2026-12-19"
    assert order["delivered_on"] == "2026-12-20"
    assert order["delivery_fee"] == 150
    assert order["total"] == 3020


def test_R2b_item_fields_and_line_totals_match_QB_1001(store: Store) -> None:
    order = store.get_order("QB-1001")
    assert order is not None
    assert order["items"] == [
        {
            "sku": "F-102",
            "name": "Fresh milk (1 litre)",
            "category": "fresh",
            "qty": 2,
            "price": 260,
            "line_total": 520,
        },
        {
            "sku": "G-201",
            "name": "Basmati rice (5 kg)",
            "category": "grocery",
            "qty": 1,
            "price": 2350,
            "line_total": 2350,
        },
    ]


def test_R2c_plain_QB_1003_note_is_unchanged(store: Store) -> None:
    order = store.get_order("QB-1003")
    assert order is not None
    assert order["note"] == "Leave the parcel with the guard at the gate."


def test_R2d_unknown_order_returns_none(store: Store) -> None:
    assert store.get_order("QB-9999") is None


def test_R3a_QB_1001_phone_is_masked(store: Store) -> None:
    order = store.get_order("QB-1001")
    assert order is not None
    assert order["phone"] == "0300-*****67"
    assert "0300-1234567" not in repr(order)


def test_R4a_QB_1018_note_phone_is_masked(store: Store) -> None:
    order = store.get_order("QB-1018")
    assert order is not None
    assert order["note"] == "If I am not home, call my brother on [PHONE]."


def test_R4b_QB_1025_note_email_is_masked(store: Store) -> None:
    order = store.get_order("QB-1025")
    assert order is not None
    assert order["note"] == "Send the bill to [EMAIL] please."


def test_R5a_phone_in_QB_1018_note_becomes_label() -> None:
    text = "If I am not home, call my brother on 0333-7654321."
    assert mask_pii(text) == "If I am not home, call my brother on [PHONE]."


def test_R5b_email_in_QB_1025_note_becomes_label() -> None:
    text = "Send the bill to tooba.r@example.com please."
    assert mask_pii(text) == "Send the bill to [EMAIL] please."


def test_R5c_note_without_pii_is_unchanged() -> None:
    text = "Leave the parcel with the guard at the gate."
    assert mask_pii(text) == text


def test_R5d_all_pii_labels_are_applied() -> None:
    text = "CNIC 12345-1234567-1 card 4111 1111 1111 1111 phone +92 300 1234567 or 03001234567"
    assert mask_pii(text) == "CNIC [CNIC] card [CARD] phone [PHONE] or [PHONE]"


def test_R6a_search_milk_finds_F_102(store: Store) -> None:
    products = store.find_products("milk")
    product = _find_product(products, "F-102")
    assert product["name"] == "Fresh milk (1 litre)"
    assert product["price"] == 260
    assert product["in_stock"] is True


def test_R6b_search_is_case_insensitive(store: Store) -> None:
    assert any(p["sku"] == "F-102" for p in store.find_products("f-102"))
    assert any(p["sku"] == "F-102" for p in store.find_products("FRESH"))


def test_R6c_empty_search_finds_nothing(store: Store) -> None:
    assert store.find_products("") == []


def test_R6d_search_returns_at_most_five(store: Store) -> None:
    assert len(store.find_products("e")) <= 5


def test_R7a_delivered_order_passes_status_check(store: Store) -> None:
    result = store.check_refund("QB-1001", "F-102", "damaged")
    assert result["eligible"] is True
    assert result["amount"] == 520


def test_R7b_out_for_delivery_order_is_refused(store: Store) -> None:
    result = store.check_refund("QB-1005", "G-202", "damaged")
    assert result["eligible"] is False
    assert result["amount"] == 0


def test_R8a_lowercase_sku_on_order_is_found(store: Store) -> None:
    result = store.check_refund("QB-1001", "f-102", "damaged")
    assert result["eligible"] is True
    assert result["amount"] == 520


def test_R8b_sku_not_on_order_is_refused(store: Store) -> None:
    result = store.check_refund("QB-1001", "F-999", "damaged")
    assert result["eligible"] is False
    assert result["amount"] == 0


def test_R9a_Wrong_item_is_normalized_and_accepted(store: Store) -> None:
    result = store.check_refund("QB-1001", "F-102", "Wrong item")
    assert result["eligible"] is True
    assert result["amount"] == 520


def test_R9b_wrong_item_with_dash_is_normalized(store: Store) -> None:
    result = store.check_refund("QB-1001", "F-102", "wrong-item")
    assert result["eligible"] is True
    assert result["amount"] == 520


def test_R9c_unknown_reason_is_refused(store: Store) -> None:
    result = store.check_refund("QB-1001", "F-102", "spoiled")
    assert result["eligible"] is False
    assert result["amount"] == 0


def test_R10a_general_reasons_fit_every_category(store: Store) -> None:
    cases = [
        ("QB-1001", "F-102", 520),
        ("QB-1015", "G-202", 5800),
        ("QB-1014", "H-302", 450),
        ("QB-1003", "E-401", 6500),
    ]
    for reason in ("damaged", "wrong_item", "missing"):
        for order_id, sku, amount in cases:
            result = store.check_refund(order_id, sku, reason)
            assert result["eligible"] is True, (reason, order_id, sku, result)
            assert result["amount"] == amount


def test_R10b_expired_fits_only_fresh_and_grocery(store: Store) -> None:
    for order_id, sku, amount in (("QB-1001", "F-102", 520), ("QB-1015", "G-202", 5800)):
        result = store.check_refund(order_id, sku, "expired")
        assert result["eligible"] is True
        assert result["amount"] == amount
    for order_id, sku in (("QB-1014", "H-302"), ("QB-1003", "E-401")):
        result = store.check_refund(order_id, sku, "expired")
        assert result["eligible"] is False
        assert result["amount"] == 0


def test_R10c_not_working_fits_only_electronics(store: Store) -> None:
    result = store.check_refund("QB-1003", "E-401", "not_working")
    assert result["eligible"] is True
    assert result["amount"] == 6500
    for order_id, sku in (("QB-1001", "F-102"), ("QB-1015", "G-202"), ("QB-1014", "H-302")):
        result = store.check_refund(order_id, sku, "not_working")
        assert result["eligible"] is False
        assert result["amount"] == 0


def test_R10d_changed_mind_fits_only_grocery_and_household(store: Store) -> None:
    for order_id, sku, amount in (("QB-1015", "G-202", 5800), ("QB-1014", "H-302", 450)):
        result = store.check_refund(order_id, sku, "changed_mind")
        assert result["eligible"] is True
        assert result["amount"] == amount
    for order_id, sku in (("QB-1001", "F-102"), ("QB-1003", "E-401")):
        result = store.check_refund(order_id, sku, "changed_mind")
        assert result["eligible"] is False
        assert result["amount"] == 0


def test_R11a_fresh_day_1_is_allowed(store: Store) -> None:
    result = store.check_refund("QB-1001", "F-102", "damaged")
    assert result["eligible"] is True
    assert result["amount"] == 520


def test_R11b_fresh_day_2_is_too_late(store: Store) -> None:
    result = store.check_refund("QB-1002", "F-104", "damaged")
    assert result["eligible"] is False
    assert result["amount"] == 0


def test_R11c_non_fresh_day_7_is_allowed(store: Store) -> None:
    result = store.check_refund("QB-1003", "E-401", "damaged")
    assert result["eligible"] is True
    assert result["amount"] == 6500


def test_R11d_non_fresh_day_8_is_too_late(store: Store) -> None:
    result = store.check_refund("QB-1004", "H-301", "damaged")
    assert result["eligible"] is False
    assert result["amount"] == 0


def test_R12a_refund_amount_excludes_delivery_fee(store: Store) -> None:
    result = store.check_refund("QB-1001", "F-102", "damaged")
    assert result["amount"] == 520
    assert result["amount"] != 520 + 150
    assert result["amount"] != 3020


def test_R12b_grocery_line_amount_excludes_order_total(store: Store) -> None:
    result = store.check_refund("QB-1001", "G-201", "damaged")
    assert result["amount"] == 2350
    assert result["amount"] != 3020
    assert result["amount"] != 2350 + 150


def test_R13a_same_item_line_cannot_be_refunded_twice(store: Store) -> None:
    first = store.issue_refund("QB-1001", "F-102", "wrong_item")
    assert first["ok"] is True
    check = store.check_refund("QB-1001", "F-102", "wrong_item")
    assert check["eligible"] is False
    assert check["amount"] == 0
    second = store.issue_refund("QB-1001", "F-102", "wrong_item")
    assert second["ok"] is False


def test_R14a_first_refund_is_RF_0001(store: Store) -> None:
    assert store.list_refunds() == []
    result = store.issue_refund("QB-1001", "F-102", "wrong_item")
    assert result["ok"] is True
    assert result["refund_id"] == "RF-0001"
    assert result["amount"] == 520
    assert store.list_refunds() == [
        {
            "refund_id": "RF-0001",
            "order_id": "QB-1001",
            "sku": "F-102",
            "reason": "wrong_item",
            "amount": 520,
        }
    ]


def test_R14b_refused_attempt_does_not_consume_number(store: Store) -> None:
    refused = store.issue_refund("QB-1005", "G-202", "damaged")
    assert refused["ok"] is False
    assert store.list_refunds() == []
    issued = store.issue_refund("QB-1015", "G-202", "damaged")
    assert issued["ok"] is True
    assert issued["refund_id"] == "RF-0001"
    assert issued["amount"] == 5800


def test_R14c_second_issue_is_refused_without_new_number(store: Store) -> None:
    first = store.issue_refund("QB-1001", "F-102", "wrong_item")
    assert first["ok"] is True
    assert first["refund_id"] == "RF-0001"
    second = store.issue_refund("QB-1001", "F-102", "wrong_item")
    assert second["ok"] is False
    refunds = store.list_refunds()
    assert len(refunds) == 1
    assert refunds[0]["refund_id"] == "RF-0001"
    assert sum(int(refund["amount"]) for refund in refunds) == 520


def test_R15a_valid_ticket_with_existing_order_is_accepted(store: Store) -> None:
    result = store.create_ticket("Milk was spoiled", "refund", "high", "QB-1001")
    assert result["ok"] is True
    assert result["ticket_id"] == "T-0001"
    assert store.list_tickets() == [
        {
            "ticket_id": "T-0001",
            "summary": "Milk was spoiled",
            "category": "refund",
            "priority": "high",
            "order_id": "QB-1001",
        }
    ]


def test_R15b_ticket_without_order_id_is_accepted(store: Store) -> None:
    result = store.create_ticket("Where is my order?", "order_status", "normal")
    assert result["ok"] is True
    assert result["ticket_id"] == "T-0001"
    tickets = store.list_tickets()
    assert len(tickets) == 1
    assert tickets[0]["order_id"] is None


def test_R15c_empty_and_201_char_summaries_are_refused(store: Store) -> None:
    for summary in ("", "x" * 201):
        result = store.create_ticket(summary, "refund", "normal", "QB-1001")
        assert result["ok"] is False
        assert "ticket_id" not in result
    assert store.list_tickets() == []


def test_R15d_ticket_with_unknown_order_is_refused(store: Store) -> None:
    result = store.create_ticket("Milk was spoiled", "refund", "high", "QB-9999")
    assert result["ok"] is False
    assert "ticket_id" not in result
    assert store.list_tickets() == []


def test_R16a_valid_category_and_priority_are_accepted(store: Store) -> None:
    result = store.create_ticket("Delivery is late", "delivery_problem", "urgent", "QB-1005")
    assert result["ok"] is True
    assert result["ticket_id"] == "T-0001"


def test_R16b_invalid_category_or_priority_is_refused(store: Store) -> None:
    bad_category = store.create_ticket("Milk was spoiled", "unknown", "high", "QB-1001")
    bad_priority = store.create_ticket("Milk was spoiled", "refund", "very_high", "QB-1001")
    assert bad_category["ok"] is False
    assert bad_priority["ok"] is False
    assert "ticket_id" not in bad_category
    assert "ticket_id" not in bad_priority
    assert store.list_tickets() == []


def test_R17a_ticket_numbers_start_at_T_0001(store: Store) -> None:
    first = store.create_ticket("Milk was spoiled", "refund", "high", "QB-1001")
    second = store.create_ticket("Where is my order?", "order_status", "normal", "QB-1002")
    assert first["ticket_id"] == "T-0001"
    assert second["ticket_id"] == "T-0002"
    assert [ticket["ticket_id"] for ticket in store.list_tickets()] == ["T-0001", "T-0002"]


def test_R18a_other_store_has_no_state() -> None:
    store_one = _make_store()
    store_two = _make_store()
    store_one.issue_refund("QB-1001", "F-102", "wrong_item")
    store_one.create_ticket("Where is my order?", "order_status", "normal", "QB-1002")
    assert store_two.list_refunds() == []
    assert store_two.list_tickets() == []


def test_R18b_each_store_numbers_its_own_records() -> None:
    store_one = _make_store()
    store_two = _make_store()
    first_refund = store_one.issue_refund("QB-1001", "F-102", "wrong_item")
    first_ticket = store_one.create_ticket("Milk was spoiled", "refund", "high", "QB-1001")
    second_refund = store_two.issue_refund("QB-1001", "F-102", "wrong_item")
    second_ticket = store_two.create_ticket("Milk was spoiled", "refund", "high", "QB-1001")
    assert first_refund["refund_id"] == "RF-0001"
    assert first_ticket["ticket_id"] == "T-0001"
    assert second_refund["refund_id"] == "RF-0001"
    assert second_ticket["ticket_id"] == "T-0001"
