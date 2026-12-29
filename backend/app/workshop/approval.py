"""What the office approved, and whether it still holds.

Approving an order keeps two things on it (`work_orders.approved_basis`):

- the priced invoice basis. An approved order is shown and invoiced from it,
  so a price changed in the registers afterwards (an article, a customer's
  discount, the company's rates) cannot change the invoice unnoticed;
- the content it was made from: hours, material, travel, own prices,
  campaign, customer and text. When any of it changes, whoever changes it,
  the approval is withdrawn in the same transaction and the office approves
  the order again, at the prices that then apply.

Every service that changes an order calls `recheck` before it commits.
Marking an order invoiced compares once more, so a change that came another
way is caught there.
"""

import uuid

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.service import AuditAction, record
from app.workshop import billing
from app.workshop.models import (
    MachineDB,
    PartReturnDB,
    PartWithdrawalDB,
    WorkOrderChargeDB,
    WorkOrderDB,
    WorkOrderReviewDB,
)


# The parts of the content, as the history names them.
CONTENT_TEXT = {
    "hours": "debiterade timmar",
    "rate": "timpris",
    "material": "artiklar",
    "prices": "pris på artikel",
    "charges": "resor och övriga rader",
    "campaign": "kampanj",
    "customer": "kund eller maskin",
    "text": "texten om utfört arbete",
}


def _number(value: Decimal | None) -> str | None:
    """The same text for 2, 2.0 and 2.00."""
    return None if value is None else f"{Decimal(value).normalize():f}"


def content(db: Session, order: WorkOrderDB) -> dict:
    """What the order's basis is made from, apart from the registers' prices."""
    material: dict[uuid.UUID, Decimal] = {}
    for table, sign in ((PartWithdrawalDB, 1), (PartReturnDB, -1)):
        for part_id, quantity in db.execute(
            select(table.part_id, func.sum(table.quantity))
            .where(table.tenant_id == order.tenant_id, table.work_order_id == order.id)
            .group_by(table.part_id)
        ):
            material[part_id] = material.get(part_id, Decimal("0")) + sign * quantity
    charges = db.scalars(
        select(WorkOrderChargeDB)
        .where(WorkOrderChargeDB.tenant_id == order.tenant_id, WorkOrderChargeDB.work_order_id == order.id)
        .order_by(WorkOrderChargeDB.id).execution_options(populate_existing=True)
    )
    machine, customer = billing.machine_and_customer(db, order.tenant_id, order)
    return {
        "hours": _number(order.billed_hours),
        "rate": _number(order.hourly_rate),
        "material": {str(part_id): _number(quantity)
                     for part_id, quantity in sorted(material.items(), key=lambda item: str(item[0])) if quantity > 0},
        "prices": {str(part_id): _number(price)
                   for part_id, price in billing.part_prices(db, order.tenant_id, order.id).items()
                   if material.get(part_id, 0) > 0},
        "charges": [[str(row.id), row.kind, _number(row.quantity), _number(row.unit_price), row.note]
                    for row in charges],
        "campaign": str(order.campaign_id) if order.campaign_id else None,
        "customer": [str(customer.id) if customer else None, str(machine.id) if machine else None],
        "text": order.work_text,
    }


def changed_since(db: Session, order: WorkOrderDB) -> list[str]:
    """What differs from the approved content, in words; empty while the
    approval holds."""
    approved = (order.approved_basis or {}).get("content")
    if approved is None:
        return ["priserna var inte låsta"]
    current = content(db, order)
    return [text for key, text in CONTENT_TEXT.items() if approved.get(key) != current[key]]


def approve(db: Session, order: WorkOrderDB, basis: dict) -> None:
    order.approved_basis = {"content": content(db, order), "basis": billing.basis_to_json(basis)}


def approved_basis(db: Session, order: WorkOrderDB) -> dict | None:
    """The basis as it was approved, while the approval holds."""
    if order.status != "completed" or order.approved_at is None or changed_since(db, order):
        return None
    return {**billing.basis_from_json(order.approved_basis["basis"]), "locked_at": order.approved_at}


def withdraw(db: Session, order: WorkOrderDB, user_id: uuid.UUID, comment: str | None) -> None:
    order.approved_at = order.approved_by = order.approved_basis = None
    db.add(WorkOrderReviewDB(tenant_id=order.tenant_id, work_order_id=order.id, kind="approval_withdrawn",
                             comment=comment, user_id=user_id))
    record(db, AuditAction.WORK_ORDER_APPROVAL_WITHDRAWN, tenant_id=order.tenant_id, actor_id=user_id,
           entity_type="work_order", entity_id=order.id,
           details={"order_number": order.order_number, "comment": comment})


def recheck(db: Session, order: WorkOrderDB, user_id: uuid.UUID, why: str | None = None) -> bool:
    """Withdraw the approval if the order's content is no longer what was
    approved. In the caller's transaction, after its change. Returns
    whether it was withdrawn."""
    if order.status != "completed" or order.approved_at is None:
        return False
    db.flush()
    changes = changed_since(db, order)
    if not changes:
        return False
    withdraw(db, order, user_id, why or f"Ändrat: {', '.join(changes)}.")
    return True


def recheck_machine(db: Session, machine: MachineDB, user_id: uuid.UUID) -> None:
    """The machine has a new owner: its approved orders have another payer."""
    for order in db.scalars(
        select(WorkOrderDB).where(WorkOrderDB.tenant_id == machine.tenant_id, WorkOrderDB.machine_id == machine.id,
                                  WorkOrderDB.status == "completed", WorkOrderDB.approved_at.is_not(None))
        .with_for_update()
    ):
        recheck(db, order, user_id)
