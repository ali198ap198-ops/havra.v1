"""Why, how much and by when to order: the purchase suggestions
(purchasing_service.py) with the forecast beside them.

Everything is counted from the company's own records. The pace is what was
taken the last months less what came back, and only with enough
withdrawals to go by; with a full year of history it follows how the same
weeks differed last year. The app proposes; an order is always sent by a
person.
"""

import uuid

from collections import defaultdict
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.workshop import availability
from app.workshop.common import now
from app.workshop.foresight import DEFAULT_LEAD_DAYS, USAGE_DAYS, USAGE_MIN_DAYS, USAGE_MIN_WITHDRAWALS
from app.workshop.models import (
    PartDB,
    PartReturnDB,
    PartWithdrawalDB,
    PurchaseOrderDB,
    PurchaseOrderLineDB,
    SupplierDB,
    WorkOrderBackorderDB,
    WorkOrderDB,
)
from app.workshop.purchasing_service import on_order, purchasing_service, to_order, waiting_for_orders


ZERO = Decimal("0")
# An order suggested for the pace alone lasts this long after delivery.
COVER_DAYS = 30
# A year back, a season is trusted within these limits.
SEASON_LOW, SEASON_HIGH = Decimal("0.5"), Decimal("3")
YEAR = timedelta(days=365)


def _used(db: Session, tenant_id: uuid.UUID, start: datetime, end: datetime) -> dict[uuid.UUID, tuple[Decimal, int, datetime]]:
    """Part id -> net quantity taken in the period, how many times, and the
    first time."""
    taken = db.execute(
        select(PartWithdrawalDB.part_id, func.sum(PartWithdrawalDB.quantity), func.count(),
               func.min(PartWithdrawalDB.created_at))
        .where(PartWithdrawalDB.tenant_id == tenant_id, PartWithdrawalDB.created_at >= start,
               PartWithdrawalDB.created_at < end)
        .group_by(PartWithdrawalDB.part_id)
    ).all()
    back = dict(db.execute(
        select(PartReturnDB.part_id, func.sum(PartReturnDB.quantity))
        .where(PartReturnDB.tenant_id == tenant_id, PartReturnDB.created_at >= start, PartReturnDB.created_at < end)
        .group_by(PartReturnDB.part_id)
    ).all())
    return {part_id: (quantity - back.get(part_id, ZERO), times, first) for part_id, quantity, times, first in taken}


def paces(db: Session, tenant_id: uuid.UUID) -> dict[uuid.UUID, dict]:
    """Part id -> what is used a day, and the season's factor when last
    year has enough to say one."""
    today = now()
    recent = _used(db, tenant_id, today - timedelta(days=USAGE_DAYS), today)
    before = _used(db, tenant_id, today - YEAR - timedelta(days=USAGE_DAYS), today - YEAR)
    ahead = _used(db, tenant_id, today - YEAR, today - YEAR + timedelta(days=USAGE_DAYS)) if before else {}
    result = {}
    for part_id, (quantity, times, first) in recent.items():
        if quantity <= 0 or times < USAGE_MIN_WITHDRAWALS:
            continue
        per_day = quantity / max((today - first).days, USAGE_MIN_DAYS)
        factor = None
        then, next_then = before.get(part_id), ahead.get(part_id)
        if (then and next_then and then[0] > 0 and next_then[0] > 0
                and min(then[1], next_then[1]) >= USAGE_MIN_WITHDRAWALS):
            factor = min(max(next_then[0] / then[0], SEASON_LOW), SEASON_HIGH).quantize(Decimal("0.1"), ROUND_HALF_UP)
            per_day *= factor
        result[part_id] = {"per_day": per_day, "season": factor if factor != 1 else None}
    return result


def _waiting_jobs(db: Session, tenant_id: uuid.UUID) -> dict[uuid.UUID, list[dict]]:
    """Part id -> the open orders that have planned it or wait for it."""
    jobs: dict[uuid.UUID, dict[uuid.UUID, dict]] = defaultdict(dict)
    rows = [(part_id, line["work_order_id"], line["order_number"], line["planned_date"], line["quantity"])
            for part_id, lines in availability.reservations(db, tenant_id).items() for line in lines]
    rows += db.execute(
        select(WorkOrderBackorderDB.part_id, WorkOrderDB.id, WorkOrderDB.order_number, WorkOrderDB.planned_date,
               func.sum(WorkOrderBackorderDB.quantity - WorkOrderBackorderDB.received_quantity))
        .join(WorkOrderDB, (WorkOrderDB.id == WorkOrderBackorderDB.work_order_id)
              & (WorkOrderDB.tenant_id == WorkOrderBackorderDB.tenant_id))
        .where(WorkOrderBackorderDB.tenant_id == tenant_id, WorkOrderBackorderDB.cancelled_at.is_(None),
               WorkOrderBackorderDB.received_quantity < WorkOrderBackorderDB.quantity)
        .group_by(WorkOrderBackorderDB.part_id, WorkOrderDB.id)
    ).all()
    for part_id, order_id, number, day, quantity in rows:
        job = jobs[part_id].setdefault(order_id, {"work_order_id": order_id, "order_number": number,
                                                  "planned_date": day, "quantity": ZERO})
        job["quantity"] += quantity
    return {part_id: sorted(found.values(), key=lambda job: (job["planned_date"] is None, str(job["planned_date"]),
                                                             job["order_number"]))
            for part_id, found in jobs.items()}


