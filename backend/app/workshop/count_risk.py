"""Which parts ought to be counted now, and what the counts have shown.

The recommendation is points from the workshop's own records, each with its
reason in words, so whoever plans the count can see why a part is on the
list. Nothing is changed: a person starts the count, somebody counts, and
the balance follows when it is approved, as with every other count.

The analysis counts shortages and surpluses apart. A shelf where one part
is three short and another three over has two errors, not none, so next to
the net difference stands the absolute one, and the accuracy is the share
of counted lines that were right.
"""

import uuid

from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import median

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from app.workshop import foresight
from app.workshop.common import now
from app.workshop.deviations import stock
from app.workshop.lots import today
from app.workshop.models import (
    PartDB,
    ReconciliationDB,
    StockCountDB,
    StockCountEntryDB,
    StockCountLineDB,
    StockLocationDB,
    StockMovementDB,
)
from app.workshop.reports import _last_counted
from app.workshop.tables import local


ZERO = Decimal("0")

YEAR = timedelta(days=365)
# A part that moves this often in 90 days has many chances to go wrong.
BUSY_DAYS, BUSY_EVENTS = 90, 10
# Worth this much at the purchase price.
HIGH_VALUE, SOME_VALUE = Decimal("5000"), Decimal("1000")
# Needed by a job this soon: the balance has to be right.
SOON = timedelta(days=7)
# From these points a part is on the list, and is at medium and high risk.
LISTED, MEDIUM, HIGH = 2, 3, 5
MAX_LISTED = 50
# Seconds per counted line are read from counts of the last year: the time
# between one person's entries, without the breaks. Fewer than this many
# say nothing.
MAX_GAP, MIN_GAPS = timedelta(minutes=10), 10

COUNTED = ("count_adjustment", "stock_count")
OPEN = ("counting", "review")

REASON_TEXT = stock.COUNT_REASON_TEXT | {"shrinkage": "svinn", None: "ingen orsak angiven"}


def seconds_per_line(db: Session, tenant_id: uuid.UUID) -> int | None:
    """How long one line takes to count here; None without enough history."""
    previous = func.lag(StockCountEntryDB.created_at).over(
        partition_by=(StockCountEntryDB.count_id, StockCountEntryDB.user_id), order_by=StockCountEntryDB.created_at)
    steps = select((StockCountEntryDB.created_at - previous).label("gap")).where(
        StockCountEntryDB.tenant_id == tenant_id, StockCountEntryDB.created_at >= now() - YEAR).subquery()
    gaps = [gap.total_seconds() for gap in db.scalars(
        select(steps.c.gap).where(steps.c.gap.is_not(None), steps.c.gap <= MAX_GAP, steps.c.gap > timedelta(0)))]
    return max(1, round(median(gaps))) if len(gaps) >= MIN_GAPS else None


def _corrections(db: Session, tenant_id: uuid.UUID) -> dict[uuid.UUID, tuple[int, int]]:
    """Part id -> how many counts changed its balance in a year, and how
    many of them wrote stock off as shrinkage or without a reason."""
    document = func.coalesce(StockMovementDB.stock_count_id, StockMovementDB.reconciliation_id)
    lost = case((StockMovementDB.quantity < 0, document))
    return {part_id: (times, short) for part_id, times, short in db.execute(
        select(StockMovementDB.part_id, func.count(func.distinct(document)), func.count(func.distinct(lost)))
        .where(StockMovementDB.tenant_id == tenant_id, StockMovementDB.kind.in_(COUNTED),
               StockMovementDB.created_at >= now() - YEAR)
        .group_by(StockMovementDB.part_id))}


