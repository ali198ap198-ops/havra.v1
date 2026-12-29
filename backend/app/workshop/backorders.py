"""What a work order's invoice waits for.

Parts ordered home for a job (orderlagda, WorkOrderBackorderDB): asked for
by whoever works on the job, bought with an ordinary purchase order (they
show among the purchase suggestions), and received like any goods. The
receipt puts them in stock and, in the same transaction, out to the jobs
that wait for them.

Suppliers' invoices (WorkOrderInvoiceHoldDB): work done by another company
(lego), or a part delivered without a price. The order cannot be marked
invoiced while one is open.
"""

import uuid

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.audit.service import AuditAction, record
from app.security.models import UserDB
from app.workshop import approval
from app.workshop.billing import CENT, HUNDRED, company_prices, local_day, money
from app.workshop.common import (
    check_may_work_on,
    check_quantity,
    commit,
    conflict,
    get_open_work_order,
    get_work_order,
    not_found,
    now,
    quantity_text,
)
from app.workshop.models import (
    CustomerDB,
    MachineDB,
    PartDB,
    PurchaseOrderDB,
    PurchaseOrderLineDB,
    SupplierDB,
    WorkOrderBackorderDB,
    WorkOrderChargeDB,
    WorkOrderDB,
    WorkOrderInvoiceHoldDB,
)
from app.workshop.schemas import MAX_QUANTITY


ORDER_INVOICED = "The work order is already invoiced"
HOLD_RELEASED = "The supplier's invoice is already handled"
BACKORDER_DONE = "The part has already arrived or been cancelled"
UNKNOWN_SUPPLIER = "Okänd leverantör"
# An order in one of these is never billed again, so nothing is sent out to it.
FINISHED = ("invoiced", "no_charge")


def _audit(db: Session, work_order: WorkOrderDB, action: AuditAction, user_id: uuid.UUID, details: dict) -> None:
    record(db, action, tenant_id=work_order.tenant_id, actor_id=user_id, entity_type="work_order",
           entity_id=work_order.id, details={"order_number": work_order.order_number, **details})


# -------------------------
# Parts on order
# -------------------------

def _waiting(tenant_id: uuid.UUID):
    """Open lines of orders still to be billed, longest wait first."""
    return (
        select(WorkOrderBackorderDB)
        .join(WorkOrderDB, (WorkOrderDB.id == WorkOrderBackorderDB.work_order_id)
              & (WorkOrderDB.tenant_id == WorkOrderBackorderDB.tenant_id))
        .where(
            WorkOrderBackorderDB.tenant_id == tenant_id,
            WorkOrderBackorderDB.cancelled_at.is_(None),
            WorkOrderBackorderDB.received_quantity < WorkOrderBackorderDB.quantity,
            WorkOrderDB.status.not_in(FINISHED),
        )
        .order_by(WorkOrderBackorderDB.created_at, WorkOrderBackorderDB.id)
    )


def listed(db: Session, tenant_id: uuid.UUID, work_order: WorkOrderDB) -> list[dict]:
    """The order's lines with their status. What is on sent purchase orders
    is counted to those who have waited longest."""
    lines = list(work_order.backorders)
    if not lines:
        return []
    part_ids = {line.part_id for line in lines}
    parts = {part.id: part for part in db.scalars(
        select(PartDB).where(PartDB.tenant_id == tenant_id, PartDB.id.in_(part_ids)))}
    coming: dict[uuid.UUID, list] = {}
    for part_id, quantity, number, expected in db.execute(
        select(PurchaseOrderLineDB.part_id, PurchaseOrderLineDB.quantity - PurchaseOrderLineDB.received_quantity,
               PurchaseOrderDB.number, PurchaseOrderDB.expected_date)
        .join(PurchaseOrderDB, (PurchaseOrderDB.id == PurchaseOrderLineDB.purchase_order_id)
              & (PurchaseOrderDB.tenant_id == PurchaseOrderLineDB.tenant_id))
        .where(PurchaseOrderLineDB.tenant_id == tenant_id, PurchaseOrderLineDB.part_id.in_(part_ids),
               PurchaseOrderDB.status == "ordered",
               PurchaseOrderLineDB.received_quantity < PurchaseOrderLineDB.quantity)
        .order_by(PurchaseOrderDB.number)
    ):
        coming.setdefault(part_id, []).append([quantity, number, expected])

    # Line id -> the purchase order its last unit comes with.
    covered: dict[uuid.UUID, tuple] = {}
    for line in db.scalars(_waiting(tenant_id).where(WorkOrderBackorderDB.part_id.in_(part_ids))):
        left = line.outstanding
        for delivery in coming.get(line.part_id, []):
            taken = min(left, delivery[0])
            delivery[0] -= taken
            left -= taken
            if left <= 0 and taken > 0:
                covered[line.id] = (delivery[1], delivery[2])
                break

    def status(line: WorkOrderBackorderDB) -> str:
        if line.cancelled_at is not None:
            return "cancelled"
        if line.outstanding <= 0:
            return "received"
        return "ordered" if line.id in covered else "to_order"

    return [
        {
            "id": line.id, "part_id": line.part_id, "article_number": parts[line.part_id].article_number,
            "name": parts[line.part_id].name, "unit": parts[line.part_id].unit, "quantity": line.quantity,
            "received_quantity": line.received_quantity, "status": status(line),
            "purchase_order_number": covered.get(line.id, (None, None))[0],
            "expected_date": covered.get(line.id, (None, None))[1],
            "created_by": line.created_by, "created_at": line.created_at,
        }
        for line in lines
    ]