def _purchases(db: Session, tenant_id: uuid.UUID, part_ids: list[uuid.UUID]) -> tuple[dict, dict]:
    """When each part on order is expected, and what each other supplier
    last charged for it: only what has really been ordered."""
    expected: dict[uuid.UUID, object] = {}
    bought: dict[uuid.UUID, dict[uuid.UUID, dict]] = defaultdict(dict)
    for line, order, supplier in db.execute(
        select(PurchaseOrderLineDB, PurchaseOrderDB, SupplierDB)
        .join(PurchaseOrderDB, (PurchaseOrderDB.id == PurchaseOrderLineDB.purchase_order_id)
              & (PurchaseOrderDB.tenant_id == PurchaseOrderLineDB.tenant_id))
        .join(SupplierDB, (SupplierDB.id == PurchaseOrderDB.supplier_id) & (SupplierDB.tenant_id == tenant_id))
        .where(PurchaseOrderLineDB.tenant_id == tenant_id, PurchaseOrderLineDB.part_id.in_(part_ids),
               PurchaseOrderDB.status.in_(("ordered", "received")))
        .order_by(PurchaseOrderDB.ordered_at.desc().nulls_last())
    ):
        if order.status == "ordered" and line.received_quantity < line.quantity and order.expected_date:
            first = expected.get(line.part_id)
            expected[line.part_id] = min(first, order.expected_date) if first else order.expected_date
        if supplier.archived_at is None:
            bought[line.part_id].setdefault(supplier.id, {
                "supplier_id": supplier.id, "supplier_name": supplier.name, "unit_price": line.unit_price,
                "ordered_at": order.ordered_at})
    return expected, bought


def purchase_plan(db: Session, tenant_id: uuid.UUID) -> list[dict]:
    rows = {row["part_id"]: row for row in purchasing_service.suggestions(db, tenant_id)}
    pace, jobs = paces(db, tenant_id), _waiting_jobs(db, tenant_id)
    ids = list({*rows, *pace})
    if not ids:
        return []
    coming, waiting = on_order(db, tenant_id), waiting_for_orders(db, tenant_id)
    reserved = availability.reserved_totals(db, tenant_id)
    suppliers = {s.id: s.name for s in db.scalars(select(SupplierDB).where(SupplierDB.tenant_id == tenant_id))}
    today = now()
    plan = []
    for part in db.scalars(select(PartDB).where(PartDB.tenant_id == tenant_id, PartDB.id.in_(ids))
                           .options(selectinload(PartDB.balances))):
        row, each = rows.get(part.id), pace.get(part.id)
        free = part.stock_quantity - reserved.get(part.id, ZERO) - waiting.get(part.id, ZERO)
        lead = DEFAULT_LEAD_DAYS if part.lead_time_days is None else part.lead_time_days
        out_on, runs_out = None, False
        if each:
            days = min(int(max(free, ZERO) / each["per_day"]), 3650)
            out_on = (today + timedelta(days=days)).date()
            with_coming = int(max(free + coming.get(part.id, ZERO), ZERO) / each["per_day"])
            runs_out = with_coming <= lead
        if row is None:
            if not runs_out:
                continue
            quantity = to_order(part, each["per_day"] * (lead + COVER_DAYS) - free - coming.get(part.id, ZERO))
            if quantity <= 0:
                continue
            row = {
                "part_id": part.id, "article_number": part.article_number, "name": part.name, "unit": part.unit,
                "stock": part.stock_quantity, "on_order": coming.get(part.id, ZERO), "for_orders": ZERO,
                "reserved": reserved.get(part.id, ZERO), "min_level": part.min_level, "max_level": part.max_level,
                "suggested_quantity": quantity, "supplier_id": part.supplier_id,
                "supplier_name": suppliers.get(part.supplier_id),
                "supplier_article_number": part.supplier_article_number, "purchase_price": part.purchase_price,
                "lead_time_days": part.lead_time_days,
            }
        reasons = []
        if row["for_orders"] > row["on_order"]:
            reasons.append("orders_wait")
        if row["reserved"] > max(part.stock_quantity, ZERO) + row["on_order"]:
            reasons.append("reserved")
        if part.min_level is not None and free + row["on_order"] < part.min_level:
            reasons.append("below_minimum")
        if runs_out:
            reasons.append("runs_out")
        price = part.purchase_price
        plan.append({
            **row, "reasons": reasons,
            "per_week": (each["per_day"] * 7).quantize(Decimal("0.1"), ROUND_HALF_UP) if each else None,
            "season_factor": each["season"] if each else None,
            "out_on": out_on,
            "delivery_on": (today + timedelta(days=part.lead_time_days)).date() if part.lead_time_days is not None else None,
            "amount": (row["suggested_quantity"] * price).quantize(Decimal("0.01"), ROUND_HALF_UP)
            if price is not None else None,
            "jobs": jobs.get(part.id, []),
            "min_order_quantity": part.min_order_quantity, "discontinued": part.discontinued,
            "replacement_number": part.replacement_number,
        })
    expected, bought = _purchases(db, tenant_id, [row["part_id"] for row in plan])
    for row in plan:
        row["expected_on"] = expected.get(row["part_id"])
        row["other_suppliers"] = [each for supplier_id, each in bought.get(row["part_id"], {}).items()
                                  if supplier_id != row["supplier_id"]][:3]
    return sorted(plan, key=lambda row: ((row["supplier_name"] or "\uffff").upper(), row["article_number"]))
