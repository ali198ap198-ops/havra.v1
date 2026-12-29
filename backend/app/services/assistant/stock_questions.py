"""Questions about the whole stock, answered from what is in the system now:
what to order, what is used the most, what stands still and what ties up
money.

Every number is counted here, so the answers are the same with and without
a language model. The rules are the ones the pages use: the purchase
suggestions (Lager > Inköp), the running-out forecast (foresight.py), the
list of parts without withdrawals and the stock value list. Nothing is
ordered; a person does that on the page the source links to.
"""

import re
import uuid

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.security.permissions import Permission, has_permission
from app.services.assistant.facts import ToolResult, kronor, number
from app.services.assistant.tools import LIST_LIMIT, part_source
from app.workshop import foresight, reports
from app.workshop.common import now
from app.workshop.dependencies import WorkshopActor
from app.workshop.models import PartDB, PartReturnDB, PartWithdrawalDB
from app.workshop.purchasing_service import purchasing_service


ZERO = Decimal("0")

# A part nobody has taken for this long stands still.
IDLE_MONTHS = 6

PRICES_HIDDEN = "Priser och lagervärden visas inte för din roll."

WANTS_TO_ORDER = r"beställ|köpa (in|hem)|inköp(?!s?pris)|ta(r)? slut|på väg att ta slut"
WANTS_USAGE = r"går åt|gått åt|åtgång|förbruk|(används|använts|använder|tas|säljs) mest|mest (använd|uttag|såld)|populär"
WANTS_IDLE = r"st(år|ått|å) still|ligg(er|a) still|legat (still|kvar|länge)|utan uttag|dött lager|döda varor|inkurans|trögrör|rör(t|s)? sig inte|inte (rörts|använts|använt|tagit ut)|långsam\w*"
WANTS_VALUE = r"bind(er|a|s)?\b.*(pengar|kapital)|(pengar|kapital)\b.*\b(bind|bund|lager|lagret)|lagervärde|lagrets värde|(lager|lagret)\b.*\bvär(t|d|de)\b|vär(t|d|de)\b.*\b(lager|lagret)"
# The rest of the stock's state is asked for as well.
ALSO_STATE = r"inventer|negativ|minimi|parti|batch|bäst före|utgå|servicebil|\bbil(en)?\b|saldo"


def _parts(db: Session, tenant_id: uuid.UUID, part_ids) -> dict[uuid.UUID, PartDB]:
    return {part.id: part for part in db.scalars(
        select(PartDB).where(PartDB.tenant_id == tenant_id, PartDB.id.in_(list(part_ids)))
        .options(selectinload(PartDB.balances)))}


def _usage(db: Session, tenant_id: uuid.UUID) -> dict[uuid.UUID, dict]:
    """Part id -> how much was used in the last months (withdrawn less
    returned), in how many withdrawals, and per week."""
    since = now() - timedelta(days=foresight.USAGE_DAYS)
    returned = dict(db.execute(
        select(PartReturnDB.part_id, func.sum(PartReturnDB.quantity))
        .where(PartReturnDB.tenant_id == tenant_id, PartReturnDB.created_at >= since)
        .group_by(PartReturnDB.part_id)).all())
    found = {}
    for part_id, taken, times, first in db.execute(
        select(PartWithdrawalDB.part_id, func.sum(PartWithdrawalDB.quantity), func.count(),
               func.min(PartWithdrawalDB.created_at))
        .where(PartWithdrawalDB.tenant_id == tenant_id, PartWithdrawalDB.created_at >= since)
        .group_by(PartWithdrawalDB.part_id)
    ):
        used = Decimal(taken) - Decimal(returned.get(part_id, 0))
        if used > 0:
            days = max((now() - first).days, foresight.USAGE_MIN_DAYS)
            found[part_id] = {"used": used, "times": times, "per_week": used * 7 / days}
    return found


