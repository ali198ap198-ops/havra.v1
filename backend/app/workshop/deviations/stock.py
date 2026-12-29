"""What does not add up in the stock, found in the workshop's own records.

Every function reads the database as it is now and writes nothing. The page
Avvikelser and the assistant both show what these find (service.py)."""

import uuid

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.core.config import settings
from app.workshop.common import CLOSED_STATUSES, INTERNAL_ORDER_NUMBERS, now
from app.workshop.deviations.kinds import BLIND_KEY, Finding, source
from app.workshop.integration import service as integration_service
from app.workshop.lots import today
from app.workshop.models import (
    PartDB,
    PartWithdrawalDB,
    PurchaseOrderDB,
    PurchaseOrderLineDB,
    ReconciliationDB,
    StockBalanceDB,
    StockCountDB,
    StockCountEntryDB,
    StockCountLineDB,
    StockCountUnknownDB,
    StockLocationDB,
    StockLotBalanceDB,
    StockLotDB,
    StockMovementDB,
    WorkOrderDB,
    WorkOrderPlannedPartDB,
)


ZERO = Decimal("0")

# A batch whose best-before date is this close is "about to expire".
EXPIRY_DAYS = 30
# Unusually high usage: the last 30 days against the average per 30 days
# in the 90 before; at least twice as much and at least 3 units more.
USAGE_DAYS, USAGE_BASE_DAYS = 30, 90
USAGE_FACTOR, USAGE_MIN_EXTRA = Decimal("2"), Decimal("3")
# Corrections by counts of one part at one place within a year.
RECURRING_DAYS, RECURRING_COUNTS = 365, 3
# Stock nobody has touched for a year, worth more than this; the ones that
# tie up the most.
SLOW_DAYS, SLOW_VALUE, SLOW_LIMIT = 365, Decimal("500"), 50
# The price on the latest order against the register's.
PRICE_CHANGE = Decimal("0.20")
SOON_DAYS = 2

COUNT_REASON_TEXT = {
    "damaged": "skadad", "expired": "utgånget datum", "misplaced": "fel plats",
    "registration_error": "registreringsfel", "found": "hittad", "other": "annat",
}


def number(value: Decimal) -> str:
    """2.500 -> "2,5", 3.000 -> "3"."""
    return f"{Decimal(value).normalize():f}".replace(".", ",")


def signed(value: Decimal) -> str:
    return f"{'+' if value > 0 else ''}{number(value)}"


def kr(value: Decimal) -> str:
    return f"{value:.2f}".replace(".", ",") + " kr"


def label(part: PartDB) -> str:
    return f"{part.article_number} {part.name}"


def part_source(part: PartDB) -> dict:
    return source("part", part.id, label(part))


def value(part: PartDB, quantity: Decimal) -> tuple[Decimal | None, str | None]:
    """What the quantity is worth, and whether that is at the purchase
    price or, for a part without one, the sales price."""
    price, basis = (part.purchase_price, "purchase") if part.purchase_price is not None else (part.unit_price, "sales")
    if price is None:
        return None, None
    return (abs(quantity) * price).quantize(Decimal("0.01")), basis


# -------------------------
# Balances
# -------------------------

def negative_balances(db: Session, tenant_id: uuid.UUID) -> list[tuple[PartDB, StockLocationDB, Decimal]]:
    return [
        (part, location, quantity)
        for part, location, quantity in db.execute(
            select(PartDB, StockLocationDB, StockBalanceDB.quantity)
            .join(StockBalanceDB, (StockBalanceDB.part_id == PartDB.id) & (StockBalanceDB.tenant_id == PartDB.tenant_id))
            .join(StockLocationDB, StockLocationDB.id == StockBalanceDB.location_id)
            .where(StockBalanceDB.tenant_id == tenant_id, StockBalanceDB.quantity < 0)
            .order_by(StockBalanceDB.quantity, PartDB.article_number)
        ).all()
    ]


