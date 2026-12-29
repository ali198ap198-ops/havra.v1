"""The deviations as people see and handle them.

`sync` looks for deviations and keeps them; the page Avvikelser, the
assistant and the check before invoicing all read what it kept, so their
numbers are the same. Nothing here changes the stock or an invoice by
itself: `add_material` does, when a person of the office has said so.
"""

import uuid

from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.orm import Session

from app.audit.service import AuditAction, record
from app.security.models import UserDB
from app.security.permissions import Permission, has_permission
from app.workshop import approval, billing
from app.workshop.common import (
    CLOSED_STATUSES,
    INTERNAL_ORDER_NUMBERS,
    check_may_work_on,
    commit,
    conflict,
    get_work_order,
    not_found,
    now,
    quantity_text,
)
from app.workshop.dependencies import WorkshopActor
from app.workshop.deviations import materials, records, stock
from app.workshop.deviations.kinds import BILLING_KINDS, BLIND_KEY, GROUPS, KINDS, PRICE_KINDS, Finding, score
from app.workshop.models import (
    DEVIATION_SEVERITIES,
    DeviationDB,
    DeviationEventDB,
    MachineDB,
    PartDB,
    StockBalanceDB,
    StockLocationDB,
    WorkOrderDB,
    WorkOrderPartPriceDB,
)
from app.workshop.stock_service import net_quantities, withdraw
from app.workshop.work_order_service import priced_basis


ZERO = Decimal("0")

NOT_YOURS = "You cannot change this deviation"
ONLY_MATERIAL = "Material can only be added from a deviation about missing material"
ORDER_NOT_COMPLETED = "Only a completed, not yet invoiced work order can get material here"
ALREADY_ON_ORDER = "The part is already on the work order. Set its price there instead."
NOTHING_TO_COUNT = "There is no stock of the part to count"
NOT_ACTIVE = "The user cannot be given this deviation"
ALREADY_SETTLED = "The deviation is already settled. Reopen it first."

_SEVERITY_ORDER = case({name: place for place, name in enumerate(DEVIATION_SEVERITIES)}, value=DeviationDB.severity)


def sync(db: Session, tenant_id: uuid.UUID) -> None:
    """Look for deviations and keep what is found."""
    records.lock(db, tenant_id)
    records.store(db, tenant_id, [*stock.detect(db, tenant_id), *materials.detect(db, tenant_id)])
    db.commit()


def sync_order(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID) -> None:
    """The same for one order's invoice, when it is opened."""
    records.lock(db, tenant_id)
    records.store(db, tenant_id, materials.detect(db, tenant_id, work_order_id), work_order_id)
    db.commit()


def before_handover(db: Session, actor: WorkshopActor, work_order_id: uuid.UUID, text: str | None) -> list[dict]:
    """What seems to be missing on a job, for the technician who is about
    to hand it over. What only earlier jobs suggest is left to the office."""
    order = get_work_order(db, actor.tenant_id, work_order_id)
    check_may_work_on(order, actor.user_id, actor.role)
    if order.status in CLOSED_STATUSES or order.order_number in INTERNAL_ORDER_NUMBERS:
        return []
    found = [each for each in materials.missing(db, actor.tenant_id, [order], {order.id: text or ""})[order.id]
             if each.confidence != "low" and (each.kind == "note_conflict" or not materials.only_history(each))]
    parts = {part.id: part for part in db.scalars(select(PartDB).where(
        PartDB.tenant_id == actor.tenant_id, PartDB.id.in_({each.part_id for each in found if each.part_id})))}
    return [{"kind": each.kind, "text": each.description, "part_id": each.part_id,
             "article_number": parts[each.part_id].article_number if each.part_id else None,
             "part_name": parts[each.part_id].name if each.part_id else None,
             "unit": parts[each.part_id].unit if each.part_id else None, "quantity": each.quantity} for each in found]


# -------------------------
# Reading
# -------------------------

def _visible(role: str) -> list:
    """What the role may see: what customers pay is for whoever invoices,
    prices for whoever sees them, and a blind count's differences for
    whoever approves counts."""
    conditions = []
    if not has_permission(role, Permission.INVOICE):
        conditions.append(DeviationDB.kind.not_in(BILLING_KINDS))
    if not has_permission(role, Permission.VIEW_PRICES):
        conditions.append(DeviationDB.kind.not_in(PRICE_KINDS))
    if not has_permission(role, Permission.APPROVE_COUNTS):
        conditions.append(~DeviationDB.key.startswith(BLIND_KEY, autoescape=True))
    return conditions