def to_order(db: Session, actor: WorkshopActor) -> ToolResult:
    """What to order: the purchase suggestions, then the parts that run out
    at today's pace, then what the coming jobs lack. No prices."""
    result = ToolResult("to_order", "Att beställa")
    suggested = purchasing_service.suggestions(db, actor.tenant_id)
    named = {row["part_id"] for row in suggested}
    parts = _parts(db, actor.tenant_id, [row["part_id"] for row in suggested[:LIST_LIMIT]])
    result.add(f"Artiklar att beställa nu: {len(suggested)}")
    for row in suggested[:LIST_LIMIT]:
        unit = row["unit"]
        why = [f"{number(row['stock'])} {unit} i lager"]
        if row["min_level"] is not None:
            why.append(f"ska vara minst {number(row['min_level'])}")
        if row["on_order"]:
            why.append(f"{number(row['on_order'])} på väg")
        if row["for_orders"] or row["reserved"]:
            why.append(f"{number(row['for_orders'] + row['reserved'])} behövs till jobb")
        supplier = [f"leverantör {row['supplier_name']}"] if row["supplier_name"] else ["ingen leverantör angiven"]
        if row["lead_time_days"] is not None:
            supplier.append(f"leveranstid {row['lead_time_days']} dagar")
        result.add(f"{row['article_number']} {row['name']}: beställ {number(row['suggested_quantity'])} {unit} "
                   f"({', '.join(why)}; {', '.join(supplier)})", part_source(parts[row["part_id"]]))
    if len(suggested) > LIST_LIMIT:
        result.add(f"{len(suggested) - LIST_LIMIT} artiklar till finns på Lager, Inköp.")

    soon = foresight.running_out(db, actor.tenant_id)
    for each in soon[:LIST_LIMIT]:
        part = each["part"]
        named.add(part.id)
        result.add(f"{part.article_number} {part.name} tar slut om cirka {each['days']} "
                   f"{'dag' if each['days'] == 1 else 'dagar'} i samma takt som de senaste månaderna "
                   f"({number(each['free'])} {part.unit} fria i lager)", part_source(part))

    for need in foresight.needs(db, actor.tenant_id).values():
        lack = foresight.missing(need)
        if lack > 0 and need["part"].id not in named:
            orders = ", ".join(dict.fromkeys(line["order_number"] for line in need["lines"]))
            result.add(f"{need['part'].article_number} {need['part'].name}: {number(lack)} {need['part'].unit} "
                       f"fattas troligen till order {orders}, efter vad tidigare jobb använde", part_source(need["part"]))

    unleveled = sum(1 for part in _parts(db, actor.tenant_id, _usage(db, actor.tenant_id)).values()
                    if part.min_level is None)
    if unleveled:
        result.add(f"Artiklar som används men saknar miniminivå: {unleveled}. De kan bara bedömas på hur fort de går åt.")
    return result


def most_used(db: Session, actor: WorkshopActor) -> ToolResult:
    """The parts taken most often, with the pace and how long the stock
    lasts. Counted in withdrawals: litres and pieces cannot be compared."""
    result = ToolResult("most_used", f"Går åt mest (senaste {foresight.USAGE_DAYS} dagarna)")
    usage = sorted(_usage(db, actor.tenant_id).items(), key=lambda each: (-each[1]["times"], -each[1]["used"], str(each[0])))
    parts = _parts(db, actor.tenant_id, [part_id for part_id, _ in usage[:LIST_LIMIT]])
    if not usage:
        result.add("Inga uttag är registrerade under perioden.")
    for part_id, used in usage[:LIST_LIMIT]:
        part = parts[part_id]
        stock = part.stock_quantity
        # A pace from one or two withdrawals would only look exact.
        if stock <= 0:
            lasts = "inget kvar i lager"
        elif used["times"] < foresight.USAGE_MIN_WITHDRAWALS:
            lasts = f"{number(stock)} i lager"
        else:
            weeks = int(stock / used["per_week"])
            lasts = f"{number(stock)} i lager räcker " + (
                "mindre än en vecka" if weeks < 1 else f"cirka {weeks} {'vecka' if weeks == 1 else 'veckor'}")
        result.add(f"{part.article_number} {part.name}: {number(used['used'])} {part.unit} på {used['times']} uttag, {lasts}",
                   part_source(part))
    return result