def recommended(db: Session, tenant_id: uuid.UUID, *, prices: bool, limit: int = MAX_LISTED) -> dict:
    """The parts to count, those at most risk first. `prices`: whether the
    value may be a reason, which would tell a role what it may not see."""
    at = now()
    counted = set(db.execute(
        select(StockCountLineDB.part_id, StockCountLineDB.location_id)
        .join(StockCountDB, StockCountDB.id == StockCountLineDB.count_id)
        .where(StockCountDB.tenant_id == tenant_id, StockCountDB.status.in_(OPEN))).all())
    corrected = _corrections(db, tenant_id)
    last = _last_counted(db, tenant_id)
    unusual = {each.part_id for each in stock.high_usage(db, tenant_id)}
    events = dict(db.execute(
        select(StockMovementDB.part_id, func.count())
        .where(StockMovementDB.tenant_id == tenant_id, StockMovementDB.created_at >= at - timedelta(days=BUSY_DAYS),
               StockMovementDB.kind.not_in((*COUNTED, "opening_balance", "opening_reversal", "tracking_change")))
        .group_by(StockMovementDB.part_id)).all())
    soon: dict[uuid.UUID, list[str]] = {}
    for part_id, need in foresight.needs(db, tenant_id).items():
        orders = [line["order_number"] for line in need["lines"]
                  if line["planned_date"] is not None and line["planned_date"] <= today() + SOON]
        if orders:
            soon[part_id] = list(dict.fromkeys(orders))
    places = {place.id: place.name for place in db.scalars(
        select(StockLocationDB).where(StockLocationDB.tenant_id == tenant_id))}

    rows = []
    for part in db.scalars(select(PartDB).where(PartDB.tenant_id == tenant_id).options(selectinload(PartDB.balances))):
        balances = [each for each in part.balances if each.quantity != 0 or each.needs_count]
        free = [each for each in balances if (part.id, each.location_id) not in counted]
        if not free:
            continue
        why: list[tuple[int, str]] = []
        below = [places[each.location_id] for each in free if each.quantity < 0]
        if below:
            why.append((4, f"Saldot är negativt på {', '.join(below)}"))
        elif any(each.needs_count for each in free):
            why.append((3, "Ett uttag gjordes utan att saldot räckte"))
        times, short = corrected.get(part.id, (0, 0))
        if times:
            counts = "1 inventering" if times == 1 else f"{times} inventeringar"
            why.append((3 if times >= 3 else 2,
                        f"Saldot har rättats vid {counts} det senaste året" + (f", {short} med brist" if short else "")))
        if part.id in unusual:
            why.append((2, "Ovanligt stort uttag de senaste 30 dagarna"))
        moved = events.get(part.id, 0)
        if moved >= BUSY_EVENTS:
            why.append((1, f"{moved} lagerhändelser på {BUSY_DAYS} dagar"))
        if part.id in soon:
            why.append((1, "Behövs till order " + ", ".join(soon[part.id][:3]) + " inom en vecka"))
        if moved and ZERO < part.stock_quantity <= 1:
            why.append((1, "Saldot är nära noll"))
        counted_at = last.get(part.id)
        if counted_at is None:
            why.append((1, "Aldrig inventerad"))
        elif at - counted_at >= YEAR:
            why.append((1, f"Inte inventerad på {(at - counted_at).days} dagar"))
        amount, basis = stock.value(part, sum((abs(each.quantity) for each in free), ZERO))
        if prices and amount is not None and amount >= SOME_VALUE:
            why.append((2, "Högt lagervärde") if amount >= HIGH_VALUE else (1, "Betydande lagervärde"))
        points = sum(each for each, _ in why)
        if points < LISTED:
            continue
        rows.append({
            "part_id": part.id, "article_number": part.article_number, "name": part.name, "unit": part.unit,
            "stock": sum((each.quantity for each in free), ZERO), "locations": sorted(places[each.location_id] for each in free),
            "risk": "high" if points >= HIGH else "medium" if points >= MEDIUM else "low",
            "points": points, "reasons": [text for _, text in why], "last_counted": counted_at, "amount": amount, "amount_basis": basis,
            "lines": len(free),
        })
    rows.sort(key=lambda row: (-row["points"], row["article_number"].upper()))
    pace = seconds_per_line(db, tenant_id)
    chosen = rows[:limit]
    return {"rows": chosen, "total": len(rows), "seconds_per_line": pace,
            "estimated_minutes": max(1, round(pace * sum(row["lines"] for row in chosen) / 60)) if pace and chosen else None}


# -------------------------
# Analysis
# -------------------------

def _share(right: int, counted: int) -> Decimal | None:
    return (Decimal(right) * 100 / counted).quantize(Decimal("0.1")) if counted else None


def _roots(places: dict[uuid.UUID, StockLocationDB]) -> dict[uuid.UUID, uuid.UUID]:
    """Location id -> the warehouse or van it belongs to."""
    found = {}
    for place in places.values():
        top, seen = place, {place.id}
        while top.parent_id in places and top.parent_id not in seen:
            seen.add(top.parent_id)
            top = places[top.parent_id]
        found[place.id] = top.id
    return found


