# Plan: Store tools and privacy

- Spec: specs/01-store-tools/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Write every acceptance test first in `tests/test_store.py` using pytest and supplied fictional data; no application implementation starts until all R1-a to R18-b tests exist. Then implement `copilot/safety.py` and `copilot/store.py` in plain Python. Use `mask_pii(text)` only for PII labels inside customer delivery notes (R4, R5); use R3 customer phone display masking in `store.get_order(order_id)` so `phone` is shown as `0300-*****67`, not `[PHONE]`. Keep all state inside each `Store(data_dir="data", today=None)` instance; use no global mutable data. Date checks use `store_today()` only when `today=None`, and all money calculations stay in Python. Run the focused tests after each small implementation group, then run the full suite before marking the spec Done.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `tests/test_store.py` | New | One pytest test for every criterion in R1-a to R18-b; no model or network calls. |
| `copilot/safety.py` | New | Provides `mask_pii(text)` and `check_input(text)`; Feature 1 uses `mask_pii(text)` only for R4/R5 note PII labels, not for the customer phone display field. `check_input(text)` behavior belongs to Feature 3. |
| `copilot/store.py` | New | Provides `normalize_order_id(text)`, `Store(data_dir="data", today=None)`, and all store methods from the section 4 contract, including R3 customer phone display masking in `store.get_order(order_id)`. |
| `specs/01-store-tools/spec.md` | Changed at the end | Status changes from Draft to Done only after all tests pass. |

## 3. Data
Read `data/orders.json` and `data/products.json` when a `Store` is created; do not modify supplied data. Each loaded order is mapped to the section 4 output shape with the customer phone shown in R3 display form (`0300-*****67`) and the delivery note passed through `mask_pii(text)` for R4/R5 PII labels. Each loaded product is mapped to `sku`, `name`, `category`, `price`, `in_stock`. Kept in-memory per store: refund records `refund_id`, `order_id`, `sku`, `reason`, `amount`; ticket records `ticket_id`, `summary`, `category`, `priority`, `order_id`; refunded item-line keys; counters for `RF-0001...` and `T-0001...`.

Example order output shape:
```json
{
  "order_id": "QB-1001",
  "customer_name": "Ayesha Siddiqui",
  "phone": "0300-*****67",
  "area": "Gulshan-e-Iqbal",
  "note": "",
  "status": "delivered",
  "placed_on": "2026-12-19",
  "delivered_on": "2026-12-20",
  "items": [
    {
      "sku": "F-102",
      "name": "Fresh milk (1 litre)",
      "category": "fresh",
      "qty": 2,
      "price": 260,
      "line_total": 520
    }
  ],
  "delivery_fee": 150,
  "total": 3020
}
```

The `phone` field uses R3 display masking only. The `note` field uses R4/R5 labels such as `[PHONE]`, `[CNIC]`, `[EMAIL]` and `[CARD]`; these are separate masking forms.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `mask_pii(text)` | text | Same text with `[PHONE]`, `[CNIC]`, `[EMAIL]`, `[CARD]` labels inside note text | R4, R5 |
| `check_input(text)` | a customer message | `"empty"`, `"too_long"`, `"jailbreak"`, or `None` | G1, G2; defined in the contract, implemented and tested in Feature 3 |
| `normalize_order_id(text)` | text | `"QB-1001"` or `None` | R1 |
| `Store(data_dir="data", today=None)` | data folder and optional date text | New store with its own empty tickets, refunds and counters | R18 |
| `store.get_order(order_id)` | order ID in any form | Section 4 order dict with R3 phone display masking and R4/R5 note labels, or `None` | R1-R5 |
| `store.find_products(query)` | text | Up to 5 product dicts with `sku`, `name`, `category`, `price`, `in_stock` | R6 |
| `store.check_refund(order_id, sku, reason)` | order ID, SKU, reason | `{"eligible": bool, "amount": int, "message": str}`; amount 0 when not eligible | R7-R13 |
| `store.issue_refund(order_id, sku, reason)` | order ID, SKU, reason | `{"ok": True, "refund_id": "RF-0001", "amount": int}` or `{"ok": False, "error": str}` | R7-R14 |
| `store.create_ticket(summary, category, priority, order_id=None)` | summary, category, priority, optional order ID | `{"ok": True, "ticket_id": "T-0001"}` or `{"ok": False, "error": str}` | R15-R17 |
| `store.list_tickets()` | none | List of ticket dicts with `ticket_id`, `summary`, `category`, `priority`, `order_id` | R17, R18 |
| `store.list_refunds()` | none | List of refund dicts with `refund_id`, `order_id`, `sku`, `reason`, `amount` | R14, R18 |