# "todo" is what somebody has to deal with, "info" what is only good to
# know, "done" what is settled.
VIEWS = {
    "todo": (DeviationDB.status.in_(records.ACTIVE), DeviationDB.severity != "info"),
    "info": (DeviationDB.status.in_(records.ACTIVE), DeviationDB.severity == "info"),
    "done": (DeviationDB.status.not_in(records.ACTIVE),),
}


def current(db: Session, actor: WorkshopActor) -> list[DeviationDB]:
    """What has to be dealt with now, as the page lists it, the most
    severe first."""
    return list(db.scalars(
        select(DeviationDB).where(DeviationDB.tenant_id == actor.tenant_id, *VIEWS["todo"], *_visible(actor.role))
        .order_by(_SEVERITY_ORDER, DeviationDB.amount.desc().nulls_last(), DeviationDB.detected_at, DeviationDB.key)
    ))


def money(db: Session, tenant_id: uuid.UUID) -> dict:
    """What missing material is worth, in three amounts that are never
    added together: what it may be, what a person has added to an order,
    and what of that has been invoiced."""
    possible = db.scalar(select(func.sum(DeviationDB.amount)).where(
        DeviationDB.tenant_id == tenant_id, DeviationDB.kind == "missing_material",
        DeviationDB.status.in_(records.ACTIVE), DeviationDB.amount_basis == "sales"))
    invoiced = WorkOrderDB.status == "invoiced"
    total = func.sum(DeviationDB.confirmed_amount)
    added, billed = db.execute(
        select(total.filter(~invoiced), total.filter(invoiced)).select_from(DeviationDB)
        .join(WorkOrderDB, (WorkOrderDB.id == DeviationDB.work_order_id) & (WorkOrderDB.tenant_id == tenant_id))
        .where(DeviationDB.tenant_id == tenant_id, DeviationDB.confirmed_amount.is_not(None))
    ).one()
    return {"possible_amount": possible or ZERO, "added_amount": added or ZERO, "invoiced_amount": billed or ZERO}


def _rows(db: Session, actor: WorkshopActor, deviations: list[DeviationDB]) -> list[dict]:
    """With the names of what they are about."""
    tenant_id = actor.tenant_id

    def named(model, ids) -> dict:
        ids = {each for each in ids if each is not None}
        return {row.id: row for row in db.scalars(
            select(model).where(model.tenant_id == tenant_id, model.id.in_(ids)))} if ids else {}

    parts = named(PartDB, (each.part_id for each in deviations))
    orders = named(WorkOrderDB, (each.work_order_id for each in deviations))
    machines = named(MachineDB, (each.machine_id for each in deviations))
    places = named(StockLocationDB, (each.location_id for each in deviations))
    people = _people(db, {user for each in deviations for user in (each.assigned_to, each.decided_by, each.created_by)})
    found = []
    for each in deviations:
        part, order = parts.get(each.part_id), orders.get(each.work_order_id)
        machine, place = machines.get(each.machine_id), places.get(each.location_id)
        found.append({
            **{column.key: getattr(each, column.key) for column in DeviationDB.__table__.columns
               if column.key not in ("tenant_id", "key", "signature")},
            "kind_title": KINDS[each.kind].title, "group": KINDS[each.kind].group,
            "article_number": part.article_number if part else None, "part_name": part.name if part else None,
            "unit": part.unit if part else None,
            "order_number": order.order_number if order else None, "order_status": order.status if order else None,
            "machine_label": f"{machine.machine_number} {machine.model}" if machine else None,
            "location_name": place.name if place else None,
            "assigned_name": people.get(each.assigned_to), "decided_name": people.get(each.decided_by),
            "created_name": people.get(each.created_by),
            "may_handle": may_handle(actor.role, each.kind),
        })
    return found


def _people(db: Session, ids) -> dict[uuid.UUID, str]:
    ids = {each for each in ids if each is not None}
    if not ids:
        return {}
    return {user_id: billing.person_name(email)
            for user_id, email in db.execute(select(UserDB.id, UserDB.email).where(UserDB.id.in_(ids)))}


