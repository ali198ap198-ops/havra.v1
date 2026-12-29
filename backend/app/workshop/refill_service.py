"""Refilling service vans and the pick list.

Van levels (location_part_levels): how much of a part a van should carry.
A part below its minimum is refilled up to its maximum from the part's
own location (else the company's default location). The refill itself
is ordinary transfers, so the ledger is unchanged.

Planned parts (work_order_planned_parts): what the office expects a job
to need. The pick list of a day shows, per open job planned that day,
what is planned and not yet on the job, so the warehouse can put it in
the technician's van the day before. Using it on the job is still a
withdrawal.
"""

import uuid

from collections import defaultdict
from datetime import date
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.workshop.common import CLOSED_STATUSES, check_quantity, commit, not_found, now
from app.workshop.locations_service import ensure_default_location
from app.workshop.models import (
    CustomerDB,
    LocationPartLevelDB,
    MachineDB,
    PartDB,
    StockBalanceDB,
    StockLocationDB,
    WorkOrderDB,
    WorkOrderPlannedPartDB,
)
from app.workshop.stock_service import net_quantities


MAX_BELOW_MIN = "The maximum level cannot be below the minimum level"
MAX_ZERO = "The maximum level must be above zero"
LOCATION_ARCHIVED = "The location is archived"
DUPLICATE_PART = "A part can only be planned once per job"
ORDER_CLOSED = "The work order is completed"
NOT_A_VAN = "The location is not a service van"
MAX_PLANNED = 100
ZERO = Decimal("0")