class _Sum:
    """Counted lines and their differences, shortages and surpluses apart."""

    def __init__(self):
        self.lines = self.wrong = self.without_price = 0
        self.short = self.over = ZERO

    def add(self, wrong: bool, value: Decimal | None) -> None:
        self.lines += 1
        self.wrong += wrong
        if not wrong:
            return
        # A price of 0 is one nobody has set.
        if not value:
            self.without_price += 1
        elif value < 0:
            self.short -= value
        else:
            self.over += value

    def out(self) -> dict:
        return {"lines": self.lines, "wrong": self.wrong, "accuracy_percent": _share(self.lines - self.wrong, self.lines),
                "short_value": self.short, "over_value": self.over, "net_value": self.over - self.short,
                "absolute_value": self.over + self.short, "without_price": self.without_price}


def analysis(db: Session, tenant_id: uuid.UUID, since: datetime) -> dict:
    """What approved counts since then found. A line is one part (or batch)
    at one place; its difference is what the approval posted."""
    posted: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    for count_id, part_id, place_id, lot_id, quantity in db.execute(
        select(StockMovementDB.stock_count_id, StockMovementDB.part_id, StockMovementDB.location_id,
               StockMovementDB.lot_id, StockMovementDB.quantity)
        .join(StockCountDB, StockCountDB.id == StockMovementDB.stock_count_id)
        .where(StockMovementDB.tenant_id == tenant_id, StockMovementDB.kind == "stock_count", StockCountDB.approved_at >= since)
    ):
        posted[count_id, part_id, place_id, lot_id] += quantity
    lines = [(part_id, place_id, approved_at, posted[count_id, part_id, place_id, lot_id], reason)
             for count_id, part_id, place_id, lot_id, reason, approved_at in db.execute(
        select(StockCountLineDB.count_id, StockCountLineDB.part_id, StockCountLineDB.location_id, StockCountLineDB.lot_id,
               StockCountLineDB.reason, StockCountDB.approved_at)
        .join(StockCountDB, StockCountDB.id == StockCountLineDB.count_id)
        .where(StockCountDB.tenant_id == tenant_id, StockCountDB.status == "approved", StockCountDB.approved_at >= since))]
    lines += [(row.part_id, row.location_id, row.reviewed_at, row.actual_quantity - row.expected_quantity, None)
              for row in db.scalars(select(ReconciliationDB).where(
                  ReconciliationDB.tenant_id == tenant_id, ReconciliationDB.status == "approved",
                  ReconciliationDB.reviewed_at >= since))]

    parts = {part.id: part for part in db.scalars(select(PartDB).where(
        PartDB.tenant_id == tenant_id, PartDB.id.in_({line[0] for line in lines})))} if lines else {}
    places = {place.id: place for place in db.scalars(select(StockLocationDB).where(StockLocationDB.tenant_id == tenant_id))}
    roots = _roots(places)

    total = _Sum()
    by_part, by_place, by_site, by_month, by_reason = (defaultdict(_Sum) for _ in range(5))
    for part_id, place_id, approved_at, difference, reason in lines:
        worth, _ = stock.value(parts[part_id], difference)
        worth = -worth if worth is not None and difference < 0 else worth
        wrong = difference != 0
        for group in (total, by_part[part_id], by_place[place_id], by_site[roots[place_id]],
                      by_month[local(approved_at).strftime("%Y-%m")], *([by_reason[reason]] if wrong else [])):
            group.add(wrong, worth)

    def listed(groups: dict, name) -> list[dict]:
        found = [{"id": str(key) if isinstance(key, uuid.UUID) else None, "label": name(key), **group.out()}
                 for key, group in groups.items() if group.wrong]
        return sorted(found, key=lambda each: (-each["absolute_value"], -each["wrong"], each["label"]))[:20]

    spent = [(submitted - started).total_seconds() for started, submitted in db.execute(
        select(func.min(StockCountEntryDB.created_at), StockCountDB.submitted_at)
        .join(StockCountDB, StockCountDB.id == StockCountEntryDB.count_id)
        .where(StockCountDB.tenant_id == tenant_id, StockCountDB.status == "approved", StockCountDB.approved_at >= since)
        .group_by(StockCountDB.id))]
    return {
        **total.out(),
        "counts": len(spent), "recurring_parts": sum(1 for group in by_part.values() if group.wrong > 1),
        # From the first entry until it was handed in, breaks included.
        "median_minutes": max(1, round(median(spent) / 60)) if spent else None,
        "parts": listed(by_part, lambda key: stock.label(parts[key])),
        "places": listed(by_place, lambda key: places[key].name),
        "sites": listed(by_site, lambda key: places[key].name),
        "reasons": listed(by_reason, lambda key: REASON_TEXT.get(key, key).capitalize()),
        "months": [{"id": None, "label": month, **group.out()} for month, group in sorted(by_month.items())],
    }