def negatives(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    rows = negative_balances(db, tenant_id)
    if not rows:
        return []
    # Where the part is instead: the place with the most of it.
    elsewhere: dict[uuid.UUID, tuple[StockLocationDB, Decimal]] = {}
    for part_id, location, quantity in db.execute(
        select(StockBalanceDB.part_id, StockLocationDB, StockBalanceDB.quantity)
        .join(StockLocationDB, StockLocationDB.id == StockBalanceDB.location_id)
        .where(StockBalanceDB.tenant_id == tenant_id, StockBalanceDB.quantity > 0,
               StockBalanceDB.part_id.in_({part.id for part, _, _ in rows}))
        .order_by(StockBalanceDB.quantity.desc(), StockLocationDB.code)
    ):
        elsewhere.setdefault(part_id, (location, quantity))
    found = []
    for part, location, quantity in rows:
        text = f"{label(part)}: {number(quantity)} {part.unit} på {location.name} (negativt saldo)"
        kind, sources = "negative_stock", [part_source(part)]
        if part.id in elsewhere and elsewhere[part.id][1] >= -quantity:
            place, there = elsewhere[part.id]
            kind = "missed_transfer" if location.kind == "vehicle" else "wrong_location"
            text += f". På {place.name} finns {number(there)} {part.unit}"
        amount, basis = value(part, quantity)
        found.append(Finding(
            kind, f"negative:{part.id}:{location.id}", text, signature=number(quantity), part_id=part.id,
            location_id=location.id, quantity=quantity, amount=amount, amount_basis=basis,
            confidence="medium" if kind != "negative_stock" else "high", sources=sources,
        ))
    return found


def below_minimum(db: Session, tenant_id: uuid.UUID) -> list[tuple[PartDB, Decimal]]:
    """Parts whose total stock (every location) is below their minimum."""
    total = (
        select(StockBalanceDB.part_id, func.sum(StockBalanceDB.quantity).label("quantity"))
        .where(StockBalanceDB.tenant_id == tenant_id)
        .group_by(StockBalanceDB.part_id)
        .subquery()
    )
    quantity = func.coalesce(total.c.quantity, 0)
    return [
        (part, Decimal(found))
        for part, found in db.execute(
            select(PartDB, quantity)
            .outerjoin(total, total.c.part_id == PartDB.id)
            .where(PartDB.tenant_id == tenant_id, PartDB.min_level.is_not(None), quantity < PartDB.min_level)
            .order_by(PartDB.article_number)
        ).all()
    ]


def low(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    return [
        Finding("below_min", f"below_min:{part.id}",
                f"{label(part)}: {number(quantity)} av minst {number(part.min_level)} {part.unit}",
                signature="empty" if quantity <= 0 else "low", part_id=part.id, quantity=quantity, confidence="high",
                sources=[part_source(part)], points=[(1, "Artikeln är slut")] if quantity <= 0 else [])
        for part, quantity in below_minimum(db, tenant_id)
    ]


# -------------------------
# Counts
# -------------------------

def counted_now(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    """Counted but not decided: the difference is the one the count was
    registered with, as Avstämning and Inventering show it."""
    found = []

    def add(key: str, part: PartDB, location: StockLocationDB, counted: Decimal, expected: Decimal, where: dict,
            moved: bool, lot: StockLotDB | None) -> None:
        diff = Decimal(counted) - Decimal(expected)
        if diff == 0:
            return
        amount, basis = value(part, diff)
        batch = f", parti {lot.number}" if lot else ""
        text = (f"{label(part)} på {location.name}{batch}: räknat {number(counted)}, systemet {number(expected)} "
                f"({signed(diff)} {part.unit})")
        found.append(Finding(
            "count_difference", key, text + (". Saldot har ändrats sedan räkningen" if moved else ""),
            signature=number(diff), part_id=part.id, location_id=location.id, quantity=diff, amount=amount,
            amount_basis=basis, confidence="low" if moved else "high", sources=[part_source(part), where],
            action="Saldot har ändrats sedan räkningen. Räkna artikeln en gång till." if moved else None,
        ))

    lot_balance = and_(StockLotBalanceDB.lot_id == ReconciliationDB.lot_id,
                       StockLotBalanceDB.location_id == ReconciliationDB.location_id)
    balance = and_(StockBalanceDB.part_id == ReconciliationDB.part_id,
                   StockBalanceDB.location_id == ReconciliationDB.location_id,
                   StockBalanceDB.tenant_id == ReconciliationDB.tenant_id)
    for row, part, location, lot, in_lot, whole in db.execute(
        select(ReconciliationDB, PartDB, StockLocationDB, StockLotDB, StockLotBalanceDB.quantity, StockBalanceDB.quantity)
        .join(PartDB, (PartDB.id == ReconciliationDB.part_id) & (PartDB.tenant_id == tenant_id))
        .join(StockLocationDB, StockLocationDB.id == ReconciliationDB.location_id)
        .outerjoin(StockLotDB, StockLotDB.id == ReconciliationDB.lot_id)
        .outerjoin(StockLotBalanceDB, lot_balance)
        .outerjoin(StockBalanceDB, balance)
        .where(ReconciliationDB.tenant_id == tenant_id, ReconciliationDB.status == "pending")
        .order_by(ReconciliationDB.created_at)
    ):
        current = Decimal((in_lot if row.lot_id else whole) or 0)
        add(f"reconciliation:{row.id}", part, location, row.actual_quantity, row.expected_quantity,
            source("reconciliation", row.id, "Avstämning"), current != row.expected_quantity, lot)

    counted = (
        select(StockCountEntryDB.line_id, func.sum(StockCountEntryDB.quantity).label("quantity"))
        .join(StockCountLineDB, and_(StockCountLineDB.id == StockCountEntryDB.line_id,
                                     StockCountLineDB.round == StockCountEntryDB.round))
        .join(StockCountDB, StockCountDB.id == StockCountLineDB.count_id)
        .where(StockCountDB.tenant_id == tenant_id, StockCountDB.status == "review")
        .group_by(StockCountEntryDB.line_id).subquery()
    )
    moved = exists().where(
        StockMovementDB.tenant_id == tenant_id, StockMovementDB.part_id == StockCountLineDB.part_id,
        StockMovementDB.location_id == StockCountLineDB.location_id,
        or_(StockCountLineDB.lot_id.is_(None), StockMovementDB.lot_id == StockCountLineDB.lot_id),
        StockMovementDB.sequence > StockCountLineDB.expected_sequence,
    )
    for line_id, quantity, expected, has_moved, part, location, lot, count_id, name, blind in db.execute(
        select(StockCountLineDB.id, counted.c.quantity, StockCountLineDB.expected_quantity, moved,
               PartDB, StockLocationDB, StockLotDB, StockCountDB.id, StockCountDB.name, StockCountDB.blind)
        .join(counted, counted.c.line_id == StockCountLineDB.id)
        .join(StockCountDB, StockCountDB.id == StockCountLineDB.count_id)
        .join(PartDB, PartDB.id == StockCountLineDB.part_id)
        .join(StockLocationDB, StockLocationDB.id == StockCountLineDB.location_id)
        .outerjoin(StockLotDB, StockLotDB.id == StockCountLineDB.lot_id)
        .where(StockCountLineDB.expected_quantity.is_not(None),
               counted.c.quantity != StockCountLineDB.expected_quantity)
        .order_by(PartDB.article_number, StockLocationDB.code)
    ):
        add(f"{BLIND_KEY if blind else 'count_line:'}{line_id}", part, location, quantity, expected,
            source("stock_count", count_id, name), has_moved, lot)
    return found


def unknown_articles(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    found = []
    for unknown, count, location in db.execute(
        select(StockCountUnknownDB, StockCountDB, StockLocationDB)
        .join(StockCountDB, StockCountDB.id == StockCountUnknownDB.count_id)
        .join(StockLocationDB, StockLocationDB.id == StockCountUnknownDB.location_id)
        .where(StockCountUnknownDB.tenant_id == tenant_id, StockCountUnknownDB.resolution.is_(None),
               StockCountDB.status.in_(("counting", "review")))
        .order_by(StockCountUnknownDB.created_at)
    ):
        code = f" (nummer {unknown.code})" if unknown.code else ""
        found.append(Finding(
            "unknown_article", f"unknown:{unknown.id}",
            f"{unknown.description}{code}: {number(unknown.quantity)} hittade på {location.name} utan att finnas i registret",
            location_id=location.id, quantity=unknown.quantity, confidence="high",
            sources=[source("stock_count", count.id, count.name)],
            points=[(1, "Inventeringen kan inte godkännas förrän den är löst")],
        ))
    return found


def corrected(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    """What approved counts changed in the last 30 days. Stock written off
    without another reason is suspected shrinkage; the rest is confirmed."""
    rows = db.execute(
        select(StockMovementDB.part_id, StockMovementDB.quantity, StockMovementDB.id, StockCountLineDB.reason)
        .outerjoin(StockCountLineDB, and_(
            StockCountLineDB.count_id == StockMovementDB.stock_count_id,
            StockCountLineDB.part_id == StockMovementDB.part_id,
            StockCountLineDB.location_id == StockMovementDB.location_id,
            StockCountLineDB.lot_id.is_not_distinct_from(StockMovementDB.lot_id),
        ))
        .where(StockMovementDB.tenant_id == tenant_id, StockMovementDB.created_at >= now() - timedelta(days=USAGE_DAYS),
               StockMovementDB.kind.in_(("count_adjustment", "stock_count")))
        .order_by(StockMovementDB.sequence)
    ).all()
    lost: dict[uuid.UUID, dict] = {}
    settled: dict[uuid.UUID, dict] = {}
    for part_id, quantity, movement_id, reason in rows:
        suspect = quantity < 0 and reason in (None, "shrinkage")
        entry = (lost if suspect else settled).setdefault(part_id, {"quantity": ZERO, "last": None, "reasons": []})
        entry["quantity"] += quantity
        entry["last"] = movement_id
        if reason in COUNT_REASON_TEXT and COUNT_REASON_TEXT[reason] not in entry["reasons"]:
            entry["reasons"].append(COUNT_REASON_TEXT[reason])
    parts = _parts(db, tenant_id, {*lost, *settled})
    found = []
    for part_id, entry in sorted(lost.items(), key=lambda item: (item[1]["quantity"], parts[item[0]].article_number)):
        part, quantity = parts[part_id], -entry["quantity"]
        amount, basis = value(part, quantity)
        found.append(Finding(
            "shrinkage", f"shrinkage:{part.id}",
            f"{label(part)}: {number(quantity)} {part.unit} nedskrivet vid inventering senaste {USAGE_DAYS} dagarna (svinn)",
            signature=str(entry["last"]), part_id=part.id, quantity=-quantity, amount=amount, amount_basis=basis,
            confidence="medium", sources=[part_source(part)],
        ))
    for part_id, entry in sorted(settled.items(), key=lambda item: parts[item[0]].article_number):
        part = parts[part_id]
        amount, basis = value(part, entry["quantity"])
        why = f" ({', '.join(entry['reasons'])})" if entry["reasons"] else ""
        found.append(Finding(
            "confirmed_difference", f"confirmed:{part.id}",
            f"{label(part)}: {signed(entry['quantity'])} {part.unit} rättat vid inventering senaste {USAGE_DAYS} dagarna{why}",
            signature=str(entry["last"]), part_id=part.id, quantity=entry["quantity"], amount=amount, amount_basis=basis,
            confidence="high", sources=[part_source(part)],
        ))
    return found


def recurring(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    document = func.coalesce(StockMovementDB.stock_count_id, StockMovementDB.reconciliation_id)
    times = func.count(func.distinct(document))
    found = []
    for part, location, count in db.execute(
        select(PartDB, StockLocationDB, times)
        .join(StockMovementDB, (StockMovementDB.part_id == PartDB.id) & (StockMovementDB.tenant_id == tenant_id))
        .join(StockLocationDB, StockLocationDB.id == StockMovementDB.location_id)
        .where(PartDB.tenant_id == tenant_id, StockMovementDB.kind.in_(("count_adjustment", "stock_count")),
               StockMovementDB.created_at >= now() - timedelta(days=RECURRING_DAYS))
        .group_by(PartDB.id, StockLocationDB.id).having(times >= RECURRING_COUNTS)
        .order_by(times.desc(), PartDB.article_number)
    ):
        found.append(Finding(
            "recurring_count_error", f"recurring:{part.id}:{location.id}",
            f"{label(part)} på {location.name}: saldot har rättats {count} gånger de senaste 12 månaderna",
            signature=str(count), part_id=part.id, location_id=location.id, confidence="high", sources=[part_source(part)],
        ))
    return found


# -------------------------
# Material for jobs
# -------------------------

def shortfalls(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    """Withdrawals to open orders that took more than there was."""
    found = []
    for part, order, shortfall in db.execute(
        select(PartDB, WorkOrderDB, func.sum(PartWithdrawalDB.shortfall))
        .join(PartWithdrawalDB, (PartWithdrawalDB.part_id == PartDB.id) & (PartWithdrawalDB.tenant_id == tenant_id))
        .join(WorkOrderDB, (WorkOrderDB.id == PartWithdrawalDB.work_order_id) & (WorkOrderDB.tenant_id == tenant_id))
        .where(PartDB.tenant_id == tenant_id, PartWithdrawalDB.shortfall > 0,
               WorkOrderDB.status.not_in(CLOSED_STATUSES))
        .group_by(PartDB.id, WorkOrderDB.id)
        .order_by(WorkOrderDB.order_number, PartDB.article_number)
    ):
        amount, basis = value(part, shortfall)
        found.append(Finding(
            "withdrawal_shortfall", f"shortfall:{part.id}:{order.id}",
            f"{label(part)}: {number(shortfall)} {part.unit} saknades vid uttag till öppen order {order.order_number}",
            signature=number(shortfall), part_id=part.id, work_order_id=order.id, machine_id=order.machine_id,
            quantity=shortfall, amount=amount, amount_basis=basis, confidence="high",
            sources=[source("work_order", order.id, f"Order {order.order_number}"), part_source(part)],
        ))
    return found


def planned_shortages(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    """Material planned on open orders, less what they have taken, that is
    more than the whole stock has, main store and vans together."""
    planned = db.execute(
        select(WorkOrderPlannedPartDB.part_id, WorkOrderPlannedPartDB.quantity, WorkOrderDB)
        .join(WorkOrderDB, (WorkOrderDB.id == WorkOrderPlannedPartDB.work_order_id) & (WorkOrderDB.tenant_id == tenant_id))
        .where(WorkOrderPlannedPartDB.tenant_id == tenant_id, WorkOrderDB.status.not_in(CLOSED_STATUSES))
        .order_by(WorkOrderDB.planned_date.asc().nulls_last(), WorkOrderDB.order_number)
    ).all()
    if not planned:
        return []
    taken = dict(
        ((part_id, order_id), Decimal(total))
        for part_id, order_id, total in db.execute(
            select(PartWithdrawalDB.part_id, PartWithdrawalDB.work_order_id, func.sum(PartWithdrawalDB.quantity))
            .where(PartWithdrawalDB.tenant_id == tenant_id,
                   PartWithdrawalDB.work_order_id.in_({order.id for _, _, order in planned}))
            .group_by(PartWithdrawalDB.part_id, PartWithdrawalDB.work_order_id)
        )
    )
    needed: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    orders: dict[uuid.UUID, list[WorkOrderDB]] = defaultdict(list)
    for part_id, quantity, order in planned:
        rest = Decimal(quantity) - taken.get((part_id, order.id), ZERO)
        if rest > 0:
            needed[part_id] += rest
            orders[part_id].append(order)
    if not needed:
        return []
    stock = dict(db.execute(
        select(StockBalanceDB.part_id, func.sum(StockBalanceDB.quantity))
        .where(StockBalanceDB.tenant_id == tenant_id, StockBalanceDB.part_id.in_(set(needed)))
        .group_by(StockBalanceDB.part_id)
    ).all())
    parts = _parts(db, tenant_id, needed)
    found = []
    for part_id, quantity in needed.items():
        have = max(Decimal(stock.get(part_id) or 0), ZERO)
        if quantity <= have:
            continue
        part, waiting = parts[part_id], orders[part_id]
        points = []
        first = waiting[0].planned_date
        if first is not None and (first - today()).days <= SOON_DAYS:
            points.append((2, "Ett jobb är planerat inom två dagar"))
        if any(order.priority == "urgent" for order in waiting):
            points.append((2, "Ett akut jobb behöver materialet"))
        if len(waiting) > 1:
            points.append((1, f"{len(waiting)} arbetsordrar berörs"))
        found.append(Finding(
            "planned_shortage", f"planned_shortage:{part.id}",
            f"{label(part)}: {number(quantity)} {part.unit} planerat på {len(waiting)} öppna ordrar, {number(have)} "
            f"i lager (saknas {number(quantity - have)})",
            signature=",".join(sorted(order.order_number for order in waiting))[:200], part_id=part.id,
            work_order_id=waiting[0].id, quantity=quantity - have, confidence="high", points=points,
            sources=[part_source(part), *(source("work_order", order.id, f"Order {order.order_number}")
                                          for order in waiting[:10])],
        ))
    return sorted(found, key=lambda each: (-each.quantity, each.description))


# -------------------------
# Usage
# -------------------------

def high_usage(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    """Parts taken unusually much of in the last 30 days."""
    recent_from = now() - timedelta(days=USAGE_DAYS)
    base_from = recent_from - timedelta(days=USAGE_BASE_DAYS)
    flagged = {}
    for part_id, recent, before in db.execute(
        select(PartWithdrawalDB.part_id,
               func.sum(PartWithdrawalDB.quantity).filter(PartWithdrawalDB.created_at >= recent_from),
               func.sum(PartWithdrawalDB.quantity).filter(PartWithdrawalDB.created_at < recent_from))
        .where(PartWithdrawalDB.tenant_id == tenant_id, PartWithdrawalDB.created_at >= base_from)
        .group_by(PartWithdrawalDB.part_id)
    ):
        recent = Decimal(recent or 0)
        baseline = (Decimal(before or 0) * USAGE_DAYS / USAGE_BASE_DAYS).quantize(Decimal("0.01"))
        if baseline > 0 and recent >= baseline * USAGE_FACTOR and recent - baseline >= USAGE_MIN_EXTRA:
            flagged[part_id] = (recent, baseline)
    parts = _parts(db, tenant_id, flagged)
    found = []
    for part_id, (recent, baseline) in sorted(
            flagged.items(), key=lambda item: (item[1][1] - item[1][0], parts[item[0]].article_number)):
        part = parts[part_id]
        amount, basis = value(part, recent - baseline)
        found.append(Finding(
            "high_usage", f"high_usage:{part.id}",
            f"{label(part)}: {number(recent)} {part.unit} uttaget senaste {USAGE_DAYS} dagarna, normalt cirka "
            f"{number(baseline)} (ovanligt högt uttag)",
            # Twice, three times as much: a settled one opens again when it grows.
            signature=str(int(recent / baseline)), part_id=part.id, quantity=recent, amount=amount, amount_basis=basis,
            confidence="medium", sources=[part_source(part)],
        ))
    return found


def internal_withdrawals(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    found = []
    since = now() - timedelta(days=USAGE_DAYS)
    for part, quantity, times in db.execute(
        select(PartDB, func.sum(PartWithdrawalDB.quantity), func.count())
        .join(PartWithdrawalDB, (PartWithdrawalDB.part_id == PartDB.id) & (PartWithdrawalDB.tenant_id == tenant_id))
        .join(WorkOrderDB, WorkOrderDB.id == PartWithdrawalDB.work_order_id)
        .where(PartDB.tenant_id == tenant_id, PartWithdrawalDB.created_at >= since,
               WorkOrderDB.order_number.in_(INTERNAL_ORDER_NUMBERS))
        .group_by(PartDB.id).order_by(PartDB.article_number)
    ):
        amount, basis = value(part, quantity)
        found.append(Finding(
            "internal_withdrawal", f"internal:{part.id}",
            f"{label(part)}: {number(quantity)} {part.unit} i {times} uttag utan kundorder senaste {USAGE_DAYS} dagarna",
            signature=str(now().date().replace(day=1)), part_id=part.id, quantity=quantity, amount=amount, amount_basis=basis,
            confidence="medium", sources=[part_source(part)],
        ))
    return found


def slow_stock(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    since = now() - timedelta(days=SLOW_DAYS)
    total = (
        select(StockBalanceDB.part_id, func.sum(StockBalanceDB.quantity).label("quantity"))
        .where(StockBalanceDB.tenant_id == tenant_id)
        .group_by(StockBalanceDB.part_id).having(func.sum(StockBalanceDB.quantity) > 0).subquery()
    )
    moved = exists().where(
        StockMovementDB.tenant_id == tenant_id, StockMovementDB.part_id == PartDB.id, StockMovementDB.created_at >= since,
        StockMovementDB.kind.not_in(("count_adjustment", "stock_count", "tracking_change")),
    )
    worth = total.c.quantity * func.coalesce(PartDB.purchase_price, PartDB.unit_price)
    found = []
    for part, quantity in db.execute(
        select(PartDB, total.c.quantity).join(total, total.c.part_id == PartDB.id)
        .where(PartDB.tenant_id == tenant_id, worth >= SLOW_VALUE, ~moved)
        .order_by(worth.desc(), PartDB.article_number).limit(SLOW_LIMIT)
    ):
        amount, basis = value(part, quantity)
        found.append(Finding(
            "slow_stock", f"slow:{part.id}",
            f"{label(part)}: {number(quantity)} {part.unit} i lager, inget uttag eller inleverans på 12 månader",
            part_id=part.id, quantity=quantity, amount=amount, amount_basis=basis, confidence="high",
            sources=[part_source(part)],
        ))
    return found


# -------------------------
# Batches, prices and the ERP
# -------------------------

def expiring_lots(db: Session, tenant_id: uuid.UUID) -> list[tuple[PartDB, StockLotDB, Decimal]]:
    """Batches in stock whose best-before date is within EXPIRY_DAYS (or
    passed)."""
    limit = today() + timedelta(days=EXPIRY_DAYS)
    return [
        (part, lot, Decimal(quantity))
        for part, lot, quantity in db.execute(
            select(PartDB, StockLotDB, func.sum(StockLotBalanceDB.quantity))
            .join(StockLotDB, (StockLotDB.part_id == PartDB.id) & (StockLotDB.tenant_id == PartDB.tenant_id))
            .join(StockLotBalanceDB, StockLotBalanceDB.lot_id == StockLotDB.id)
            .where(StockLotDB.tenant_id == tenant_id, StockLotDB.best_before.is_not(None),
                   StockLotDB.best_before <= limit)
            .group_by(PartDB.id, StockLotDB.id)
            .having(func.sum(StockLotBalanceDB.quantity) > 0)
            .order_by(StockLotDB.best_before)
        ).all()
    ]


def batches(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    found = []
    for part, lot, quantity in expiring_lots(db, tenant_id):
        gone = lot.best_before < today()
        amount, basis = value(part, quantity)
        found.append(Finding(
            "expired_batch" if gone else "expiring_batch", f"lot:{lot.id}",
            f"{label(part)}, parti {lot.number}: {number(quantity)} {part.unit}, "
            f"{'gick ut' if gone else 'går ut'} {lot.best_before.isoformat()}",
            signature="expired" if gone else "soon", part_id=part.id, quantity=quantity, amount=amount,
            amount_basis=basis, confidence="high", sources=[part_source(part)],
        ))
    return found


def prices(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    found = []
    latest = (
        select(PurchaseOrderLineDB.part_id, PurchaseOrderLineDB.unit_price, PurchaseOrderDB.ordered_at)
        .join(PurchaseOrderDB, PurchaseOrderDB.id == PurchaseOrderLineDB.purchase_order_id)
        .where(PurchaseOrderLineDB.tenant_id == tenant_id, PurchaseOrderDB.status.in_(("ordered", "received")),
               PurchaseOrderLineDB.unit_price.is_not(None))
        .ext(distinct_on(PurchaseOrderLineDB.part_id))
        .order_by(PurchaseOrderLineDB.part_id, PurchaseOrderDB.ordered_at.desc().nulls_last())
        .subquery()
    )
    for part, paid in db.execute(
        select(PartDB, latest.c.unit_price).join(latest, latest.c.part_id == PartDB.id)
        .where(PartDB.tenant_id == tenant_id, PartDB.purchase_price > 0,
               func.abs(latest.c.unit_price - PartDB.purchase_price) >= PartDB.purchase_price * PRICE_CHANGE)
        .order_by(PartDB.article_number)
    ):
        change = ((paid / part.purchase_price - 1) * 100).quantize(Decimal("1"))
        found.append(Finding(
            "purchase_price_deviation", f"purchase_price:{part.id}",
            f"{label(part)}: {kr(paid)}/{part.unit} på senaste beställningen, {kr(part.purchase_price)} i registret "
            f"({signed(change)} %)", signature=f"{paid}/{part.purchase_price}", part_id=part.id, confidence="high",
            sources=[part_source(part)],
        ))
    for part in db.scalars(
        select(PartDB).where(PartDB.tenant_id == tenant_id, PartDB.unit_price > 0, PartDB.unit_price < PartDB.purchase_price)
        .order_by(PartDB.article_number)
    ):
        found.append(Finding(
            "sales_price_deviation", f"sales_price:{part.id}",
            f"{label(part)}: säljs för {kr(part.unit_price)}/{part.unit} men köps in för {kr(part.purchase_price)}",
            signature=f"{part.unit_price}/{part.purchase_price}", part_id=part.id, confidence="high",
            sources=[part_source(part)],
        ))
    return found


def erp(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    compared = integration_service.stock_comparison(db, tenant_id, True)
    if compared is None:
        return []
    return [
        Finding(
            "erp_difference", f"erp:{each['part_id']}",
            f"{each['article_number']} {each['name']}: {settings.APP_NAME} {number(each['ours'])}, affärssystemet "
            f"{number(each['theirs'])} ({signed(each['diff'])} {each['unit']})",
            signature=number(each["diff"]), part_id=each["part_id"], quantity=each["diff"],
            amount=abs(each["value"]) if each["value"] is not None else None,
            # The comparison values at the purchase price, else the sales price.
            amount_basis="purchase" if each["value"] is not None else None, confidence="medium",
            sources=[source("part", each["part_id"], f"{each['article_number']} {each['name']}")],
        )
        for each in compared["diffs"]
    ]


def _parts(db: Session, tenant_id: uuid.UUID, ids) -> dict[uuid.UUID, PartDB]:
    ids = set(ids)
    if not ids:
        return {}
    return {part.id: part for part in db.scalars(
        select(PartDB).where(PartDB.tenant_id == tenant_id, PartDB.id.in_(ids)))}


def detect(db: Session, tenant_id: uuid.UUID) -> list[Finding]:
    """Everything, in the order the assistant tells it."""
    return [
        each for find in (negatives, counted_now, shortfalls, planned_shortages, batches, high_usage, corrected, low, erp,
                          unknown_articles, recurring, prices, internal_withdrawals, slow_stock)
        for each in find(db, tenant_id)
    ]