def _invalid(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


def _location(db: Session, tenant_id: uuid.UUID, location_id: uuid.UUID) -> StockLocationDB:
    location = db.scalar(select(StockLocationDB).where(
        StockLocationDB.id == location_id, StockLocationDB.tenant_id == tenant_id,
    ))
    if location is None:
        raise not_found("Location")
    return location


def _part(db: Session, tenant_id: uuid.UUID, part_id: uuid.UUID) -> PartDB:
    part = db.scalar(select(PartDB).where(PartDB.id == part_id, PartDB.tenant_id == tenant_id))
    if part is None:
        raise not_found("Part")
    return part


def _balances(db: Session, tenant_id: uuid.UUID, part_ids: set[uuid.UUID]) -> dict[tuple, Decimal]:
    """(part id, location id) -> quantity, for the parts."""
    if not part_ids:
        return {}
    return {
        (balance.part_id, balance.location_id): balance.quantity
        for balance in db.scalars(select(StockBalanceDB).where(
            StockBalanceDB.tenant_id == tenant_id, StockBalanceDB.part_id.in_(part_ids),
        ))
    }


def _source(part: PartDB, default_id: uuid.UUID, active: set[uuid.UUID]) -> uuid.UUID:
    """Where a refill of the part is taken from: its own location when that
    is active, else the company's default."""
    return part.default_location_id if part.default_location_id in active else default_id


# -------------------------
# Van levels and refill
# -------------------------

def levels(db: Session, tenant_id: uuid.UUID, location_id: uuid.UUID) -> list[dict]:
    """The location's levels with its stock of each part, how much to
    refill (up to the maximum when below the minimum, else 0) and where
    from, with the stock there."""
    location = _location(db, tenant_id, location_id)
    rows = db.execute(
        select(LocationPartLevelDB, PartDB)
        .join(PartDB, (PartDB.id == LocationPartLevelDB.part_id) & (PartDB.tenant_id == LocationPartLevelDB.tenant_id))
        .where(LocationPartLevelDB.tenant_id == tenant_id, LocationPartLevelDB.location_id == location.id)
    ).all()
    stock = _balances(db, tenant_id, {part.id for _, part in rows})
    default_id = ensure_default_location(db, tenant_id).id
    active = set(db.scalars(select(StockLocationDB.id).where(
        StockLocationDB.tenant_id == tenant_id, StockLocationDB.archived_at.is_(None),
    )))
    result = []
    for level, part in rows:
        here = stock.get((part.id, location.id), Decimal("0"))
        source_id = _source(part, default_id, active)
        refill = level.max_level - here if here < level.min_level else Decimal("0")
        result.append({
            "part_id": part.id, "article_number": part.article_number, "name": part.name, "unit": part.unit,
            "min_level": level.min_level, "max_level": level.max_level, "stock": here,
            "refill": refill, "source_location_id": None if source_id == location.id else source_id,
            "source_stock": stock.get((part.id, source_id), Decimal("0")),
        })
    result.sort(key=lambda row: (row["refill"] == 0, row["article_number"].upper()))
    return result


def set_level(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, location_id: uuid.UUID,
              part_id: uuid.UUID, min_level: Decimal | None, max_level: Decimal | None) -> list[dict]:
    """Set the part's level at the location; both None removes it."""
    location = _location(db, tenant_id, location_id)
    part = _part(db, tenant_id, part_id)
    try:
        current = db.get(LocationPartLevelDB, (tenant_id, location.id, part.id))
        if min_level is None and max_level is None:
            if current is not None:
                db.delete(current)
        else:
            if location.archived_at is not None:
                raise _invalid(LOCATION_ARCHIVED)
            minimum = min_level or Decimal("0")
            maximum = max_level if max_level is not None else minimum
            if maximum <= 0:
                raise _invalid(MAX_ZERO)
            if maximum < minimum:
                raise _invalid(MAX_BELOW_MIN)
            check_quantity(part, minimum)
            check_quantity(part, maximum)
            if current is None:
                current = LocationPartLevelDB(tenant_id=tenant_id, location_id=location.id, part_id=part.id)
                db.add(current)
            current.min_level, current.max_level = minimum, maximum
            current.updated_by, current.updated_at = user_id, now()
        db.flush()
    except Exception:
        db.rollback()
        raise
    commit(db)
    return levels(db, tenant_id, location.id)


# -------------------------
# Planned parts and the pick list
# -------------------------

def _order(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID) -> WorkOrderDB:
    order = db.scalar(select(WorkOrderDB).where(WorkOrderDB.id == work_order_id, WorkOrderDB.tenant_id == tenant_id))
    if order is None:
        raise not_found("Work order")
    return order


def planned_parts(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID) -> list[dict]:
    order = _order(db, tenant_id, work_order_id)
    used = net_quantities(db, tenant_id, order.id)
    rows = db.execute(
        select(WorkOrderPlannedPartDB, PartDB)
        .join(PartDB, (PartDB.id == WorkOrderPlannedPartDB.part_id) & (PartDB.tenant_id == WorkOrderPlannedPartDB.tenant_id))
        .where(WorkOrderPlannedPartDB.tenant_id == tenant_id, WorkOrderPlannedPartDB.work_order_id == order.id)
        .order_by(WorkOrderPlannedPartDB.created_at, PartDB.article_number)
    ).all()
    return [
        {"part_id": part.id, "article_number": part.article_number, "name": part.name, "unit": part.unit,
         "quantity": planned.quantity, "on_job": used.get(part.id, Decimal("0"))}
        for planned, part in rows
    ]


def replace_planned_parts(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, work_order_id: uuid.UUID,
                          lines: list[tuple[uuid.UUID, Decimal]]) -> list[dict]:
    """The job's planned parts become `lines` (part id, quantity)."""
    order = _order(db, tenant_id, work_order_id)
    if order.status in CLOSED_STATUSES:
        raise HTTPException(status.HTTP_409_CONFLICT, ORDER_CLOSED)
    if len({part_id for part_id, _ in lines}) != len(lines):
        raise _invalid(DUPLICATE_PART)
    try:
        db.execute(delete(WorkOrderPlannedPartDB).where(
            WorkOrderPlannedPartDB.tenant_id == tenant_id, WorkOrderPlannedPartDB.work_order_id == order.id,
        ))
        stamp = now()
        for part_id, quantity in lines:
            part = _part(db, tenant_id, part_id)
            check_quantity(part, quantity)
            db.add(WorkOrderPlannedPartDB(tenant_id=tenant_id, work_order_id=order.id, part_id=part.id,
                                          quantity=quantity, created_by=user_id, created_at=stamp))
        db.flush()
    except Exception:
        db.rollback()
        raise
    commit(db)
    return planned_parts(db, tenant_id, order.id)


def _names(db: Session, tenant_id: uuid.UUID, orders: list[WorkOrderDB]) -> dict[uuid.UUID, str]:
    """Machine id -> its customer's name."""
    return dict(db.execute(
        select(MachineDB.id, CustomerDB.name)
        .join(CustomerDB, (CustomerDB.id == MachineDB.customer_id) & (CustomerDB.tenant_id == MachineDB.tenant_id))
        .where(MachineDB.tenant_id == tenant_id,
               MachineDB.id.in_([order.machine_id for order in orders if order.machine_id]))
    ).all())


def pick_list(db: Session, tenant_id: uuid.UUID, day: date, until: date | None = None) -> list[dict]:
    """Open jobs planned from `day` to `until` (only `day` when None) that
    have planned parts: per job, what is planned, what is already on the
    job, what the technician's van lacks for the rest (to pick), what the
    part's own location can give, and where else the part lies when that is
    not enough.

    The same goods are promised once: the jobs share the vans and shelves
    in the order they are planned, and jobs planned earlier that are still
    open come first although they are not listed."""
    until = max(until or day, day)
    planned = db.execute(
        select(WorkOrderDB, WorkOrderPlannedPartDB, PartDB)
        .join(WorkOrderPlannedPartDB, (WorkOrderPlannedPartDB.work_order_id == WorkOrderDB.id)
              & (WorkOrderPlannedPartDB.tenant_id == WorkOrderDB.tenant_id))
        .join(PartDB, (PartDB.id == WorkOrderPlannedPartDB.part_id) & (PartDB.tenant_id == WorkOrderPlannedPartDB.tenant_id))
        .where(WorkOrderDB.tenant_id == tenant_id, WorkOrderDB.planned_date <= until,
               WorkOrderDB.status.not_in(CLOSED_STATUSES))
        .order_by(WorkOrderDB.planned_date, WorkOrderDB.order_number, func.upper(PartDB.article_number))
    ).all()
    orders = {order.id: order for order, _, _ in planned}
    listed = [order for order in orders.values() if order.planned_date >= day]
    if not listed:
        return []
    stock = _balances(db, tenant_id, {part.id for _, _, part in planned})
    # What nobody has been promised yet.
    free: dict[tuple, Decimal] = defaultdict(Decimal, {key: max(quantity, ZERO) for key, quantity in stock.items()})
    default_id = ensure_default_location(db, tenant_id).id
    active = {location.id: location for location in db.scalars(select(StockLocationDB).where(
        StockLocationDB.tenant_id == tenant_id, StockLocationDB.archived_at.is_(None),
    ))}
    vans = {location.technician_id: location.id for location in active.values() if location.technician_id}
    used = {order_id: net_quantities(db, tenant_id, order_id) for order_id in orders}
    customers = _names(db, tenant_id, listed)

    def take(part_id: uuid.UUID, location_id: uuid.UUID, wanted: Decimal) -> Decimal:
        taken = min(free[part_id, location_id], wanted)
        free[part_id, location_id] -= taken
        return taken

    lines: dict[uuid.UUID, list[dict]] = defaultdict(list)
    for order, line, part in planned:
        source_id = _source(part, default_id, set(active))
        van_id = vans.get(order.assigned_to) if order.assigned_to else None
        on_job = used[order.id].get(part.id, ZERO)
        in_van = free[part.id, van_id] if van_id else None
        left = max(ZERO, line.quantity - on_job)
        to_pick = left - (take(part.id, van_id, left) if van_id else ZERO)
        available = free[part.id, source_id] if source_id != van_id else ZERO
        lines[order.id].append({
            "part_id": part.id, "article_number": part.article_number, "name": part.name, "unit": part.unit,
            "planned": line.quantity, "on_job": on_job, "to_pick": to_pick, "van_stock": in_van,
            "source_location_id": source_id, "source_stock": stock.get((part.id, source_id), ZERO),
            "available": available,
            "missing": to_pick - (take(part.id, source_id, to_pick) if source_id != van_id else ZERO),
            "elsewhere": [],
        })
    # When every job has got its own, what is short can come from what
    # is left on other shelves and in other vans.
    for order in listed:
        van_id = vans.get(order.assigned_to) if order.assigned_to else None
        for line in lines[order.id]:
            short = line["missing"]
            others = [location_id for (part_id, location_id) in stock
                      if part_id == line["part_id"] and location_id in active
                      and location_id not in (van_id, line["source_location_id"])]
            # Shelves before other technicians' vans.
            for location_id in sorted(others, key=lambda each: (active[each].kind == "vehicle", active[each].code)):
                taken = take(line["part_id"], location_id, short) if short > 0 else ZERO
                if taken > 0:
                    line["elsewhere"].append({"location_id": location_id, "quantity": taken})
                    short -= taken
    return [
        {
            "work_order_id": order.id, "order_number": order.order_number, "description": order.description,
            "planned_date": order.planned_date,
            "customer_name": customers.get(order.machine_id) if order.machine_id else None,
            "assigned_to": order.assigned_to,
            "van_location_id": vans.get(order.assigned_to) if order.assigned_to else None,
            "lines": lines[order.id],
        }
        for order in listed
    ]


def unused(db: Session, tenant_id: uuid.UUID, location_id: uuid.UUID) -> list[dict]:
    """What lies in a van beyond its levels and what its technician's open
    jobs need: a proposal to put back, never done by itself."""
    van = _location(db, tenant_id, location_id)
    if van.kind != "vehicle":
        raise _invalid(NOT_A_VAN)
    rows = db.execute(
        select(StockBalanceDB.quantity, PartDB)
        .join(PartDB, (PartDB.id == StockBalanceDB.part_id) & (PartDB.tenant_id == StockBalanceDB.tenant_id))
        .where(StockBalanceDB.tenant_id == tenant_id, StockBalanceDB.location_id == van.id, StockBalanceDB.quantity > 0)
    ).all()
    keep = dict(db.execute(
        select(LocationPartLevelDB.part_id, LocationPartLevelDB.max_level)
        .where(LocationPartLevelDB.tenant_id == tenant_id, LocationPartLevelDB.location_id == van.id)
    ).all())
    needed: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    if van.technician_id is not None:
        own = set(db.scalars(select(WorkOrderDB.id).where(
            WorkOrderDB.tenant_id == tenant_id, WorkOrderDB.assigned_to == van.technician_id,
            WorkOrderDB.status.not_in(CLOSED_STATUSES),
        )))
        # Imported here: availability.py is built on services of its own.
        from app.workshop.availability import reservations

        for part_id, promised in reservations(db, tenant_id).items():
            needed[part_id] = sum((each["quantity"] for each in promised if each["work_order_id"] in own), ZERO)
    default_id = ensure_default_location(db, tenant_id).id
    active = set(db.scalars(select(StockLocationDB.id).where(
        StockLocationDB.tenant_id == tenant_id, StockLocationDB.archived_at.is_(None),
    )))
    result = []
    for quantity, part in rows:
        surplus = quantity - max(keep.get(part.id, ZERO), needed[part.id])
        target_id = _source(part, default_id, active)
        if surplus > 0 and target_id != van.id:
            result.append({
                "part_id": part.id, "article_number": part.article_number, "name": part.name, "unit": part.unit,
                "stock": quantity, "needed": needed[part.id], "surplus": surplus, "target_location_id": target_id,
            })
    return sorted(result, key=lambda row: row["article_number"].upper())
