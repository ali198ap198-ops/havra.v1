"""What of the stock is spoken for.

A part's stock (fysiskt) is what the ledger says. Of that, open work orders
have reserved what is planned on them and not yet taken: planned quantity
less what is already on the job and less what the job waits for on order.
Available (tillgängligt) is the stock less the reservations. Ordered
(beställt) is what is on sent purchase orders and not received.

Nothing is stored: the numbers follow the planned parts, the withdrawals
and the orders. A reservation never stops a withdrawal; the app shows it.
"""

import uuid

from collections import defaultdict
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.workshop.common import CLOSED_STATUSES
from app.workshop.models import (
    PartReturnDB,
    PartWithdrawalDB,
    WorkOrderBackorderDB,
    WorkOrderDB,
    WorkOrderPlannedPartDB,
)
from app.workshop.purchasing_service import on_order, waiting_for_orders


ZERO = Decimal("0")


def reservations(db: Session, tenant_id: uuid.UUID) -> dict[uuid.UUID, list[dict]]:
    """Part id -> what each open work order has reserved, the order planned
    first first."""
    planned = db.execute(
        select(WorkOrderPlannedPartDB.part_id, WorkOrderPlannedPartDB.quantity, WorkOrderDB.id,
               WorkOrderDB.order_number, WorkOrderDB.planned_date)
        .join(WorkOrderDB, (WorkOrderDB.id == WorkOrderPlannedPartDB.work_order_id)
              & (WorkOrderDB.tenant_id == WorkOrderPlannedPartDB.tenant_id))
        .where(WorkOrderPlannedPartDB.tenant_id == tenant_id, WorkOrderDB.status.not_in(CLOSED_STATUSES))
        .order_by(WorkOrderDB.planned_date.asc().nulls_last(), WorkOrderDB.order_number)
    ).all()
    if not planned:
        return {}
    orders = {order_id for _, _, order_id, _, _ in planned}
    covered: dict[tuple[uuid.UUID, uuid.UUID], Decimal] = defaultdict(lambda: ZERO)
    waiting = WorkOrderBackorderDB.quantity - WorkOrderBackorderDB.received_quantity
    for model, amount, sign, condition in (
        (PartWithdrawalDB, PartWithdrawalDB.quantity, 1, True),
        (PartReturnDB, PartReturnDB.quantity, -1, True),
        (WorkOrderBackorderDB, waiting, 1, WorkOrderBackorderDB.cancelled_at.is_(None)),
    ):
        query = (
            select(model.work_order_id, model.part_id, func.sum(amount))
            .where(model.tenant_id == tenant_id, model.work_order_id.in_(orders))
            .group_by(model.work_order_id, model.part_id)
        )
        if condition is not True:
            query = query.where(condition)
        for order_id, part_id, quantity in db.execute(query):
            covered[order_id, part_id] += sign * quantity
    reserved: dict[uuid.UUID, list[dict]] = defaultdict(list)
    for part_id, quantity, order_id, number, day in planned:
        left = quantity - max(covered[order_id, part_id], ZERO)
        if left > 0:
            reserved[part_id].append({"work_order_id": order_id, "order_number": number, "planned_date": day,
                                      "quantity": left})
    return dict(reserved)


def reserved_totals(db: Session, tenant_id: uuid.UUID) -> dict[uuid.UUID, Decimal]:
    return {part_id: sum((line["quantity"] for line in lines), ZERO)
            for part_id, lines in reservations(db, tenant_id).items()}


def availability(db: Session, tenant_id: uuid.UUID) -> list[dict]:
    """Every part with something reserved, on order, or waited for."""
    reserved = reservations(db, tenant_id)
    ordered = on_order(db, tenant_id)
    waiting = waiting_for_orders(db, tenant_id)
    return [
        {
            "part_id": part_id,
            "reserved": sum((line["quantity"] for line in reserved.get(part_id, [])), ZERO),
            "on_order": ordered.get(part_id, ZERO),
            "for_orders": waiting.get(part_id, ZERO),
            "reserved_for": reserved.get(part_id, []),
        }
        for part_id in sorted(set(reserved) | set(ordered) | set(waiting), key=str)
    ]
