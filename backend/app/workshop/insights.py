"""Verksamhetsinsikter: the company's key figures now; and Värdet av Havra:
what the app has found over a period and what became of it.

Everything is counted from the workshop's own records when it is read.
Money is told apart and never added together: what something may be worth
(potential), what a person has put on an order (confirmed), what of that
has been invoiced, and what the economy system says is paid. A saving is
never worked out: the app cannot see what would have happened without it.
"""

import uuid

from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.security.permissions import Permission, has_permission
from app.workshop import count_risk, foresight, reports
from app.workshop.common import CLOSED_STATUSES, INTERNAL_ORDER_NUMBERS, now
from app.workshop.dependencies import WorkshopActor
from app.workshop.deviations import records, service, stock
from app.workshop.deviations.kinds import GROUPS, KINDS
from app.workshop.lots import today
from app.workshop.models import (
    DeviationDB,
    EconomyInvoiceDB,
    InvoiceBasisDB,
    PartDB,
    PurchaseOrderDB,
    PurchaseOrderLineDB,
    SetupImportRunDB,
    StockBalanceDB,
    StockMovementDB,
    WorkOrderDB,
)


ZERO = Decimal("0")
MONTH = Decimal("30.44")
# How long the accuracy and the time to approval look back.
ACCURACY_MONTHS, APPROVAL_DAYS = 12, 90
UNUSED_MONTHS = (6, 12, 24)


def months_ago(months: int) -> datetime:
    return now() - timedelta(days=round(months * MONTH))


def _unused(db: Session, tenant_id: uuid.UUID) -> list[dict]:
    """Parts in stock that nobody has taken for 6, 12 and 24 months, and
    what they cost. A part that came later than that is not counted: it has
    not had the time to be used."""
    held = (
        select(StockBalanceDB.part_id, func.sum(StockBalanceDB.quantity).label("quantity"))
        .where(StockBalanceDB.tenant_id == tenant_id).group_by(StockBalanceDB.part_id).subquery()
    )
    moved = (
        select(StockMovementDB.part_id, func.min(StockMovementDB.created_at).label("first"),
               func.max(StockMovementDB.created_at).filter(StockMovementDB.kind == "withdrawal").label("taken"))
        .where(StockMovementDB.tenant_id == tenant_id).group_by(StockMovementDB.part_id).subquery()
    )
    idle_since = func.coalesce(moved.c.taken, moved.c.first)
    rows = db.execute(
        select(idle_since, held.c.quantity, PartDB.purchase_price).select_from(PartDB)
        .join(held, held.c.part_id == PartDB.id).join(moved, moved.c.part_id == PartDB.id)
        .where(PartDB.tenant_id == tenant_id, held.c.quantity > 0)
    ).all()
    result = []
    for months in UNUSED_MONTHS:
        idle = [(quantity, price) for since, quantity, price in rows if since < months_ago(months)]
        result.append({
            "months": months, "parts": len(idle),
            "stock_value": sum((quantity * price for quantity, price in idle if price is not None), ZERO).quantize(Decimal("0.01")),
            "without_price": sum(1 for _, price in idle if price is None),
        })
    return result


def _sum(rows: list[DeviationDB], basis: str) -> Decimal:
    return sum((row.amount for row in rows if row.amount is not None and row.amount_basis == basis), ZERO)