def listed(db: Session, actor: WorkshopActor, *, view: str = "todo", group: str | None = None,
           severity: str | None = None, search: str | None = None, work_order_id: uuid.UUID | None = None,
           part_id: uuid.UUID | None = None, mine: bool = False, limit: int = 100, offset: int = 0) -> dict:
    base = [DeviationDB.tenant_id == actor.tenant_id, *_visible(actor.role)]
    if work_order_id is not None:
        base.append(DeviationDB.work_order_id == work_order_id)
    if part_id is not None:
        base.append(DeviationDB.part_id == part_id)
    counts = {name: db.scalar(select(func.count()).select_from(DeviationDB).where(*base, *conditions))
              for name, conditions in VIEWS.items()}
    where = [*base, *VIEWS[view]]
    if mine:
        where.append(DeviationDB.assigned_to == actor.user_id)
    if search:
        words = [f"%{word}%" for word in search.replace("\\", "").replace("%", "").replace("_", " ").split()]
        where += [or_(DeviationDB.description.ilike(word), DeviationDB.title.ilike(word)) for word in words]
    per_kind: dict[str, dict[str, int]] = {}
    for kind, level, count in db.execute(
        select(DeviationDB.kind, DeviationDB.severity, func.count()).where(*where)
        .group_by(DeviationDB.kind, DeviationDB.severity)
    ):
        per_kind.setdefault(kind, {})[level] = count
    groups = {name: 0 for name in GROUPS}
    severities = {name: 0 for name in DEVIATION_SEVERITIES}
    for kind, levels in per_kind.items():
        name = KINDS[kind].group
        for level, count in levels.items():
            # Each row of buttons counts within what the other one shows.
            if severity is None or level == severity:
                groups[name] += count
            if group is None or name == group:
                severities[level] += count
    if group is not None:
        where.append(DeviationDB.kind.in_([name for name, kind in KINDS.items() if kind.group == group]))
    if severity is not None:
        where.append(DeviationDB.severity == severity)
    order = (DeviationDB.decided_at.desc().nulls_last(), DeviationDB.key) if view == "done" else (
        _SEVERITY_ORDER, DeviationDB.amount.desc().nulls_last(), DeviationDB.detected_at, DeviationDB.key)
    rows = list(db.scalars(select(DeviationDB).where(*where).order_by(*order).limit(limit).offset(offset)))
    return {
        "items": _rows(db, actor, rows),
        "total": db.scalar(select(func.count()).select_from(DeviationDB).where(*where)),
        "views": counts,
        "groups": [{"group": name, "title": GROUPS[name], "count": count} for name, count in groups.items() if count],
        "severities": severities,
        "money": money(db, actor.tenant_id) if has_permission(actor.role, Permission.INVOICE) else None,
    }


def _get(db: Session, actor: WorkshopActor, deviation_id: uuid.UUID, lock: bool = False) -> DeviationDB:
    query = select(DeviationDB).where(DeviationDB.id == deviation_id, DeviationDB.tenant_id == actor.tenant_id,
                                      *_visible(actor.role))
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise not_found("Deviation")
    return row


def detail(db: Session, actor: WorkshopActor, deviation_id: uuid.UUID) -> dict:
    row = _get(db, actor, deviation_id)
    events = list(db.scalars(
        select(DeviationEventDB).where(DeviationEventDB.tenant_id == actor.tenant_id,
                                       DeviationEventDB.deviation_id == row.id)
        .order_by(DeviationEventDB.created_at.desc(), DeviationEventDB.id)
    ))
    people = _people(db, {each.user_id for each in events})
    colleagues = db.scalars(select(UserDB).where(UserDB.tenant_id == actor.tenant_id, UserDB.is_active).order_by(UserDB.email))
    return {
        **_rows(db, actor, [row])[0],
        "events": [{"id": each.id, "kind": each.kind, "comment": each.comment, "details": each.details,
                    "user_name": people.get(each.user_id), "created_at": each.created_at} for each in events],
        "people": [{"id": user.id, "name": billing.person_name(user.email)} for user in colleagues
                   if may_handle(user.role, row.kind)],
    }


