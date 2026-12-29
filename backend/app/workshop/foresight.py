"""What the open work orders will need, before anyone has asked for it.

Two sources, never mixed up in what the app says:

- planned: the office has planned the part on the order, so it is reserved
  (availability.py);
- expected: nobody has planned it, but earlier jobs used it. For a service
  that is the last service of the same kind; for another job, the parts at
  least half of the similar jobs on the same machine model used.

Everything is counted from the workshop's own records when it is read:
nothing is stored, no language model is asked, and nothing is about how a
person works. An expected need reserves nothing and stops nothing.
"""

import re
import uuid

from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.workshop import availability
from app.workshop.common import CLOSED_STATUSES, INTERNAL_ORDER_NUMBERS, get_work_order, now
from app.workshop.field_service import _interval, _net_quantities_per_order
from app.workshop.lots import today
from app.workshop.models import (
    MachineDB,
    PartDB,
    PartWithdrawalDB,
    WorkOrderBackorderDB,
    WorkOrderDB,
    WorkOrderPlannedPartDB,
)
from app.workshop.purchasing_service import on_order, waiting_for_orders


ZERO = Decimal("0")

# A part is expected when at least this many similar jobs, and at least half
# of them, used it. One job alone says too little.
MIN_SIMILAR = 2
# Only the latest similar jobs count.
MAX_SIMILAR = 10

# "Runs out": usage over this many days, from at least this many withdrawals.
USAGE_DAYS, USAGE_MIN_DAYS, USAGE_MIN_WITHDRAWALS = 90, 14, 3
# Days to get a part when no lead time is registered.
DEFAULT_LEAD_DAYS = 7

_WORD = re.compile(r"[a-zåäöé]+")
_ENDINGS = ("arna", "erna", "orna", "ande", "ende", "aget", "age", "ret", "en", "et", "ar", "or", "er", "na", "a", "e", "n")
# Words that say nothing about which parts a job needs.
_EMPTY = {"service", "kontrollera", "kontroll", "kontrollerat", "maskin", "maskinen", "kunden", "trasig", "trasigt",
          "fungerar", "byter", "bytt", "reparera", "reparation", "behöver", "under", "efter", "innan", "måste",
          "klart", "vänster", "höger", "enligt", "provkört", "provkörd"}


def stem(word: str) -> str:
    """The word without its Swedish ending: "slangen" and "slangar" are
    both "slang"."""
    for ending in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[:-len(ending)]
    return word


def topics(text: str | None) -> set[str]:
    """What a job is about, as the start of its longer words: "Gnissel från
    bromsar" and "bromsarna gnisslar" have the same topics."""
    return {stem(word)[:5] for word in _WORD.findall((text or "").lower()) if len(word) >= 5 and word not in _EMPTY}


def _said(order: WorkOrderDB) -> str:
    return f"{order.description or ''} {order.work_text or ''}"


def is_before(job: WorkOrderDB, order: WorkOrderDB) -> bool:
    """Whether the job was done before the order, or the order is not done."""
    return order.completed_at is None or (job.completed_at is not None and job.completed_at < order.completed_at)


def kits(db: Session, tenant_id: uuid.UUID, orders: list[WorkOrderDB]) -> dict[uuid.UUID, dict]:
    """Work order id -> what earlier jobs say it will need: the earlier job
    it is taken from, how many similar jobs there were (None for a service)
    and part id -> quantity. Orders with nothing to go by are left out."""
    machines = {m.id: m for m in db.scalars(select(MachineDB).where(
        MachineDB.tenant_id == tenant_id, MachineDB.id.in_({o.machine_id for o in orders if o.machine_id}),
    ))} if orders else {}
    if not machines:
        return {}
    earlier: dict[str, list[tuple[WorkOrderDB, MachineDB]]] = defaultdict(list)
    for order, machine in db.execute(
        select(WorkOrderDB, MachineDB)
        .join(MachineDB, (MachineDB.id == WorkOrderDB.machine_id) & (MachineDB.tenant_id == WorkOrderDB.tenant_id))
        .where(WorkOrderDB.tenant_id == tenant_id, WorkOrderDB.status.in_(CLOSED_STATUSES),
               func.lower(MachineDB.model).in_({m.model.lower() for m in machines.values()}))
        .order_by(WorkOrderDB.completed_at.desc().nulls_last(), WorkOrderDB.order_number.desc())
    ):
        earlier[machine.model.lower()].append((order, machine))

    matches: dict[uuid.UUID, tuple[int | None, bool, list[tuple[WorkOrderDB, MachineDB]]]] = {}
    for order in orders:
        machine = machines.get(order.machine_id)
        if machine is None:
            continue
        # The same machine first, each group newest first. For a job that is
        # done, only those done before it.
        candidates = sorted((each for each in earlier[machine.model.lower()]
                             if each[0].id != order.id and is_before(each[0], order)),
                            key=lambda each: each[1].id != machine.id)
        wanted = _interval(order.description) or _interval(order.work_text)
        if wanted is not None:
            found = [each for each in candidates
                     if wanted in (_interval(each[0].description), _interval(each[0].work_text))]
        elif "service" in _said(order).lower():
            found = [each for each in candidates if each[1].id == machine.id and "service" in _said(each[0]).lower()]
        else:
            about = topics(order.description)
            found = [each for each in candidates if about & topics(_said(each[0]))][:MAX_SIMILAR]
            if len(found) >= MIN_SIMILAR:
                matches[order.id] = (None, True, found)
            continue
        if found:
            matches[order.id] = (wanted, False, found)

    fitted = _net_quantities_per_order(db, tenant_id, list({o.id for _, _, found in matches.values() for o, _ in found}))
    result = {}
    for order in orders:
        if order.id not in matches:
            continue
        wanted, similar, found = matches[order.id]
        used = [(each, other, {p: q for p, q in fitted[each.id].items() if q > 0}) for each, other in found]
        if similar:
            times = Counter(part_id for _, _, parts in used for part_id in parts)
            common = {part_id for part_id, count in times.items() if count >= MIN_SIMILAR and count * 2 >= len(used)}
            # The amount the latest of them used.
            quantities = {part_id: next(parts[part_id] for _, _, parts in used if part_id in parts) for part_id in common}
            source = next((each for each in used if common & set(each[2])), None)
        else:
            source = next((each for each in used if each[2]), None)
            quantities = source[2] if source else {}
        if source is None or not quantities:
            continue
        result[order.id] = {
            "order": source[0], "machine": source[1], "same_machine": source[1].id == order.machine_id,
            "interval_hours": wanted, "similar_jobs": len(used) if similar else None, "quantities": quantities,
        }
    return result