def key_figures(db: Session, actor: WorkshopActor) -> dict:
    tenant_id = actor.tenant_id
    service.sync(db, tenant_id)
    value = reports.stock_worth(db, tenant_id)
    accuracy = count_risk.analysis(db, tenant_id, months_ago(ACCURACY_MONTHS))
    open_now = service.current(db, actor)
    in_stock = [row for row in open_now if row.kind not in service.BILLING_KINDS]

    jobs = {order.id: order for order in db.scalars(select(WorkOrderDB).where(
        WorkOrderDB.tenant_id == tenant_id, WorkOrderDB.kind == "job", WorkOrderDB.status.not_in(CLOSED_STATUSES),
        WorkOrderDB.order_number.not_in(INTERNAL_ORDER_NUMBERS)))}
    needed = foresight.needs(db, tenant_id)
    late = foresight.late_reasons(db, tenant_id, jobs, needed)
    # Only what the office has planned: what earlier jobs suggest is a guess.
    short = [need for need in needed.values()
             if need["reserved"] > max(need["stock"], ZERO) + need["on_order"]]
    spent, approved = db.execute(
        select(func.avg(func.extract("epoch", WorkOrderDB.approved_at - WorkOrderDB.completed_at)), func.count())
        .where(WorkOrderDB.tenant_id == tenant_id, WorkOrderDB.completed_at.is_not(None),
               WorkOrderDB.approved_at >= now() - timedelta(days=APPROVAL_DAYS))
    ).one()
    waiting = db.scalar(select(func.count()).where(
        WorkOrderDB.tenant_id == tenant_id, WorkOrderDB.status == "completed", WorkOrderDB.approved_at.is_(None)))

    expired, soon = [], []
    for part, lot, quantity in stock.expiring_lots(db, tenant_id):
        amount, basis = stock.value(part, quantity)
        (expired if lot.best_before < today() else soon).append(amount if basis == "purchase" else None)
    billing = service.money(db, tenant_id) if has_permission(actor.role, Permission.INVOICE) else None
    return {
        "created_at": now(),
        "history_from": db.scalar(select(func.min(StockMovementDB.created_at)).where(StockMovementDB.tenant_id == tenant_id)),
        "stock_value": value["purchase_value"], "without_purchase_price": value["without_purchase_price"],
        "accuracy_percent": accuracy["accuracy_percent"], "accuracy_lines": accuracy["lines"],
        "unused": _unused(db, tenant_id),
        "open_deviations": len(open_now),
        # At the purchase price; what may be missing on invoices is beside.
        "deviation_value": _sum(in_stock, "purchase"),
        "deviations_without_value": sum(1 for row in in_stock if row.amount is None),
        "billing": billing,
        "late_risks": len(late), "open_jobs": len(jobs),
        "short_parts": len(short),
        "short_jobs": len({line["work_order_id"] for need in short for line in need["lines"] if line["kind"] == "planned"}),
        "approval_hours": (Decimal(spent) / 3600).quantize(Decimal("0.1"), ROUND_HALF_UP) if approved else None,
        "approvals": approved, "waiting_approval": waiting,
        "expired_batches": len(expired), "expired_value": sum((each or ZERO for each in expired), ZERO),
        "expiring_batches": len(soon), "expiring_value": sum((each or ZERO for each in soon), ZERO),
        "expiry_days": stock.EXPIRY_DAYS,
    }


# -------------------------
# Värdet av Havra
# -------------------------

def _state(row: DeviationDB) -> str:
    """What became of it. Confirmed takes a person: one who named the
    cause, added the material or settled it as a fault."""
    if row.status == "resolved":
        if row.decided_by is None:
            return "gone"
        return "fixed" if row.decision in (None, "added") else "dismissed"
    if row.status == "dismissed":
        return "dismissed"
    return "confirmed" if row.cause is not None else "open"


def _paid(db: Session, tenant_id: uuid.UUID, order_ids: set[uuid.UUID]) -> set[uuid.UUID]:
    """The orders whose standing invoice is paid, as the economy system
    last said."""
    taken_back = aliased(InvoiceBasisDB)
    return set(db.scalars(
        select(InvoiceBasisDB.work_order_id)
        .join(EconomyInvoiceDB, EconomyInvoiceDB.basis_id == InvoiceBasisDB.id)
        .outerjoin(taken_back, taken_back.corrects_id == InvoiceBasisDB.id)
        .where(InvoiceBasisDB.tenant_id == tenant_id, InvoiceBasisDB.work_order_id.in_(order_ids),
               InvoiceBasisDB.kind == "invoice", taken_back.id.is_(None), EconomyInvoiceDB.state == "paid"))) if order_ids else set()


