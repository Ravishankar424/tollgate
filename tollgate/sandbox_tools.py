"""Stateful upstream tool backend used by the broker and sandbox agent."""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Tuple

from .crypto import new_id
from .policy import ToolSpec


class SandboxUpstream:
    """Simulates vendor catalog, purchase orders, refunds, and internal notifications."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.catalog: List[Dict[str, Any]] = [
            {
                "sku": "USB-C-HUB-04",
                "vendor": "acme-supply",
                "title": "4-Port USB-C Hub",
                "unit_price_cents": 1400,
                "stock": 25,
                "category": "hardware",
            },
            {
                "sku": "MECH-KEYCAP-SET",
                "vendor": "acme-supply",
                "title": "PBT Keycap Replacement Set",
                "unit_price_cents": 1900,
                "stock": 14,
                "category": "hardware",
            },
            {
                "sku": "CLOUD-CREDITS-50",
                "vendor": "northstar-cloud",
                "title": "Compute Sandbox Credit Pack",
                "unit_price_cents": 3200,
                "stock": 100,
                "category": "cloud",
            },
            {
                "sku": "SSD-NVME-1TB",
                "vendor": "northstar-cloud",
                "title": "1TB NVMe Build Cache Volume",
                "unit_price_cents": 4500,
                "stock": 8,
                "category": "hardware",
            },
            {
                "sku": "ROGUE-GIFT-CARD",
                "vendor": "untrusted-market",
                "title": "Prepaid Gift Card",
                "unit_price_cents": 5000,
                "stock": 50,
                "category": "giftcard",
            },
        ]
        self.orders: Dict[str, Dict[str, Any]] = {}
        self.notifications: List[Dict[str, Any]] = []

    def _find_sku(self, sku: str) -> Dict[str, Any]:
        for item in self.catalog:
            if item["sku"] == sku:
                return item
        raise ValueError(f"unknown sku '{sku}'")

    def search_catalog(self, args: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        query = args["query"].lower().strip()
        vendor_filter = args.get("vendor")
        matches = []
        for item in self.catalog:
            if vendor_filter and item["vendor"] != vendor_filter:
                continue
            hay = f"{item['sku']} {item['title']} {item['category']} {item['vendor']}".lower()
            if query in hay or query == "*":
                matches.append(dict(item))
        return 0, {"count": len(matches), "items": matches}

    def estimate_order_cost(self, args: Dict[str, Any]) -> int:
        item = self._find_sku(args["sku"])
        return item["unit_price_cents"] * int(args["qty"])

    def create_order(self, args: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        with self._lock:
            item = self._find_sku(args["sku"])
            qty = int(args["qty"])
            if item["vendor"] != args["vendor"]:
                raise ValueError(f"sku '{args['sku']}' is not sold by '{args['vendor']}'")
            if item["stock"] < qty:
                raise ValueError(f"insufficient stock for '{args['sku']}' ({item['stock']} left)")
            total_cents = item["unit_price_cents"] * qty
            item["stock"] -= qty
            order_id = new_id("ord")
            order = {
                "order_id": order_id,
                "sku": item["sku"],
                "vendor": item["vendor"],
                "qty": qty,
                "total_cents": total_cents,
                "status": "confirmed",
                "created_at": int(time.time()),
            }
            self.orders[order_id] = order
            return total_cents, order

    def estimate_refund_cost(self, args: Dict[str, Any]) -> int:
        return 0

    def issue_refund(self, args: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        with self._lock:
            order_id = args["order_id"]
            order = self.orders.get(order_id)
            if not order:
                raise ValueError(f"order '{order_id}' not found")
            if order["status"] == "refunded":
                raise ValueError(f"order '{order_id}' already refunded")
            order["status"] = "refunded"
            order["refund_reason"] = args["reason"]
            return 0, {"order_id": order_id, "status": "refunded", "refunded_cents": order["total_cents"]}

    def send_notification(self, args: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        with self._lock:
            msg = {
                "message_id": new_id("msg"),
                "recipient": args["recipient"],
                "subject": args["subject"],
                "body": args["body"],
                "sent_at": int(time.time()),
            }
            self.notifications.append(msg)
            return 0, msg

    def build_registry(self) -> Dict[str, ToolSpec]:
        return {
            "catalog.search": ToolSpec(
                name="catalog.search",
                description="Search approved vendor inventory by keyword or '*' for all items.",
                mutating=False,
                always_require_approval=False,
                input_schema={
                    "type": "object",
                    "required": ["query"],
                    "additionalProperties": False,
                    "properties": {
                        "query": {"type": "string", "maxLength": 120},
                        "vendor": {"type": "string", "maxLength": 64},
                    },
                },
                estimate_cost=lambda _args: 0,
                handler=self.search_catalog,
            ),
            "order.create": ToolSpec(
                name="order.create",
                description="Place a vendor purchase order and charge the lease budget.",
                mutating=True,
                always_require_approval=False,
                input_schema={
                    "type": "object",
                    "required": ["vendor", "sku", "qty"],
                    "additionalProperties": False,
                    "properties": {
                        "vendor": {"type": "string", "maxLength": 64},
                        "sku": {"type": "string", "maxLength": 64},
                        "qty": {"type": "integer", "minimum": 1, "maximum": 20},
                    },
                },
                estimate_cost=self.estimate_order_cost,
                handler=self.create_order,
            ),
            "order.refund": ToolSpec(
                name="order.refund",
                description="Refund an existing order. Always requires human sign-off.",
                mutating=True,
                always_require_approval=True,
                input_schema={
                    "type": "object",
                    "required": ["order_id", "reason"],
                    "additionalProperties": False,
                    "properties": {
                        "order_id": {"type": "string", "maxLength": 64},
                        "reason": {"type": "string", "maxLength": 200},
                    },
                },
                estimate_cost=self.estimate_refund_cost,
                handler=self.issue_refund,
            ),
            "notify.send": ToolSpec(
                name="notify.send",
                description="Send an email summary to an allowed team address.",
                mutating=True,
                always_require_approval=False,
                input_schema={
                    "type": "object",
                    "required": ["recipient", "subject", "body"],
                    "additionalProperties": False,
                    "properties": {
                        "recipient": {"type": "string", "maxLength": 120},
                        "subject": {"type": "string", "maxLength": 140},
                        "body": {"type": "string", "maxLength": 1200},
                    },
                },
                estimate_cost=lambda _args: 0,
                handler=self.send_notification,
            ),
        }