def idle_months(question: str) -> int:
    """The period the question names, in months."""
    text = question.lower()
    named = re.search(r"(\d{1,2}|ett|en|två|tre|halvt)\s+(år|månad)", text)
    if not named:
        return IDLE_MONTHS
    count = {"ett": 1, "en": 1, "två": 2, "tre": 3, "halvt": 0}.get(named.group(1))
    count = int(named.group(1)) if count is None else count
    return min(max(count * 12 if named.group(2) == "år" else count, 1), 120) if count else IDLE_MONTHS


def standing_still(db: Session, actor: WorkshopActor, months: int = IDLE_MONTHS) -> ToolResult:
    """Parts in stock nobody has taken for that long, the largest value
    first; the values only for roles that see prices."""
    prices = has_permission(actor.role, Permission.VIEW_PRICES)
    rows = reports.slow_movers_table(db, actor.tenant_id, months).rows
    if not prices:
        # The order would tell which of them cost the most.
        rows = sorted(rows, key=lambda row: row[0].upper())
    result = ToolResult("standing_still", f"Står still (inget uttag på {months} {'månad' if months == 1 else 'månader'})")
    result.add(f"Artiklar i lager utan uttag: {len(rows)}")
    if prices and rows:
        result.add(f"Sammanlagt värde till inköpspris: {kronor(sum((row[7] or ZERO for row in rows), ZERO))}")
    listed = _by_number(db, actor.tenant_id, [row[0] for row in rows[:LIST_LIMIT]])
    for article_number, name, unit, quantity, taken, received, _, value in rows[:LIST_LIMIT]:
        facts = [f"{number(quantity)} {unit}", f"senaste uttag {taken.isoformat()}" if taken else "aldrig uttagen"]
        if received:
            facts.append(f"senast inlevererad {received.isoformat()}")
        if prices:
            facts.append(kronor(value) if value is not None else "inköpspris saknas")
        result.add(f"{article_number} {name}: {', '.join(facts)}", part_source(listed[article_number]))
    return result


def tied_up(db: Session, actor: WorkshopActor) -> ToolResult:
    """The stock's value at purchase price and the parts that make up the
    most of it. Only for roles that see prices."""
    report = reports.stock_value(db, actor.tenant_id)
    result = ToolResult("tied_up", "Pengar i lagret")
    result.add(f"Lagrets värde till inköpspris: {kronor(report['purchase_value'])} exkl. moms")
    if report["without_purchase_price"]:
        result.add(f"Artiklar utan inköpspris, som inte är med i värdet: {report['without_purchase_price']}")
    rows = sorted((row for row in report["parts"] if (row["purchase_value"] or ZERO) > 0),
                  key=lambda row: (-row["purchase_value"], row["article_number"]))[:LIST_LIMIT]
    listed = _by_number(db, actor.tenant_id, [row["article_number"] for row in rows])
    for row in rows:
        result.add(f"{row['article_number']} {row['name']}: {kronor(row['purchase_value'])} "
                   f"({number(row['quantity'])} {row['unit']} à {kronor(row['purchase_price'])})",
                   part_source(listed[row["article_number"]]))
    return result


def _by_number(db: Session, tenant_id: uuid.UUID, article_numbers: list[str]) -> dict[str, PartDB]:
    return {part.article_number: part for part in db.scalars(
        select(PartDB).where(PartDB.tenant_id == tenant_id, PartDB.article_number.in_(article_numbers)))}


def asks(question: str) -> bool:
    return re.search("|".join((WANTS_TO_ORDER, WANTS_USAGE, WANTS_IDLE, WANTS_VALUE)), question, re.I) is not None


def answers(db: Session, actor: WorkshopActor, question: str) -> tuple[list[ToolResult], list[str]]:
    """The answers to what the question asks about the whole stock, and a
    note for what the role may not see. Both empty when it asks nothing of
    the kind."""
    def wants(pattern: str) -> bool:
        return re.search(pattern, question, re.I) is not None

    results, refused = [], []
    if wants(WANTS_TO_ORDER):
        results.append(to_order(db, actor))
    if wants(WANTS_USAGE):
        results.append(most_used(db, actor))
    if wants(WANTS_IDLE):
        results.append(standing_still(db, actor, idle_months(question)))
    elif wants(WANTS_VALUE):
        if has_permission(actor.role, Permission.VIEW_PRICES):
            results.append(tied_up(db, actor))
        else:
            refused.append(PRICES_HIDDEN)
    return results, refused