# -------------------------
# Handling
# -------------------------

def may_handle(role: str, kind: str) -> bool:
    if kind in BILLING_KINDS:
        return has_permission(role, Permission.INVOICE)
    return has_permission(role, Permission.COUNT_STOCK) or has_permission(role, Permission.MANAGE_WORK_ORDERS)


def _to_handle(db: Session, actor: WorkshopActor, deviation_id: uuid.UUID) -> DeviationDB:
    records.lock(db, actor.tenant_id)
    row = _get(db, actor, deviation_id, lock=True)
    if not may_handle(actor.role, row.kind):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_YOURS)
    return row


def report(db: Session, actor: WorkshopActor, data) -> dict:
    """Somebody has seen something the app has not found."""
    if not may_handle(actor.role, data.kind):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_YOURS)
    for model, object_id, what in ((PartDB, data.part_id, "Part"), (WorkOrderDB, data.work_order_id, "Work order"),
                                   (MachineDB, data.machine_id, "Machine"),
                                   (StockLocationDB, data.location_id, "Stock location")):
        if object_id is not None and db.scalar(
                select(model.id).where(model.id == object_id, model.tenant_id == actor.tenant_id)) is None:
            raise not_found(what)
    kind, at, row_id = KINDS[data.kind], now(), uuid.uuid4()
    found = Finding(data.kind, f"manual:{row_id}", data.description, quantity=data.quantity)
    severity, reasons = score(found, at, 1, at)
    if data.severity is not None:
        severity, reasons = data.severity, ["Vald av den som rapporterade"]
    row = DeviationDB(
        id=row_id, tenant_id=actor.tenant_id, key=found.key, kind=data.kind, title=data.title or kind.title,
        description=data.description, severity=severity, reasons=reasons, status="open", part_id=data.part_id,
        work_order_id=data.work_order_id, machine_id=data.machine_id, location_id=data.location_id,
        quantity=data.quantity, sources=[], causes=list(kind.causes), action=kind.action, created_by=actor.user_id,
        assigned_to=None, detected_at=at,
    )
    db.add(row)
    db.flush()
    records.event(db, row, "found", actor.user_id)
    commit(db)
    return detail(db, actor, row.id)


def change(db: Session, actor: WorkshopActor, deviation_id: uuid.UUID, data) -> dict:
    """Who deals with it, and the cause somebody found."""
    try:
        row = _to_handle(db, actor, deviation_id)
        fields = data.model_fields_set
        if "assigned_to" in fields and data.assigned_to != row.assigned_to:
            if data.assigned_to is not None:
                user = db.scalar(select(UserDB).where(UserDB.id == data.assigned_to, UserDB.tenant_id == actor.tenant_id))
                if user is None or not user.is_active or not may_handle(user.role, row.kind):
                    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=NOT_ACTIVE)
                records.event(db, row, "assigned", actor.user_id, to=billing.person_name(user.email))
            else:
                records.event(db, row, "assigned", actor.user_id, to=None)
            row.assigned_to = data.assigned_to
        if "cause" in fields and data.cause != row.cause:
            row.cause = data.cause
            records.event(db, row, "cause", actor.user_id, cause=data.cause)
        commit(db)
        return detail(db, actor, deviation_id)
    except Exception:
        db.rollback()
        raise


def comment(db: Session, actor: WorkshopActor, deviation_id: uuid.UUID, text: str) -> dict:
    try:
        row = _to_handle(db, actor, deviation_id)
        records.event(db, row, "comment", actor.user_id, text)
        commit(db)
        return detail(db, actor, deviation_id)
    except Exception:
        db.rollback()
        raise


def decide(db: Session, actor: WorkshopActor, deviation_id: uuid.UUID, data) -> dict:
    """Investigate, resolve, dismiss or open again. Changes only the
    deviation: no stock and no invoice."""
    try:
        row = _to_handle(db, actor, deviation_id)
        if row.status == data.status:
            raise conflict("The deviation already has that status")
        if data.decision is not None and row.kind != "missing_material":
            raise conflict(ONLY_MATERIAL)
        _set_status(db, row, data.status, actor.user_id, data.comment, data.decision)
        commit(db)
        return detail(db, actor, deviation_id)
    except Exception:
        db.rollback()
        raise