def service_kit(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID) -> dict | None:
    """The parts the last service of the same kind used, so nobody has to
    look them up in old orders. First choice: the same machine at the same
    interval, then another machine of the same model at that interval; for
    an order without an interval that says service, the machine's last
    service. For any other job, what similar jobs on the model usually
    used. None when there is nothing to go by."""
    work_order = get_work_order(db, tenant_id, work_order_id)
    kit = kits(db, tenant_id, [work_order]).get(work_order.id)
    if kit is None:
        return None
    parts = db.scalars(
        select(PartDB).where(PartDB.tenant_id == tenant_id, PartDB.id.in_(list(kit["quantities"])))
        .options(selectinload(PartDB.balances)).order_by(PartDB.name)
    )
    source = kit["order"]
    return {
        "work_order_id": source.id, "order_number": source.order_number, "completed_at": source.completed_at,
        "text": source.description or source.work_text, "interval_hours": kit["interval_hours"],
        "similar_jobs": kit["similar_jobs"], "same_machine": kit["same_machine"],
        "machine_number": kit["machine"].machine_number, "model": kit["machine"].model,
        "parts": [
            {"part_id": part.id, "article_number": part.article_number, "name": part.name, "unit": part.unit,
             "quantity": kit["quantities"][part.id], "stock": part.stock_quantity}
            for part in parts
        ],
    }


def _reason(kit: dict) -> str:
    """Why a part is expected, in words."""
    number = kit["order"].order_number
    if kit["similar_jobs"] is not None:
        return f"gick åt på liknande jobb, senast order {number}"
    return f"gick åt vid förra servicen, order {number}"


def needs(db: Session, tenant_id: uuid.UUID) -> dict[uuid.UUID, dict]:
    """Part id -> its stock and every open work order that will need it,
    the order planned first first. Parts nobody needs are left out."""
    orders = {o.id: o for o in db.scalars(select(WorkOrderDB).where(
        WorkOrderDB.tenant_id == tenant_id, WorkOrderDB.status.not_in(CLOSED_STATUSES),
        WorkOrderDB.order_number.not_in(INTERNAL_ORDER_NUMBERS),
    ))}
    lines: dict[uuid.UUID, list[dict]] = defaultdict(list)

    def add(part_id: uuid.UUID, order: WorkOrderDB, quantity: Decimal, kind: str, reason: str | None) -> None:
        lines[part_id].append({
            "work_order_id": order.id, "order_number": order.order_number, "planned_date": order.planned_date,
            "assigned_to": order.assigned_to, "quantity": quantity, "kind": kind, "reason": reason,
        })

    for part_id, reserved in availability.reservations(db, tenant_id).items():
        for line in reserved:
            if line["work_order_id"] in orders:
                add(part_id, orders[line["work_order_id"]], line["quantity"], "planned", None)

    # Once material has been taken or ordered for a job, whoever does it knows
    # better than the history: only untouched jobs get expected needs.
    touched = set()
    for table in (PartWithdrawalDB, WorkOrderBackorderDB):
        touched |= set(db.scalars(select(table.work_order_id).where(
            table.tenant_id == tenant_id, table.work_order_id.in_(orders)).distinct()))
    planned = set(db.execute(
        select(WorkOrderPlannedPartDB.work_order_id, WorkOrderPlannedPartDB.part_id)
        .where(WorkOrderPlannedPartDB.tenant_id == tenant_id, WorkOrderPlannedPartDB.work_order_id.in_(orders))
    ).all()) if orders else set()
    untouched = [order for order_id, order in orders.items() if order_id not in touched]
    for order_id, kit in kits(db, tenant_id, untouched).items():
        for part_id, quantity in kit["quantities"].items():
            if (order_id, part_id) not in planned:
                add(part_id, orders[order_id], quantity, "expected", _reason(kit))
    if not lines:
        return {}

    coming, waiting = on_order(db, tenant_id), waiting_for_orders(db, tenant_id)
    result = {}
    for part in db.scalars(select(PartDB).where(PartDB.tenant_id == tenant_id, PartDB.id.in_(list(lines)))
                           .options(selectinload(PartDB.balances))):
        found = sorted(lines[part.id], key=lambda line: (line["planned_date"] is None, line["planned_date"] or now().date(),
                                                         line["order_number"]))
        totals = {kind: sum((line["quantity"] for line in found if line["kind"] == kind), ZERO)
                  for kind in ("planned", "expected")}
        result[part.id] = {
            "part": part, "stock": part.stock_quantity, "reserved": totals["planned"], "expected": totals["expected"],
            # On its way and not already promised to a job that waits for it.
            "on_order": max(coming.get(part.id, ZERO) - waiting.get(part.id, ZERO), ZERO), "lines": found,
        }
    return result


