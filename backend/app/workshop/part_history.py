"""What has happened to an article: its price changes, from the audit log,
and the machines it has been used on, from the withdrawals. The machines
are history only: the app never says that an article fits a machine it has
not been used on."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.service import AuditAction, list_entries
from app.workshop.common import not_found
from app.workshop.models import MachineDB, PartDB, PartReturnDB, PartWithdrawalDB, WorkOrderDB


MAX_PRICES = 50
MAX_MACHINES = 25


def _prices(db: Session, tenant_id: uuid.UUID, part_id: uuid.UUID) -> list[dict]:
    return [
        {"created_at": entry.created_at, "actor_email": email, "price": entry.details.get("price"),
         "before": entry.details.get("from"), "after": entry.details.get("to"),
         "price_file": entry.details.get("price_file"), "undone": bool(entry.details.get("setup_import_undone"))}
        for entry, email in list_entries(db, tenant_id=tenant_id, all_tenants=False, limit=MAX_PRICES,
                                         actions=[AuditAction.PART_PRICE_CHANGED.value], entity_type="part",
                                         entity_id=part_id)
    ]


def _machines(db: Session, tenant_id: uuid.UUID, part_id: uuid.UUID) -> list[dict]:
    def per_order(model):
        return (select(model.work_order_id, func.sum(model.quantity).label("quantity"),
                       func.max(model.created_at).label("last"))
                .where(model.tenant_id == tenant_id, model.part_id == part_id).group_by(model.work_order_id)
                .subquery())

    taken, back = per_order(PartWithdrawalDB), per_order(PartReturnDB)
    net = taken.c.quantity - func.coalesce(back.c.quantity, 0)
    rows = db.execute(
        select(MachineDB, func.count(), func.sum(net), func.max(taken.c.last))
        .select_from(taken).outerjoin(back, back.c.work_order_id == taken.c.work_order_id)
        .join(WorkOrderDB, (WorkOrderDB.id == taken.c.work_order_id) & (WorkOrderDB.tenant_id == tenant_id))
        .join(MachineDB, (MachineDB.id == WorkOrderDB.machine_id) & (MachineDB.tenant_id == tenant_id))
        .where(net > 0).group_by(MachineDB.id)
        .order_by(func.max(taken.c.last).desc()).limit(MAX_MACHINES)
    ).all()
    return [{"machine_id": machine.id, "machine_number": machine.machine_number,
             "name": machine.model,
             "orders": orders, "quantity": quantity, "last_used": last}
            for machine, orders, quantity, last in rows]


def part_history(db: Session, tenant_id: uuid.UUID, part_id: uuid.UUID) -> dict:
    if db.scalar(select(PartDB.id).where(PartDB.id == part_id, PartDB.tenant_id == tenant_id)) is None:
        raise not_found("Part")
    return {"prices": _prices(db, tenant_id, part_id), "machines": _machines(db, tenant_id, part_id)}
