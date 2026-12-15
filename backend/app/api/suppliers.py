"""供应商档案：采购供应商的维护与选择。"""

from __future__ import annotations

from typing import Any

from flask import Blueprint, g, request
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app.common.auth import permission_required
from app.common.response import fail, ok
from app.extensions import db
from app.models.entities import ProcurementOrder, Supplier
from app.services.tracing import record_event

SUPPLIER_STATUS_LABELS = {"active": "启用", "disabled": "停用"}
SUPPLIER_STATUSES = set(SUPPLIER_STATUS_LABELS)
PAGE_SIZE = 20
MAX_NAME = 128
MAX_CONTACT = 64
MAX_PHONE = 64
MAX_REMARK = 500


def _actor_id() -> int | None:
    return getattr(g, "current_user_id", None)


def _serialize_supplier(supplier: Supplier, order_count: int = 0) -> dict:
    return {
        "id": supplier.id,
        "name": supplier.name,
        "contact": supplier.contact,
        "phone": supplier.phone,
        "status": supplier.status,
        "status_label": SUPPLIER_STATUS_LABELS.get(supplier.status, supplier.status),
        "remark": supplier.remark,
        "order_count": int(order_count or 0),
        "created_at": supplier.created_at.isoformat() if supplier.created_at else None,
        "updated_at": supplier.updated_at.isoformat() if supplier.updated_at else None,
    }


def _clean_optional(raw: Any, limit: int, label: str) -> tuple[str | None, str | None]:
    text = str(raw or "").strip() or None
    if text is not None and len(text) > limit:
        return None, f"{label}不能超过 {limit} 字"
    return text, None


def _clean_name(raw: Any) -> tuple[str | None, str | None]:
    name = str(raw or "").strip()
    if not name:
        return None, "请填写供应商名称"
    if len(name) > MAX_NAME:
        return None, "供应商名称过长"
    return name, None


