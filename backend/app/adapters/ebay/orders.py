"""eBay Fulfillment 订单 → order_sync 通用结构。"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any


def _money_cents(amount: Any) -> int:
    if not isinstance(amount, dict):
        return 0
    try:
        value = Decimal(str(amount.get("value") or "0"))
    except (InvalidOperation, TypeError):
        return 0
    return int((value * Decimal(100)).quantize(Decimal("1")))


def _currency(amount: Any, fallback: str = "USD") -> str:
    if isinstance(amount, dict):
        code = str(amount.get("currency") or "").strip().upper()
        if code:
            return code
    return fallback


def ebay_filter_datetime(value: str | None) -> str | None:
    """将游标转为 eBay filter 用的 UTC 时间戳（毫秒三位）。"""
    text = str(value or "").strip()
    if not text:
        return None
    if text.isdigit():
        try:
            seconds = int(text)
        except ValueError:
            return None
        dt = datetime.fromtimestamp(seconds, tz=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = parsed.astimezone(timezone.utc)
    return parsed.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _shipping_address(remote: dict[str, Any]) -> str:
    instructions = remote.get("fulfillmentStartInstructions")
    if not isinstance(instructions, list):
        return ""
    for block in instructions:
        if not isinstance(block, dict):
            continue
        shipping = block.get("shippingStep") if isinstance(block.get("shippingStep"), dict) else {}
        ship_to = shipping.get("shipTo") if isinstance(shipping.get("shipTo"), dict) else {}
        contact = ship_to.get("contactAddress") if isinstance(ship_to.get("contactAddress"), dict) else {}
        parts = [
            contact.get("addressLine1"),
            contact.get("addressLine2"),
            contact.get("city"),
            contact.get("stateOrProvince"),
            contact.get("postalCode"),
            contact.get("countryCode"),
        ]
        joined = ", ".join(str(part).strip() for part in parts if part not in (None, ""))
        if joined:
            return joined
    return ""


def _buyer_name(remote: dict[str, Any]) -> str | None:
    buyer = remote.get("buyer") if isinstance(remote.get("buyer"), dict) else {}
    for key in ("username", "fullName"):
        text = str(buyer.get(key) or "").strip()
        if text:
            return text
    instructions = remote.get("fulfillmentStartInstructions")
    if isinstance(instructions, list):
        for block in instructions:
            if not isinstance(block, dict):
                continue
            shipping = block.get("shippingStep") if isinstance(block.get("shippingStep"), dict) else {}
            ship_to = shipping.get("shipTo") if isinstance(shipping.get("shipTo"), dict) else {}
            text = str(ship_to.get("fullName") or "").strip()
            if text:
                return text
    return None


def map_ebay_order_status(remote: dict[str, Any]) -> tuple[str, str]:
    cancel = remote.get("cancelStatus") if isinstance(remote.get("cancelStatus"), dict) else {}
    if str(cancel.get("cancelState") or "").upper() == "CANCELED":
        return "cancelled", "cancelled"

    payment = str(remote.get("orderPaymentStatus") or "").upper()
    fulfillment = str(remote.get("orderFulfillmentStatus") or "").upper()
    if payment in {"FAILED"}:
        return "unpaid", "unfulfilled"
    if payment in {"PENDING", "PARTIALLY_REFUNDED"}:
        paid = "paid" if payment == "PARTIALLY_REFUNDED" else "unpaid"
        return paid, "unfulfilled"
    if fulfillment == "FULFILLED":
        return "paid", "completed"
    if fulfillment == "IN_PROGRESS":
        return "paid", "shipped"
    if payment == "PAID":
        return "paid", "pending_shipment"
    return "unpaid", "unfulfilled"


def normalize_ebay_order(remote: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(remote, dict):
        return None
    order_id = str(remote.get("orderId") or "").strip()
    if not order_id:
        return None
    legacy = str(remote.get("legacyOrderId") or "").strip()
    order_no = legacy or order_id
    pricing = remote.get("pricingSummary") if isinstance(remote.get("pricingSummary"), dict) else {}
    total_obj = pricing.get("total") or pricing.get("priceSubtotal") or {}
    currency = _currency(total_obj)
    payment_status, fulfillment_status = map_ebay_order_status(remote)
    items: list[dict[str, Any]] = []
    for index, line in enumerate(remote.get("lineItems") or []):
        if not isinstance(line, dict):
            continue
        sku = str(line.get("sku") or line.get("legacyItemId") or "").strip()
        cost = line.get("lineItemCost") or line.get("discountedLineItemCost") or {}
        try:
            qty = max(1, int(line.get("quantity") or 1))
        except (TypeError, ValueError):
            qty = 1
        unit_cents = _money_cents(cost)
        if qty > 1 and unit_cents:
            unit_cents = int(unit_cents / qty)
        items.append(
            {
                "skuCode": sku,
                "title": str(line.get("title") or "").strip() or sku or f"Line {index + 1}",
                "quantity": qty,
                "price": unit_cents,
                "cover": "",
                "productId": str(line.get("lineItemId") or "").strip(),
            }
        )
    if not items:
        items.append(
            {
                "skuCode": "",
                "title": order_no,
                "quantity": 1,
                "price": _money_cents(total_obj),
                "cover": "",
                "productId": order_id,
            }
        )
    paid_at = None
    payment_summary = remote.get("paymentSummary") if isinstance(remote.get("paymentSummary"), dict) else {}
    payments = payment_summary.get("payments")
    if isinstance(payments, list):
        for payment in payments:
            if isinstance(payment, dict) and str(payment.get("paymentStatus") or "").upper() == "PAID":
                paid_at = payment.get("paymentDate") or paid_at
    return {
        "id": order_id,
        "no": order_no,
        "status": "ship" if fulfillment_status == "pending_shipment" else ("done" if fulfillment_status == "completed" else "pay"),
        "payment_status": payment_status,
        "fulfillment_status": fulfillment_status,
        "total": _money_cents(total_obj),
        "currency": currency,
        "createdAt": remote.get("creationDate"),
        "paidAt": paid_at,
        "buyer": _buyer_name(remote),
        "phone": None,
        "remark": "",
        "shipping_address": _shipping_address(remote),
        "items": items,
        "ebay": {
            "legacy_order_id": legacy or None,
            "last_modified_date": remote.get("lastModifiedDate"),
            "sales_record_reference": remote.get("salesRecordReference"),
        },
    }