def add_backorder(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID, user_id: uuid.UUID,
                  role: str, data) -> None:
    """The job needs a part that must be ordered. More of a part it already
    waits for is added to that line."""
    try:
        work_order = get_open_work_order(db, tenant_id, work_order_id, lock=True)
        check_may_work_on(work_order, user_id, role)
        part = db.scalar(select(PartDB).where(PartDB.id == data.part_id, PartDB.tenant_id == tenant_id))
        if part is None:
            raise not_found("Part")
        check_quantity(part, data.quantity)
        line = db.scalar(
            _waiting(tenant_id)
            .where(WorkOrderBackorderDB.work_order_id == work_order.id, WorkOrderBackorderDB.part_id == part.id)
            .limit(1).with_for_update(of=WorkOrderBackorderDB)
        )
        if line is not None:
            if line.quantity + data.quantity > MAX_QUANTITY:
                raise conflict("The quantity is too large")
            line.quantity += data.quantity
        else:
            db.add(WorkOrderBackorderDB(tenant_id=tenant_id, work_order_id=work_order.id, part_id=part.id,
                                        quantity=data.quantity, created_by=user_id))
        commit(db)
    except Exception:
        db.rollback()
        raise


def cancel_backorder(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID, line_id: uuid.UUID,
                     user_id: uuid.UUID, role: str) -> None:
    """The job does not wait for the part any more. A purchase order already
    sent stands: what arrives stays in stock."""
    try:
        work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
        check_may_work_on(work_order, user_id, role)
        line = db.scalar(select(WorkOrderBackorderDB).where(
            WorkOrderBackorderDB.id == line_id, WorkOrderBackorderDB.tenant_id == tenant_id,
            WorkOrderBackorderDB.work_order_id == work_order.id,
        ).with_for_update().execution_options(populate_existing=True))
        if line is None:
            raise not_found("Part on order")
        if line.outstanding <= 0:
            raise conflict(BACKORDER_DONE)
        line.cancelled_at = now()
        commit(db)
    except Exception:
        db.rollback()
        raise


def allocate(db: Session, tenant_id: uuid.UUID, part_id: uuid.UUID, quantity: Decimal) -> list[tuple[uuid.UUID, Decimal]]:
    """Called by a receipt inside its transaction, with the part locked:
    share out `quantity` to the orders that wait for the part. Returns
    (work order id, quantity); what is left over stays in stock."""
    shares = []
    for line in db.scalars(
        _waiting(tenant_id).where(WorkOrderBackorderDB.part_id == part_id)
        .with_for_update(of=WorkOrderBackorderDB).execution_options(populate_existing=True)
    ):
        share = min(line.outstanding, quantity)
        if share <= 0:
            break
        line.received_quantity += share
        quantity -= share
        shares.append((line.work_order_id, share))
    return shares