def _set_status(db: Session, row: DeviationDB, new: str, user_id: uuid.UUID, text: str | None,
                decision: str | None) -> None:
    row.status = new
    settled = new not in records.ACTIVE
    row.decision = decision if settled else None
    row.decided_by, row.decided_at = (user_id, now()) if settled else (None, None)
    details = {"decision": decision} if decision else {}
    records.event(db, row, "reopened" if new == "open" else new, user_id, text, **details)


def request_recount(db: Session, actor: WorkshopActor, deviation_id: uuid.UUID, text: str | None) -> dict:
    """Flag the part to be counted: it comes in the next count of flagged
    articles (Lager > Inventering). The stock is not changed."""
    try:
        row = _to_handle(db, actor, deviation_id)
        if row.part_id is None:
            raise conflict(NOTHING_TO_COUNT)
        query = update(StockBalanceDB).where(StockBalanceDB.tenant_id == actor.tenant_id,
                                             StockBalanceDB.part_id == row.part_id)
        if row.location_id is not None:
            query = query.where(StockBalanceDB.location_id == row.location_id)
        if not db.execute(query.values(needs_count=True)).rowcount:
            raise conflict(NOTHING_TO_COUNT)
        if row.status == "open":
            row.status = "investigating"
        records.event(db, row, "recount", actor.user_id, text)
        commit(db)
        return detail(db, actor, deviation_id)
    except Exception:
        db.rollback()
        raise


def add_material(db: Session, actor: WorkshopActor, deviation_id: uuid.UUID, data) -> dict:
    """Book the missing material on the completed order, because a person
    says it was used: out of the stock where it was taken, and onto the
    invoice, or without a charge. An approval of the order is withdrawn."""
    try:
        row = _to_handle(db, actor, deviation_id)
        if row.kind != "missing_material":
            raise conflict(ONLY_MATERIAL)
        if row.status not in records.ACTIVE:
            raise conflict(ALREADY_SETTLED)
        order = get_work_order(db, actor.tenant_id, row.work_order_id, lock=True)
        if order.status != "completed":
            raise conflict(ORDER_NOT_COMPLETED)
        if not data.charge and net_quantities(db, actor.tenant_id, order.id).get(data.part_id, ZERO) > 0:
            raise conflict(ALREADY_ON_ORDER)
        before = priced_basis(db, actor.tenant_id, order)["net_amount"]
        withdrawal = withdraw(db, actor.tenant_id, actor.user_id, order, data,
                              # Out of the technician's van, unless another place is given.
                              taken_by=order.completed_by or order.assigned_to or actor.user_id)
        part = db.get(PartDB, data.part_id)
        if not data.charge:
            db.add(WorkOrderPartPriceDB(tenant_id=actor.tenant_id, work_order_id=order.id, part_id=part.id,
                                        unit_price=ZERO, set_by=actor.user_id))
        approval.recheck(db, order, actor.user_id, "Material lades till i efterhand.")
        db.flush()
        added = priced_basis(db, actor.tenant_id, order)["net_amount"] - before
        details = {"order_number": order.order_number, "article_number": part.article_number,
                   "quantity": quantity_text(data.quantity), "charged": data.charge}
        record(db, AuditAction.WORK_ORDER_MATERIAL_ADDED, tenant_id=actor.tenant_id, actor_id=actor.user_id,
               entity_type="work_order", entity_id=order.id, details={**details, "amount": f"{added:.2f}"})
        row.part_id, row.quantity, row.location_id = part.id, data.quantity, withdrawal.location_id
        row.confirmed_amount = added
        row.status, row.decision = "resolved", "added"
        row.decided_by, row.decided_at = actor.user_id, now()
        records.event(db, row, "material_added", actor.user_id, data.comment, **details)
        commit(db)
        return detail(db, actor, deviation_id)
    except Exception:
        db.rollback()
        raise


def settle_confirmed(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """The office has approved the order knowing the warnings: they are
    not asked about again."""
    records.lock(db, tenant_id)
    for row in records.of_order(db, tenant_id, work_order_id).values():
        if row.status in records.ACTIVE and row.cleared_at is None and materials.needs_confirming(row):
            _set_status(db, row, "dismissed", user_id, "Kontoret godkände ordern efter kontroll.", None)
    commit(db)
