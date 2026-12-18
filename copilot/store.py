"""Plain-Python store rules for the QuickBasket support copilot."""

from __future__ import annotations

import json
import re
from pathlib import Path

from copilot.config import store_today
from copilot.safety import mask_pii


class Store:
    """An in-memory QuickBasket store with state owned by the instance."""

    def __init__(self, data_dir: str | Path = "data", today: str | None = None) -> None:
        root = Path(data_dir)
        self.today: str = store_today() if today is None else today
        self._orders: dict[str, dict[str, object]] = {}
        self._products_by_sku: dict[str, dict[str, object]] = {}
        self._products: list[dict[str, object]] = []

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