def receive_for(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID, part_id: uuid.UUID,
                quantity: Decimal) -> None:
    """The same for goods received straight to one work order: its own
    lines are filled."""
    for line in db.scalars(
        _waiting(tenant_id)
        .where(WorkOrderBackorderDB.part_id == part_id, WorkOrderBackorderDB.work_order_id == work_order_id)
        .with_for_update(of=WorkOrderBackorderDB).execution_options(populate_existing=True)
    ):
        share = min(line.outstanding, quantity)
        line.received_quantity += share
        quantity -= share


# -------------------------
# The price of received goods
# -------------------------

def price_received_part(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, part: PartDB,
                        line: PurchaseOrderLineDB | None) -> bool:
    """A part without a sales price gets one when it is received: what it
    cost plus the company's markup. Returns whether the part has a sales
    price or at least a known cost."""
    if part.unit_price > 0:
        return True
    cost = line.unit_price if line is not None and line.unit_price is not None else part.purchase_price
    if not cost:
        return False
    markup = company_prices(db, tenant_id).parts_markup_percent
    if markup is not None:
        part.unit_price = max(money(cost * (HUNDRED + markup) / HUNDRED), CENT)
        record(db, AuditAction.PART_PRICE_CHANGED, tenant_id=tenant_id, actor_id=user_id, entity_type="part",
               entity_id=part.id, details={
                   "article_number": part.article_number, "price": "unit_price", "from": "0.00",
                   "to": f"{part.unit_price:.2f}", "markup_percent": quantity_text(markup),
               })
    return True


def hold_for_price(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, work_order_id: uuid.UUID,
                   part: PartDB, line: PurchaseOrderLineDB | None) -> None:
    """A part went to a job and nobody knows its price: the invoice waits
    for the supplier's."""
    note = f"Pris saknas på {part.name} ({part.article_number})"
    if db.scalar(select(WorkOrderInvoiceHoldDB.id).where(
        WorkOrderInvoiceHoldDB.tenant_id == tenant_id, WorkOrderInvoiceHoldDB.work_order_id == work_order_id,
        WorkOrderInvoiceHoldDB.note == note, WorkOrderInvoiceHoldDB.released_at.is_(None),
    ).limit(1)):
        return
    supplier_id = part.supplier_id
    if line is not None:
        supplier_id = db.scalar(select(PurchaseOrderDB.supplier_id).where(
            PurchaseOrderDB.id == line.purchase_order_id, PurchaseOrderDB.tenant_id == tenant_id))
    supplier = db.scalar(select(SupplierDB.name).where(
        SupplierDB.id == supplier_id, SupplierDB.tenant_id == tenant_id)) if supplier_id is not None else None
    db.add(WorkOrderInvoiceHoldDB(tenant_id=tenant_id, work_order_id=work_order_id,
                                  supplier=supplier or UNKNOWN_SUPPLIER, note=note, created_by=user_id))
    db.flush()


# -------------------------
# Suppliers' invoices
# -------------------------

