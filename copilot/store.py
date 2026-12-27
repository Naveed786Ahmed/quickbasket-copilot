"""Plain-Python store rules for the QuickBasket support copilot."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from contextlib import closing
from datetime import date
from pathlib import Path

from copilot.config import store_today
from copilot.safety import mask_pii

VALID_REFUND_REASONS = frozenset(
    {"damaged", "wrong_item", "missing", "expired", "not_working", "changed_mind"}
)
GENERAL_REFUND_REASONS = frozenset({"damaged", "wrong_item", "missing"})
TICKET_CATEGORIES = frozenset(
    {
        "order_status",
        "refund",
        "delivery_problem",
        "product_question",
        "complaint",
        "other",
    }
)
TICKET_PRIORITIES = frozenset({"low", "normal", "high", "urgent"})


def _normalize_sku(sku: object) -> str:
    """Return the case-insensitive lookup form of a SKU."""
    return sku.strip().upper() if isinstance(sku, str) else ""


def _normalize_reason(reason: object) -> str:
    """Return the canonical form of a customer-written refund reason."""
    if not isinstance(reason, str):
        return ""
    return re.sub(r"[\s\-]+", "_", reason.strip().lower())


def _integer_value(value: object) -> int:
    """Return an integer from store data, or zero for an invalid value."""
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value


def _parse_iso_date(value: object) -> date | None:
    """Return an ISO date value, or None when it cannot be parsed."""
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _refused_refund(message: str) -> dict[str, object]:
    """Return the contract result for a refused refund check."""
    return {"eligible": False, "amount": 0, "message": message}


def _parse_prefixed_number(value: object, prefix: str) -> int:
    """Return numeric suffix for IDs like RF-0001 or T-0001, else 0."""
    if not isinstance(value, str) or not value.startswith(prefix):
        return 0
    suffix = value[len(prefix) :]
    return int(suffix) if suffix.isdigit() else 0


class Store:
    """A QuickBasket store with instance-owned state and optional SQLite persistence."""

    def __init__(
        self,
        data_dir: str | Path = "data",
        today: str | None = None,
        db_path: str | Path | None = None,
    ) -> None:
        root = Path(data_dir)
        self.today: str = store_today() if today is None else today
        self._db_target: str | None = None
        self._mem_conn: sqlite3.Connection | None = None
        self._db_lock = threading.Lock()
        if db_path is not None:
            raw_db = str(db_path)
            if raw_db == ":memory:":
                self._db_target = ":memory:"
                self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
            else:
                resolved = Path(db_path)
                resolved.parent.mkdir(parents=True, exist_ok=True)
                self._db_target = str(resolved)

        self._orders: dict[str, dict[str, object]] = {}
        self._products_by_sku: dict[str, dict[str, object]] = {}
        self._products: list[dict[str, object]] = []
        self._refunds: list[dict[str, object]] = []
        self._refunded_lines: set[tuple[str, str]] = set()
        self._refund_count = 0
        self._tickets: list[dict[str, object]] = []
        self._ticket_count = 0

        orders_data = json.loads((root / "orders.json").read_text(encoding="utf-8"))
        products_data = json.loads((root / "products.json").read_text(encoding="utf-8"))
        if not isinstance(orders_data, list) or not isinstance(products_data, list):
            raise ValueError("Store data files must contain JSON lists.")

        for product in products_data:
            if not isinstance(product, dict):
                continue
            sku = product.get("sku")
            if isinstance(sku, str):
                self._products_by_sku[sku] = product
                self._products.append(
                    {
                        "sku": sku,
                        "name": product.get("name", ""),
                        "category": product.get("category", ""),
                        "price": product.get("price", 0),
                        "in_stock": bool(product.get("in_stock", False)),
                    }
                )

        for order in orders_data:
            if not isinstance(order, dict):
                continue
            order_id = order.get("order_id")
            if isinstance(order_id, str):
                self._orders[order_id] = order

        if self._db_target is not None:
            self._init_db()

    def _run_db(self, fn):
        """Execute a callable against the instance SQLite connection safely."""
        if self._mem_conn is not None:
            with self._db_lock:
                with self._mem_conn:
                    return fn(self._mem_conn)
        assert self._db_target is not None
        with self._db_lock:
            with closing(sqlite3.connect(self._db_target)) as conn:
                with conn:
                    return fn(conn)

    def _init_db(self) -> None:
        """Create Phase 1 persistence tables and reload existing records."""

        def _setup(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS store_refunds (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    refund_id TEXT UNIQUE NOT NULL,
                    order_id TEXT NOT NULL,
                    sku TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    UNIQUE(order_id, sku)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS store_tickets (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticket_id TEXT UNIQUE NOT NULL,
                    summary TEXT NOT NULL,
                    category TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    order_id TEXT
                )
                """
            )
            refund_rows = conn.execute(
                "SELECT seq, refund_id, order_id, sku, reason, amount FROM store_refunds ORDER BY seq ASC"
            ).fetchall()
            for seq, refund_id, order_id, sku, reason, amount in refund_rows:
                self._refunds.append(
                    {
                        "refund_id": refund_id,
                        "order_id": order_id,
                        "sku": sku,
                        "reason": reason,
                        "amount": amount,
                    }
                )
                self._refunded_lines.add((order_id, _normalize_sku(sku)))
                self._refund_count = max(
                    self._refund_count,
                    int(seq),
                    _parse_prefixed_number(refund_id, "RF-"),
                )

            ticket_rows = conn.execute(
                "SELECT seq, ticket_id, summary, category, priority, order_id FROM store_tickets ORDER BY seq ASC"
            ).fetchall()
            for seq, ticket_id, summary, category, priority, order_id in ticket_rows:
                self._tickets.append(
                    {
                        "ticket_id": ticket_id,
                        "summary": summary,
                        "category": category,
                        "priority": priority,
                        "order_id": order_id,
                    }
                )
                self._ticket_count = max(
                    self._ticket_count,
                    int(seq),
                    _parse_prefixed_number(ticket_id, "T-"),
                )

        self._run_db(_setup)

    def get_order(self, order_id: object) -> dict[str, object] | None:
        """Return the section 4 order dictionary, or None for an unknown ID."""
        normalized = normalize_order_id(order_id)
        if normalized is None:
            return None
        order = self._orders.get(normalized)
        if order is None:
            return None

        raw_phone = order.get("phone", "")
        phone_digits = (
            "".join(char for char in raw_phone if char.isdigit())
            if isinstance(raw_phone, str)
            else ""
        )
        if len(phone_digits) >= 6:
            phone = f"{phone_digits[:4]}-{'*' * (len(phone_digits) - 6)}{phone_digits[-2:]}"
        else:
            phone = raw_phone if isinstance(raw_phone, str) else ""

        items: list[dict[str, object]] = []
        raw_items = order.get("items", [])
        if isinstance(raw_items, list):
            for raw_item in raw_items:
                if not isinstance(raw_item, dict):
                    continue
                sku = raw_item.get("sku", "")
                raw_qty = raw_item.get("qty", 0)
                raw_price = raw_item.get("price", 0)
                qty = raw_qty if isinstance(raw_qty, int) else 0
                price = raw_price if isinstance(raw_price, int) else 0
                product = self._products_by_sku.get(sku, {}) if isinstance(sku, str) else {}
                items.append(
                    {
                        "sku": sku,
                        "name": product.get("name", ""),
                        "category": product.get("category", ""),
                        "qty": qty,
                        "price": price,
                        "line_total": qty * price,
                    }
                )

        return {
            "order_id": order.get("order_id", normalized),
            "customer_name": order.get("customer_name", ""),
            "phone": phone,
            "area": order.get("area", ""),
            "note": mask_pii(order.get("note", "")),
            "status": order.get("status", ""),
            "placed_on": order.get("placed_on", ""),
            "delivered_on": order.get("delivered_on"),
            "items": items,
            "delivery_fee": order.get("delivery_fee", 0),
            "total": order.get("total", 0),
        }

    def find_products(self, query: object) -> list[dict[str, object]]:
        """Return up to five products whose name or SKU contains the query."""
        if not isinstance(query, str):
            return []
        needle = query.strip().lower()
        if not needle:
            return []

        matches: list[dict[str, object]] = []
        for product in self._products:
            name = str(product.get("name", ""))
            sku = str(product.get("sku", ""))
            if needle in name.lower() or needle in sku.lower():
                matches.append(dict(product))
                if len(matches) == 5:
                    break
        return matches

    def _catalog_product(self, sku: str) -> dict[str, object] | None:
        """Return the catalogue product for a SKU, ignoring letter case."""
        wanted = sku.strip().upper()
        for product in self._products:
            if str(product.get("sku", "")).upper() == wanted:
                return product
        return None

    def _validate_refund(
        self, order_id: object, sku: object, reason: object
    ) -> tuple[dict[str, object], tuple[str, str, str, int] | None]:
        """Run the shared refund rules and return the result with issue context."""
        normalized_order_id = normalize_order_id(order_id)
        order = self._orders.get(normalized_order_id) if normalized_order_id else None
        if order is None:
            return _refused_refund("order not found"), None

        status = str(order.get("status", "")).lower()
        if status != "delivered":
            return _refused_refund("order was not delivered"), None

        normalized_sku = _normalize_sku(sku)
        if not normalized_sku:
            return _refused_refund("sku is not on this order"), None

        line: dict[str, object] | None = None
        raw_items = order.get("items", [])
        if isinstance(raw_items, list):
            for item in raw_items:
                if isinstance(item, dict) and _normalize_sku(item.get("sku")) == normalized_sku:
                    line = item
                    break
        if line is None:
            return _refused_refund("sku is not on this order"), None
        if (normalized_order_id, normalized_sku) in self._refunded_lines:
            return _refused_refund("this item line was already refunded"), None

        product = self._catalog_product(normalized_sku)
        category = str(product.get("category", "")).lower() if product is not None else ""
        if not category:
            return _refused_refund("sku is not in the catalogue"), None

        normalized_reason = _normalize_reason(reason)
        if normalized_reason not in VALID_REFUND_REASONS:
            return _refused_refund("unknown refund reason"), None
        if normalized_reason in GENERAL_REFUND_REASONS:
            pass
        elif normalized_reason == "expired" and category not in {"fresh", "grocery"}:
            return _refused_refund("reason does not match item category"), None
        elif normalized_reason == "not_working" and category != "electronics":
            return _refused_refund("reason does not match item category"), None
        elif normalized_reason == "changed_mind" and category not in {"grocery", "household"}:
            return _refused_refund("reason does not match item category"), None

        today = _parse_iso_date(self.today)
        delivered_on = _parse_iso_date(order.get("delivered_on"))
        if today is None or delivered_on is None:
            return _refused_refund("delivery date is not available"), None
        days_since_delivery = (today - delivered_on).days
        limit_days = 1 if category == "fresh" else 7
        if days_since_delivery < 0:
            return _refused_refund("refund window has not started"), None
        if days_since_delivery > limit_days:
            return _refused_refund("refund window has passed"), None

        qty = _integer_value(line.get("qty"))
        price = _integer_value(line.get("price"))
        amount = qty * price
        canonical_sku = line.get("sku")
        if not isinstance(canonical_sku, str):
            canonical_sku = normalized_sku
        return (
            {"eligible": True, "amount": amount, "message": "refund is available"},
            (normalized_order_id, canonical_sku, normalized_reason, amount),
        )

    def check_refund(self, order_id: object, sku: object, reason: object) -> dict[str, object]:
        """Return whether the refund rules allow this order line and its amount."""
        result, _ = self._validate_refund(order_id, sku, reason)
        return result

    def issue_refund(self, order_id: object, sku: object, reason: object) -> dict[str, object]:
        """Issue a refund after re-running every rule, or explain why it is refused."""
        result, context = self._validate_refund(order_id, sku, reason)
        if result["eligible"] is not True or context is None:
            return {"ok": False, "error": str(result["message"])}

        normalized_order_id, canonical_sku, normalized_reason, amount = context
        normalized_line = (normalized_order_id, _normalize_sku(canonical_sku))

        if self._db_target is not None:
            def _persist_refund(conn: sqlite3.Connection) -> tuple[bool, str]:
                existing = conn.execute(
                    "SELECT 1 FROM store_refunds WHERE order_id = ? AND UPPER(sku) = ? LIMIT 1",
                    (normalized_order_id, normalized_line[1]),
                ).fetchone()
                if existing is not None:
                    return False, "this item line was already refunded"
                max_seq = conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) FROM store_refunds"
                ).fetchone()[0]
                next_num = max(self._refund_count, int(max_seq)) + 1
                new_refund_id = f"RF-{next_num:04d}"
                conn.execute(
                    """
                    INSERT INTO store_refunds (refund_id, order_id, sku, reason, amount)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (new_refund_id, normalized_order_id, canonical_sku, normalized_reason, amount),
                )
                return True, new_refund_id

            try:
                inserted, payload = self._run_db(_persist_refund)
            except sqlite3.IntegrityError:
                return {"ok": False, "error": "this item line was already refunded"}
            if not inserted:
                return {"ok": False, "error": payload}
            refund_id = payload
            self._refund_count = max(self._refund_count + 1, _parse_prefixed_number(refund_id, "RF-"))
        else:
            self._refund_count += 1
            refund_id = f"RF-{self._refund_count:04d}"

        self._refunds.append(
            {
                "refund_id": refund_id,
                "order_id": normalized_order_id,
                "sku": canonical_sku,
                "reason": normalized_reason,
                "amount": amount,
            }
        )
        self._refunded_lines.add(normalized_line)
        return {"ok": True, "refund_id": refund_id, "amount": amount}

    def list_refunds(self) -> list[dict[str, object]]:
        """Return copies of the refunds recorded by this store."""
        return [dict(refund) for refund in self._refunds]

    def create_ticket(
        self,
        summary: object,
        category: object,
        priority: object,
        order_id: object = None,
    ) -> dict[str, object]:
        """Create a validated support ticket with a store-local ticket number."""
        if not isinstance(summary, str) or not 1 <= len(summary) <= 200:
            return {"ok": False, "error": "summary must be 1 to 200 characters"}
        if not isinstance(category, str) or category not in TICKET_CATEGORIES:
            return {"ok": False, "error": "unknown ticket category"}
        if not isinstance(priority, str) or priority not in TICKET_PRIORITIES:
            return {"ok": False, "error": "unknown ticket priority"}

        stored_order_id: str | None = None
        if order_id is not None:
            normalized_order_id = normalize_order_id(order_id)
            if normalized_order_id is None or normalized_order_id not in self._orders:
                return {"ok": False, "error": "order not found"}
            stored_order_id = normalized_order_id

        if self._db_target is not None:
            def _persist_ticket(conn: sqlite3.Connection) -> str:
                max_seq = conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) FROM store_tickets"
                ).fetchone()[0]
                next_num = max(self._ticket_count, int(max_seq)) + 1
                new_ticket_id = f"T-{next_num:04d}"
                conn.execute(
                    """
                    INSERT INTO store_tickets (ticket_id, summary, category, priority, order_id)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (new_ticket_id, summary, category, priority, stored_order_id),
                )
                return new_ticket_id

            ticket_id = self._run_db(_persist_ticket)
            self._ticket_count = max(self._ticket_count + 1, _parse_prefixed_number(ticket_id, "T-"))
        else:
            self._ticket_count += 1
            ticket_id = f"T-{self._ticket_count:04d}"

        self._tickets.append(
            {
                "ticket_id": ticket_id,
                "summary": summary,
                "category": category,
                "priority": priority,
                "order_id": stored_order_id,
            }
        )
        return {"ok": True, "ticket_id": ticket_id}

    def list_tickets(self) -> list[dict[str, object]]:
        """Return copies of the tickets recorded by this store."""
        return [dict(ticket) for ticket in self._tickets]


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