def _work_done(db: Session, tenant_id: uuid.UUID, since: datetime) -> list[dict]:
    """How many times the app has done something that is otherwise done by
    hand. How long that takes, only the company knows."""
    def count(query) -> int:
        return db.scalar(query) or 0

    runs = db.scalars(select(SetupImportRunDB).where(
        SetupImportRunDB.tenant_id == tenant_id, SetupImportRunDB.created_at >= since, SetupImportRunDB.status == "done"))
    return [
        {"task": "invoice_bases", "count": count(select(func.count(InvoiceBasisDB.id)).where(
            InvoiceBasisDB.tenant_id == tenant_id, InvoiceBasisDB.created_at >= since, InvoiceBasisDB.kind == "invoice"))},
        {"task": "material_checks", "count": count(select(func.count(WorkOrderDB.id)).where(
            WorkOrderDB.tenant_id == tenant_id, WorkOrderDB.completed_at >= since))},
        {"task": "purchase_lines", "count": count(
            select(func.count(PurchaseOrderLineDB.id)).join(PurchaseOrderDB, PurchaseOrderDB.id == PurchaseOrderLineDB.purchase_order_id)
            .where(PurchaseOrderDB.tenant_id == tenant_id, PurchaseOrderDB.created_at >= since))},
        {"task": "imported_rows", "count": sum(
            int(run.counts.get("created", 0)) + int(run.counts.get("updated", 0)) for run in runs)},
    ]


def value_report(db: Session, tenant_id: uuid.UUID, months: int) -> dict:
    since = months_ago(months)
    service.sync(db, tenant_id)
    # What a count has already put right is a result, not a warning.
    found = [row for row in db.scalars(select(DeviationDB).where(
        DeviationDB.tenant_id == tenant_id, DeviationDB.detected_at >= since))
        if row.kind in KINDS and not KINDS[row.kind].settled]
    groups: dict[str, dict] = {}
    states = ("open", "confirmed", "fixed", "gone", "dismissed")
    totals = dict.fromkeys(states, 0)
    for row in found:
        group = groups.setdefault(KINDS[row.kind].group, dict.fromkeys(states, 0))
        state = _state(row)
        group[state] += 1
        totals[state] += 1

    material = [row for row in db.scalars(select(DeviationDB).where(
        DeviationDB.tenant_id == tenant_id, DeviationDB.confirmed_amount.is_not(None), DeviationDB.decided_at >= since))]
    order_ids = {row.work_order_id for row in material}
    invoiced = set(db.scalars(select(WorkOrderDB.id).where(
        WorkOrderDB.tenant_id == tenant_id, WorkOrderDB.id.in_(order_ids), WorkOrderDB.status == "invoiced"))) if order_ids else set()
    paid = _paid(db, tenant_id, invoiced)
    follows_payments = db.scalar(select(func.count(EconomyInvoiceDB.id)).where(EconomyInvoiceDB.tenant_id == tenant_id)) > 0

    def added(orders: set) -> Decimal:
        return sum((row.confirmed_amount for row in material if row.work_order_id in orders), ZERO)

    accuracy = count_risk.analysis(db, tenant_id, since)
    return {
        "created_at": now(), "company": reports.tenant_name(db, tenant_id), "months": months, "date_from": since.date(),
        "identified": len(found), **totals,
        "groups": [{"group": key, "title": title, "identified": sum(groups[key].values()), **groups[key]}
                   for key, title in GROUPS.items() if key in groups],
        "material_warnings": sum(1 for row in found if row.kind == "missing_material"),
        "material_added": len(material),
        # Still open, at the sales price. Nothing of it is certain.
        "potential_amount": _sum([row for row in found if row.kind == "missing_material" and row.status in records.ACTIVE], "sales"),
        "confirmed_amount": added(order_ids), "invoiced_amount": added(invoiced),
        # Unknown until invoices are followed in an economy system.
        "paid_amount": added(paid) if follows_payments else None,
        "work_done": _work_done(db, tenant_id, since),
        "accuracy_percent": accuracy["accuracy_percent"], "accuracy_lines": accuracy["lines"],
        "accuracy_months": [{"month": each["label"], "accuracy_percent": each["accuracy_percent"], "lines": each["lines"]}
                            for each in accuracy["months"]],
    }