def _check_responsible(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    if user_id is not None and db.scalar(select(UserDB.id).where(
            UserDB.id == user_id, UserDB.tenant_id == tenant_id, UserDB.is_active.is_(True))) is None:
        raise not_found("User")


def _hold_facts(amount: Decimal | None, expected: date | None) -> dict:
    return {"expected_amount": None if amount is None else f"{amount:.2f}",
            "expected_date": expected.isoformat() if expected else None}


def open_holds(db: Session, tenant_id: uuid.UUID) -> list[dict]:
    """Suppliers' invoices that have not come, on every order still to be
    billed: the one expected first, then the oldest."""
    owner = aliased(CustomerDB)
    rows = db.execute(
        select(WorkOrderInvoiceHoldDB, WorkOrderDB, func.coalesce(owner.name, CustomerDB.name))
        .join(WorkOrderDB, (WorkOrderDB.id == WorkOrderInvoiceHoldDB.work_order_id)
              & (WorkOrderDB.tenant_id == WorkOrderInvoiceHoldDB.tenant_id))
        .outerjoin(MachineDB, (MachineDB.id == WorkOrderDB.machine_id) & (MachineDB.tenant_id == WorkOrderDB.tenant_id))
        .outerjoin(owner, (owner.id == MachineDB.customer_id) & (owner.tenant_id == MachineDB.tenant_id))
        .outerjoin(CustomerDB, (CustomerDB.id == WorkOrderDB.customer_id)
                   & (CustomerDB.tenant_id == WorkOrderDB.tenant_id))
        .where(WorkOrderInvoiceHoldDB.tenant_id == tenant_id, WorkOrderInvoiceHoldDB.released_at.is_(None),
               WorkOrderDB.status.not_in(FINISHED))
        .order_by(WorkOrderInvoiceHoldDB.expected_date.asc().nulls_last(), WorkOrderInvoiceHoldDB.created_at)
    ).all()
    today = local_day(now())
    return [
        {
            **{field: getattr(hold, field) for field in (
                "id", "supplier", "note", "expected_amount", "expected_date", "responsible_id", "created_by",
                "created_at", "released_at", "released_by")},
            "work_order_id": order.id, "order_number": order.order_number, "order_status": order.status,
            "customer_name": customer,
            "age_days": max(0, (today - local_day(hold.created_at)).days),
            "overdue": hold.expected_date is not None and hold.expected_date < today,
        }
        for hold, order, customer in rows
    ]


def update_hold(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID, hold_id: uuid.UUID,
                user_id: uuid.UUID, data) -> None:
    """What the invoice is expected to be, when it should come, and who
    follows it up. Logged with the values before."""
    try:
        work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
        hold = _open_hold(db, tenant_id, work_order, hold_id)
        before = {**_hold_facts(hold.expected_amount, hold.expected_date), "note": hold.note}
        for field in data.model_fields_set:
            value = getattr(data, field)
            if field == "responsible_id":
                _check_responsible(db, tenant_id, value)
            if field == "note":
                value = (value or "").strip() or None
            setattr(hold, field, value)
        after = {**_hold_facts(hold.expected_amount, hold.expected_date), "note": hold.note}
        if before != after:
            _audit(db, work_order, AuditAction.WORK_ORDER_HOLD_CHANGED, user_id,
                   {"supplier": hold.supplier, "from": before, "to": after})
        commit(db)
    except Exception:
        db.rollback()
        raise


def _open_hold(db: Session, tenant_id: uuid.UUID, work_order: WorkOrderDB,
               hold_id: uuid.UUID) -> WorkOrderInvoiceHoldDB:
    hold = db.scalar(select(WorkOrderInvoiceHoldDB).where(
        WorkOrderInvoiceHoldDB.id == hold_id, WorkOrderInvoiceHoldDB.tenant_id == tenant_id,
        WorkOrderInvoiceHoldDB.work_order_id == work_order.id,
    ).with_for_update())
    if hold is None:
        raise not_found("Supplier's invoice")
    if hold.released_at is not None:
        raise conflict(HOLD_RELEASED)
    return hold


def add_hold(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID, user_id: uuid.UUID,
             role: str, data) -> None:
    try:
        work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
        check_may_work_on(work_order, user_id, role)
        if work_order.status == "invoiced":
            raise conflict(ORDER_INVOICED)
        _check_responsible(db, tenant_id, data.responsible_id)
        db.add(WorkOrderInvoiceHoldDB(
            tenant_id=tenant_id, work_order_id=work_order.id, supplier=data.supplier, note=data.note,
            expected_amount=data.expected_amount, expected_date=data.expected_date,
            responsible_id=data.responsible_id, created_by=user_id,
        ))
        _audit(db, work_order, AuditAction.WORK_ORDER_HOLD_ADDED, user_id, {
            "supplier": data.supplier, "note": data.note,
            **_hold_facts(data.expected_amount, data.expected_date),
        })
        commit(db)
    except Exception:
        db.rollback()
        raise


def release_hold(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID, hold_id: uuid.UUID,
                 user_id: uuid.UUID, data) -> None:
    """The invoice has come. With a price, the customer gets a row for it."""
    try:
        work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
        hold = _open_hold(db, tenant_id, work_order, hold_id)
        hold.released_at, hold.released_by = now(), user_id
        if data.price is not None:
            db.add(WorkOrderChargeDB(
                tenant_id=tenant_id, work_order_id=work_order.id, kind="external", quantity=Decimal("1"),
                note=((data.description or "").strip() or hold.note or hold.supplier)[:500],
                unit_price=data.price, user_id=user_id,
            ))
        _audit(db, work_order, AuditAction.WORK_ORDER_HOLD_RELEASED, user_id, {
            "supplier": hold.supplier, "price": None if data.price is None else f"{data.price:.2f}",
        })
        approval.recheck(db, work_order, user_id)
        commit(db)
    except Exception:
        db.rollback()
        raise