def missing(need: dict) -> Decimal:
    """How much more the coming jobs need than there is and is on its way."""
    return max(need["reserved"] + need["expected"] - max(need["stock"], ZERO) - need["on_order"], ZERO)


def running_out(db: Session, tenant_id: uuid.UUID) -> list[dict]:
    """Parts that at the pace of the last months run out before a delivery
    ordered today would arrive. Those under their minimum level or on order
    already are left out: the purchase suggestions have them."""
    at = now()
    rows = db.execute(
        select(PartWithdrawalDB.part_id, func.sum(PartWithdrawalDB.quantity), func.count(),
               func.min(PartWithdrawalDB.created_at))
        .where(PartWithdrawalDB.tenant_id == tenant_id,
               PartWithdrawalDB.created_at >= at - timedelta(days=USAGE_DAYS))
        .group_by(PartWithdrawalDB.part_id).having(func.count() >= USAGE_MIN_WITHDRAWALS)
    ).all()
    if not rows:
        return []
    coming, reserved = on_order(db, tenant_id), availability.reserved_totals(db, tenant_id)
    parts = {p.id: p for p in db.scalars(select(PartDB).where(
        PartDB.tenant_id == tenant_id, PartDB.id.in_([row[0] for row in rows])).options(selectinload(PartDB.balances)))}
    found = []
    for part_id, used, _, first in rows:
        part = parts[part_id]
        free = part.stock_quantity - reserved.get(part_id, ZERO)
        if free <= 0 or coming.get(part_id, ZERO) > 0 or (part.min_level is not None and part.stock_quantity < part.min_level):
            continue
        per_day = Decimal(used) / max((at - first).days, USAGE_MIN_DAYS)
        days = int(free / per_day)
        if days <= (DEFAULT_LEAD_DAYS if part.lead_time_days is None else part.lead_time_days):
            found.append({"part": part, "free": free, "days": days, "lead_time_days": part.lead_time_days})
    return sorted(found, key=lambda each: (each["days"], each["part"].article_number))


def late_reasons(db: Session, tenant_id: uuid.UUID, orders: dict[uuid.UUID, WorkOrderDB],
                 needed: dict[uuid.UUID, dict] | None = None) -> dict[uuid.UUID, list[str]]:
    """Of these open jobs: those that are late or have a reason to become
    it, and why. The assistant and the key figures count the same. `needed`:
    what needs() has answered, when the caller has asked already."""
    day = today()
    why: dict[uuid.UUID, list[str]] = defaultdict(list)
    for order in orders.values():
        if order.planned_date is None:
            continue
        if order.planned_date < day:
            why[order.id].append(f"redan försenad, planerad {order.planned_date.isoformat()}")
        elif order.assigned_to is None and order.planned_date <= day + timedelta(days=2):
            when = {0: "idag", 1: "imorgon"}.get((order.planned_date - day).days, order.planned_date.isoformat())
            why[order.id].append(f"ingen tekniker, planerad {when}")
    for need in (needs(db, tenant_id) if needed is None else needed).values():
        if missing(need) > 0:
            part = need["part"]
            for line in need["lines"]:
                if line["work_order_id"] in orders and line["planned_date"] is not None:
                    sure = "saknas" if line["kind"] == "planned" else "fattas troligen, efter tidigare jobb"
                    why[line["work_order_id"]].append(f"{part.article_number} {part.name} {sure}")
    for order_id, name in db.execute(
        select(WorkOrderBackorderDB.work_order_id, PartDB.name)
        .join(PartDB, PartDB.id == WorkOrderBackorderDB.part_id)
        .where(WorkOrderBackorderDB.tenant_id == tenant_id, WorkOrderBackorderDB.cancelled_at.is_(None),
               WorkOrderBackorderDB.received_quantity < WorkOrderBackorderDB.quantity)
    ):
        if order_id in orders:
            why[order_id].append(f"väntar på beställd {name}")
    return why