## 5. Screens
No terminal screen or chat output in Feature 1. Results are returned to callers as plain Python dictionaries and lists. Staff-facing chat screens come in Feature 2.

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_R1a_accepts_qb1001_and_finds_order` | R1-a | `tests/test_store.py` |
| `test_R1b_accepts_spaces_and_hash_prefix` | R1-b | `tests/test_store.py` |
| `test_R1c_rejects_non_numeric_order_id` | R1-c | `tests/test_store.py` |
| `test_R2a_order_fields_match_QB_1001` | R2-a | `tests/test_store.py` |
| `test_R2b_item_fields_and_line_totals_match_QB_1001` | R2-b | `tests/test_store.py` |
| `test_R2c_plain_QB_1003_note_is_unchanged` | R2-c | `tests/test_store.py` |
| `test_R2d_unknown_order_returns_none` | R2-d | `tests/test_store.py` |
| `test_R3a_QB_1001_phone_is_masked` | R3-a | `tests/test_store.py` |
| `test_R4a_QB_1018_note_phone_is_masked` | R4-a | `tests/test_store.py` |
| `test_R4b_QB_1025_note_email_is_masked` | R4-b | `tests/test_store.py` |
| `test_R5a_phone_in_QB_1018_note_becomes_label` | R5-a | `tests/test_store.py` |
| `test_R5b_email_in_QB_1025_note_becomes_label` | R5-b | `tests/test_store.py` |
| `test_R5c_note_without_pii_is_unchanged` | R5-c | `tests/test_store.py` |
| `test_R5d_all_pii_labels_are_applied` | R5-d | `tests/test_store.py` |
| `test_R6a_search_milk_finds_F_102` | R6-a | `tests/test_store.py` |
| `test_R6b_search_is_case_insensitive` | R6-b | `tests/test_store.py` |
| `test_R6c_empty_search_finds_nothing` | R6-c | `tests/test_store.py` |
| `test_R6d_search_returns_at_most_five` | R6-d | `tests/test_store.py` |
| `test_R7a_delivered_order_passes_status_check` | R7-a | `tests/test_store.py` |
| `test_R7b_out_for_delivery_order_is_refused` | R7-b | `tests/test_store.py` |
| `test_R8a_lowercase_sku_on_order_is_found` | R8-a | `tests/test_store.py` |
| `test_R8b_sku_not_on_order_is_refused` | R8-b | `tests/test_store.py` |
| `test_R9a_Wrong_item_is_normalized_and_accepted` | R9-a | `tests/test_store.py` |
| `test_R9b_wrong_item_with_dash_is_normalized` | R9-b | `tests/test_store.py` |
| `test_R9c_unknown_reason_is_refused` | R9-c | `tests/test_store.py` |
| `test_R10a_general_reasons_fit_every_category` | R10-a | `tests/test_store.py` |
| `test_R10b_expired_fits_only_fresh_and_grocery` | R10-b | `tests/test_store.py` |
| `test_R10c_not_working_fits_only_electronics` | R10-c | `tests/test_store.py` |
| `test_R10d_changed_mind_fits_only_grocery_and_household` | R10-d | `tests/test_store.py` |
| `test_R11a_fresh_day_1_is_allowed` | R11-a | `tests/test_store.py` |
| `test_R11b_fresh_day_2_is_too_late` | R11-b | `tests/test_store.py` |
| `test_R11c_non_fresh_day_7_is_allowed` | R11-c | `tests/test_store.py` |
| `test_R11d_non_fresh_day_8_is_too_late` | R11-d | `tests/test_store.py` |
| `test_R12a_refund_amount_excludes_delivery_fee` | R12-a | `tests/test_store.py` |
| `test_R12b_grocery_line_amount_excludes_order_total` | R12-b | `tests/test_store.py` |
| `test_R13a_same_item_line_cannot_be_refunded_twice` | R13-a | `tests/test_store.py` |
| `test_R14a_first_refund_is_RF_0001` | R14-a | `tests/test_store.py` |
| `test_R14b_refused_attempt_does_not_consume_number` | R14-b | `tests/test_store.py` |
| `test_R14c_second_issue_is_refused_without_new_number` | R14-c | `tests/test_store.py` |
| `test_R15a_valid_ticket_with_existing_order_is_accepted` | R15-a | `tests/test_store.py` |
| `test_R15b_ticket_without_order_id_is_accepted` | R15-b | `tests/test_store.py` |
| `test_R15c_empty_and_201_char_summaries_are_refused` | R15-c | `tests/test_store.py` |
| `test_R15d_ticket_with_unknown_order_is_refused` | R15-d | `tests/test_store.py` |
| `test_R16a_valid_category_and_priority_are_accepted` | R16-a | `tests/test_store.py` |
| `test_R16b_invalid_category_or_priority_is_refused` | R16-b | `tests/test_store.py` |
| `test_R17a_ticket_numbers_start_at_T_0001` | R17-a | `tests/test_store.py` |
| `test_R18a_other_store_has_no_state` | R18-a | `tests/test_store.py` |
| `test_R18b_each_store_numbers_its_own_records` | R18-b | `tests/test_store.py` |

## 7. Risks
- R3 customer phone display masking must stay in the `phone` field as `0300-*****67`; R4/R5 PII labels belong only in note text; check R2-a, R3-a and R5-a.
- Regex masking may over-mask order IDs, dates or prices; check R5-c and R2-b with unchanged non-PII text.
- Refund rules may pass when checked but fail when issued; `store.issue_refund` must call the same full validation path as `store.check_refund`.
- Day arithmetic may be off by one; test day 0 concept through day 1, day 2, day 7 and day 8.
- Refused attempts may consume RF numbers or mark item lines as refunded; test R14-b and R14-c explicitly.
- Shared mutable state may leak between stores; test R18-a and R18-b with two `Store` instances.