def register_supplier_routes(bp: Blueprint) -> None:
    @bp.get("/suppliers")
    @permission_required("menu.suppliers", "menu.procurement", mode="any")
    def list_suppliers():
        try:
            page = max(1, int(request.args.get("page", "1")))
        except ValueError:
            return fail("页码无效", 42201, 422)
        page = min(page, 100000)
        query = request.args.get("q", "").strip()[:100]
        status = request.args.get("status", "all")
        if status not in {"all", *SUPPLIER_STATUSES}:
            return fail("供应商状态无效", 42201, 422)

        conditions = []
        if status != "all":
            conditions.append(Supplier.status == status)
        if query:
            conditions.append(
                or_(
                    Supplier.name.like(f"%{query}%"),
                    Supplier.contact.like(f"%{query}%"),
                    Supplier.phone.like(f"%{query}%"),
                )
            )

        order_counts = (
            select(
                ProcurementOrder.supplier_id.label("supplier_id"),
                func.count(ProcurementOrder.id).label("order_count"),
            )
            .where(ProcurementOrder.supplier_id.is_not(None))
            .group_by(ProcurementOrder.supplier_id)
            .subquery()
        )
        total = db.session.scalar(
            select(func.count(Supplier.id)).where(*conditions)
        ) or 0
        rows = db.session.execute(
            select(Supplier, func.coalesce(order_counts.c.order_count, 0))
            .outerjoin(order_counts, order_counts.c.supplier_id == Supplier.id)
            .where(*conditions)
            .order_by(Supplier.created_at.desc(), Supplier.id.desc())
            .limit(PAGE_SIZE)
            .offset((page - 1) * PAGE_SIZE)
        ).all()

        return ok(
            {
                "items": [_serialize_supplier(supplier, count) for supplier, count in rows],
                "total": total,
                "page": page,
                "page_size": PAGE_SIZE,
                "summary": {
                    "total": db.session.scalar(select(func.count(Supplier.id))) or 0,
                    "active": db.session.scalar(
                        select(func.count(Supplier.id)).where(Supplier.status == "active")
                    ) or 0,
                    "disabled": db.session.scalar(
                        select(func.count(Supplier.id)).where(Supplier.status == "disabled")
                    ) or 0,
                },
            }
        )

    @bp.get("/suppliers/options")
    @permission_required("menu.suppliers", "menu.procurement", mode="any")
    def supplier_options():
        """采购单供应商选择器：只返回启用状态的供应商。"""
        query = request.args.get("q", "").strip()[:100]
        conditions = [Supplier.status == "active"]
        if query:
            conditions.append(
                or_(Supplier.name.like(f"%{query}%"), Supplier.contact.like(f"%{query}%"))
            )
        rows = db.session.scalars(
            select(Supplier)
            .where(*conditions)
            .order_by(Supplier.created_at.desc(), Supplier.id.desc())
            .limit(20)
        )
        return ok(
            {
                "items": [
                    {
                        "id": supplier.id,
                        "name": supplier.name,
                        "contact": supplier.contact,
                        "phone": supplier.phone,
                    }
                    for supplier in rows
                ]
            }
        )

    @bp.post("/suppliers")
    @permission_required("procurement.update")
    def create_supplier():
        payload = request.get_json(silent=True) or {}
        name, error = _clean_name(payload.get("name"))
        if error is not None:
            return fail(error, 42201, 422)
        contact, error = _clean_optional(payload.get("contact"), MAX_CONTACT, "联系人")
        if error is not None:
            return fail(error, 42201, 422)
        phone, error = _clean_optional(payload.get("phone"), MAX_PHONE, "联系电话")
        if error is not None:
            return fail(error, 42201, 422)
        remark, error = _clean_optional(payload.get("remark"), MAX_REMARK, "备注")
        if error is not None:
            return fail(error, 42201, 422)
        status = str(payload.get("status") or "active").strip()
        if status not in SUPPLIER_STATUSES:
            return fail("供应商状态无效", 42201, 422)
        if db.session.scalar(select(Supplier.id).where(Supplier.name == name)) is not None:
            return fail("供应商名称已存在", 40901, 409)

        supplier = Supplier(
            name=name, contact=contact, phone=phone, status=status, remark=remark
        )
        db.session.add(supplier)
        try:
            db.session.flush()
        except IntegrityError:
            db.session.rollback()
            return fail("供应商名称已存在", 40901, 409)
        record_event(
            "supplier",
            supplier.id,
            "supplier.created",
            entity_no=supplier.name,
            message=f"供应商创建：{supplier.name}",
            detail={"contact": contact, "phone": phone, "status": status},
        )
        db.session.commit()
        return ok(_serialize_supplier(supplier))

    @bp.put("/suppliers/<int:supplier_id>")
    @permission_required("procurement.update")
    def update_supplier(supplier_id: int):
        supplier = db.session.scalar(
            select(Supplier).where(Supplier.id == supplier_id).with_for_update()
        )
        if supplier is None:
            return fail("供应商不存在", 40400, 404)

        payload = request.get_json(silent=True) or {}
        changes: dict[str, Any] = {}

        if "name" in payload:
            name, error = _clean_name(payload.get("name"))
            if error is not None:
                return fail(error, 42201, 422)
            duplicated = db.session.scalar(
                select(Supplier.id).where(Supplier.name == name, Supplier.id != supplier.id)
            )
            if duplicated is not None:
                return fail("供应商名称已存在", 40901, 409)
            if name != supplier.name:
                changes["name"] = name
            supplier.name = name

        for field, limit, label in (
            ("contact", MAX_CONTACT, "联系人"),
            ("phone", MAX_PHONE, "联系电话"),
            ("remark", MAX_REMARK, "备注"),
        ):
            if field in payload:
                value, error = _clean_optional(payload.get(field), limit, label)
                if error is not None:
                    return fail(error, 42201, 422)
                if value != getattr(supplier, field):
                    changes[field] = value
                setattr(supplier, field, value)

        if "status" in payload:
            status = str(payload.get("status") or "").strip()
            if status not in SUPPLIER_STATUSES:
                return fail("供应商状态无效", 42201, 422)
            if status != supplier.status:
                changes["status"] = status
            supplier.status = status

        if changes:
            record_event(
                "supplier",
                supplier.id,
                "supplier.updated",
                entity_no=supplier.name,
                message=f"供应商更新：{supplier.name}",
                detail=changes,
            )
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return fail("供应商名称已存在", 40901, 409)
        return ok(_serialize_supplier(supplier))
