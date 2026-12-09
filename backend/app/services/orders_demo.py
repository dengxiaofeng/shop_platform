"""Insert demonstration orders when the orders table is empty."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select

from app.extensions import db
from app.models.entities import Order, OrderItem, Platform, PlatformAccount


def seed_demo_orders() -> int:
    existing = db.session.scalar(select(func.count(Order.id))) or 0
    if existing:
        return 0

    account = db.session.scalar(
        select(PlatformAccount).join(Platform).where(PlatformAccount.status == "enabled").limit(1)
    )
    if account is None:
        platform = db.session.scalar(select(Platform).where(Platform.code == "fen95"))
        if platform is None:
            platform = Platform(
                code="fen95",
                name="95分",
                capabilities={"mode": "manual", "orders": True},
                enabled=True,
            )
            db.session.add(platform)
            db.session.flush()
        account = PlatformAccount(
            platform_id=platform.id,
            external_shop_id="demo-shop-001",
            shop_name="演示旗舰店",
            status="enabled",
            currency="CNY",
            market="CN",
            health_status="healthy",
        )
        db.session.add(account)
        db.session.flush()

    samples = [
        ("ORD-DEMO-1001", "unpaid", "unfulfilled", "none", "12800.0000", None),
        ("ORD-DEMO-1002", "paid", "pending_shipment", "none", "8600.0000", "paid"),
        ("ORD-DEMO-1003", "paid", "shipped", "none", "15200.0000", "paid"),
        ("ORD-DEMO-1004", "paid", "completed", "none", "9900.0000", "paid"),
        ("ORD-DEMO-1005", "paid", "pending_shipment", "requested", "7300.0000", "paid"),
        ("ORD-DEMO-1006", "paid", "inventory_conflict", "none", "6400.0000", "paid"),
    ]
    created = 0
    for idx, (order_no, payment, fulfillment, aftersale, amount, paid_flag) in enumerate(samples, start=1):
        order = Order(
            account_id=account.id,
            external_order_id=f"ext-{order_no}",
            order_no=order_no,
            buyer_name_masked=f"买*{(idx % 3) + 1}",
            buyer_contact_masked="138****0000",
            payment_status=payment,
            fulfillment_status=fulfillment,
            aftersale_status=aftersale,
            amount=Decimal(amount),
            currency="CNY",
        )
        if paid_flag:
            from app.common.time import utcnow

            order.paid_at = utcnow()
        db.session.add(order)
        db.session.flush()
        db.session.add(
            OrderItem(
                order_id=order.id,
                external_line_id=f"line-{idx}",
                quantity=1,
                unit_price=Decimal(amount),
                currency="CNY",
                snapshot={
                    "title": ["Chanel 经典方胖子", "LV Speedy 25", "Hermès 丝巾", "Gucci 马衔扣包"][idx % 4],
                    "sku_code": f"SKU-DEMO-{idx}",
                    "order_remark": "请工作日送达" if idx % 2 == 0 else "",
                    "shipping_address": f"上海市浦东新区世纪大道 {100 + idx} 号",
                },
            )
        )
        created += 1
    return created