"""Questions with one exact answer: what has been invoiced in a period, which
jobs are late, what the caller has to do today, who is at work right now, and
what an hour costs.

They are recognised before the broader topics (answer.TOPICS), which would
answer with everything that has to do with invoices or orders. Read-only,
like the tools, and with the same rules for who sees what. The answer says
which period or people it is about, so that a question that was understood
otherwise than it was meant can be seen to be."""

import re
import uuid

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.security.permissions import Permission, has_permission
from app.services import assistant_ops
from app.services.assistant import foresee, tools
from app.services.assistant.facts import ToolResult, kronor, person
from app.workshop.billing import company_prices, local_day
from app.workshop.common import INTERNAL_ORDER_NUMBERS
from app.workshop.dependencies import WorkshopActor
from app.workshop.duplicates import name_key
from app.workshop.lots import today
from app.workshop.models import CustomerDB, InvoiceBasisDB, WorkDayDB, WorkOrderDB, WorkSessionDB

LIST_LIMIT = tools.LIST_LIMIT

MONTHS = ("januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september", "oktober",
          "november", "december")

INVOICED = re.compile(
    r"\b(hur\s+(mycket|många|stort?)|vad|vilka|summa\w*|totalt?|visa|värdet)\b.*\b(fakturerat|fakturerats|fakturerades?|omsatt|omsättning\w*|intäkt\w*)\b"
    r"|\b(fakturerat|omsättning\w*|intäkt\w*|omsatt)\b.*\b(månad\w*|veck\w*|år\w*|idag|i dag|igår|i går)\b", re.I)
# About what is left to invoice, or what may be: the billing queue.
NOT_YET = re.compile(r"\binte\b|\bännu\b|\bofakturer|\bväntar\b|\bkvar\b|\bbehöver\b|\b(ska|kan|bör|får|måste)\b", re.I)
LATE = re.compile(r"\bförsena(d|de|t)\b|\b(sena|sent)\s+(jobb|order|ordrar|arbetsordrar?)\b"
                  r"|\b(jobb|order|ordrar|arbetsordrar)\b.*\b(är|ligger)\s+(sena?|efter)\b", re.I)
MY_DAY = re.compile(
    r"\bvad\s+(ska|har|bör|måste)\s+jag\b.*\b(idag|i dag)\b"
    r"|\b(vilka|visa|vad är)\b.*\bmina\s+(jobb|ordrar|arbetsordrar)\b|\bvad\s+har\s+jag\s+för\s+jobb\b"
    r"|\bmin\s+dag\b|\bmitt\s+schema\b", re.I)
AT_WORK = re.compile(
    r"\b(vem|vilka|är\s+någon|hur\s+många)\b.*\b(inne|instämpla\w*|stämplat\s+in|på\s+plats|på\s+jobbet|på\s+rast)\b"
    r"|\b(vem|vilka)\s+(jobbar|arbetar|är\s+på\s+jobb\w*)\b.*\bnu\b|\b(vem|vilka)\s+(jobbar|arbetar)\s*\??\s*$", re.I)
HOUR_PRICE = re.compile(
    r"\b(vad|hur\s+mycket)\b.*\b(kosta\w*|tar|debitera\w*|är)\b.*\b(per\s+timme|i\s+timmen|en\s+timme|(en\s+)?arbetstimme|timmen|timpris\w*|timkostnad\w*)"
    r"|^\s*(vårt?|vilket)?\s*(är\s+)?(vårt\s+)?(timpris\w*|timkostnad\w*|timdebitering\w*)\s*(nu|idag)?\s*\??\s*$", re.I)


def _start_of_month(day: date, back: int = 0) -> date:
    index = day.year * 12 + day.month - 1 - back
    return date(index // 12, index % 12 + 1, 1)


def period(question: str, day: date) -> tuple[str, date, date]:
    """What the question calls the period, its first day and the day after
    its last. The current month when it names none."""
    text = question.lower()
    monday = day - timedelta(days=day.weekday())
    this_month = _start_of_month(day)
    ago = re.search(r"senaste\s+(\d{1,3})\s+(dag|veck|månad)", text)
    if ago:
        count, unit = int(ago.group(1)), ago.group(2)
        if unit == "månad":
            return f"de senaste {count} månaderna", _start_of_month(day, count - 1), day + timedelta(days=1)
        days = max(count, 1) * (7 if unit == "veck" else 1)
        return f"de senaste {days} dagarna", day - timedelta(days=days - 1), day + timedelta(days=1)
    if re.search(r"\b(igår|i går)\b", text):
        return "igår", day - timedelta(days=1), day
    if re.search(r"\b(idag|i dag)\b", text):
        return "idag", day, day + timedelta(days=1)
    if re.search(r"\b(förra|föregående)\s+veckan?\b", text):
        return "förra veckan", monday - timedelta(days=7), monday
    if re.search(r"\bveckan?\b", text):
        return "den här veckan", monday, monday + timedelta(days=7)
    if re.search(r"\b(förra|föregående)\s+månad(en)?\b", text):
        return "förra månaden", _start_of_month(day, 1), this_month
    year = re.search(r"\b(20\d\d)\b", text)
    for number, name in enumerate(MONTHS, 1):
        if re.search(rf"\b{name}\b", text):
            # Without a year: the latest one that has begun.
            chosen = int(year.group(1)) if year else day.year - (number > day.month)
            first = date(chosen, number, 1)
            return f"{name} {chosen}", first, _start_of_month(first, -1)
    if year:
        return year.group(1), date(int(year.group(1)), 1, 1), date(int(year.group(1)) + 1, 1, 1)
    if re.search(r"\b(förra\s+året|i\s+fjol|fjolåret)\b", text):
        return "förra året", date(day.year - 1, 1, 1), date(day.year, 1, 1)
    if re.search(r"\b(i\s+år|detta\s+år|året|årets)\b", text):
        return "i år", date(day.year, 1, 1), date(day.year + 1, 1, 1)
    return "den här månaden", this_month, _start_of_month(day, -1)


def _named_customer(db: Session, tenant_id: uuid.UUID, question: str) -> CustomerDB | None:
    asked = f" {name_key(question)} "
    found = [customer for customer in db.scalars(select(CustomerDB).where(CustomerDB.tenant_id == tenant_id))
             if len(name_key(customer.name)) >= 3 and f" {name_key(customer.name)} " in asked]
    return max(found, key=lambda each: len(each.name), default=None)


def invoiced(db: Session, actor: WorkshopActor, question: str) -> ToolResult:
    """What was invoiced in the period, less what was taken back."""
    called, first, after = period(question, today())
    zone = ZoneInfo(settings.WORKSHOP_TIMEZONE)
    query = select(InvoiceBasisDB).where(
        InvoiceBasisDB.tenant_id == actor.tenant_id,
        InvoiceBasisDB.created_at >= datetime.combine(first, time(), zone),
        InvoiceBasisDB.created_at < datetime.combine(after, time(), zone),
    )
    customer = _named_customer(db, actor.tenant_id, question)
    if customer is not None:
        query = query.where(InvoiceBasisDB.customer_id == customer.id)
    bases = list(db.scalars(query.order_by(InvoiceBasisDB.created_at.desc())))
    invoices = [basis for basis in bases if basis.kind == "invoice"]
    taken_back = [basis for basis in bases if basis.kind != "invoice"]
    net = sum((basis.net_amount for basis in bases), Decimal("0"))
    gross = sum((basis.total_amount for basis in bases), Decimal("0"))

    result = ToolResult("invoiced", "Fakturerat")
    dates = (first.isoformat() if after - first == timedelta(days=1)
             else f"{first.isoformat()} till {(after - timedelta(days=1)).isoformat()}")
    whom = f" till {customer.name}" if customer is not None else ""
    result.add(f"Fakturerat {called} ({dates}){whom}: {kronor(net)} exkl. moms, {kronor(gross)} inkl. moms")
    result.add(f"Antal fakturaunderlag: {len(invoices)}")
    if taken_back:
        result.add(f"Makulerade eller krediterade underlag, redan avdragna: {len(taken_back)} "
                   f"({kronor(sum((basis.net_amount for basis in taken_back), Decimal('0')))} exkl. moms)")
    orders = {order.id: order for order in db.scalars(select(WorkOrderDB).where(
        WorkOrderDB.tenant_id == actor.tenant_id,
        WorkOrderDB.id.in_({basis.work_order_id for basis in invoices[:LIST_LIMIT]})))} if invoices else {}
    for basis in invoices[:LIST_LIMIT]:
        result.add(f"Order {basis.order_number}, {local_day(basis.created_at).isoformat()}: "
                   f"{kronor(basis.net_amount)} exkl. moms", tools.order_source(orders[basis.work_order_id]))
    if len(invoices) > LIST_LIMIT:
        result.add(f"och {len(invoices) - LIST_LIMIT} till")
    return result


def _when(order: WorkOrderDB, day: date) -> str:
    if order.planned_date is None:
        return "utan datum"
    late = (day - order.planned_date).days
    if late > 0:
        return f"planerad {order.planned_date.isoformat()}, {late} {'dag' if late == 1 else 'dagar'} sen"
    return "planerad idag" if late == 0 else f"planerad {order.planned_date.isoformat()}"


def _order_line(order: WorkOrderDB, day: date) -> str:
    text = f"Order {order.order_number}" + (f" {order.description[:60]}" if order.description else "")
    return f"{text}: {_when(order, day)}, {tools.STATUS_TEXT[order.status]}"


def late_jobs(db: Session, actor: WorkshopActor) -> ToolResult:
    day = today()
    result = ToolResult("late_jobs", "Försenade jobb")
    late = [order for order in tools.open_orders(db, actor)
            if order.planned_date is not None and order.planned_date < day]
    if not late:
        result.add("Inga jobb är försenade: inget öppet jobb har ett planerat datum som har passerat.")
        return result
    result.add(f"Försenade jobb: {len(late)}" + ("" if tools.plans_work(actor) else " (dina och otilldelade)"))
    emails = tools._emails(db, actor.tenant_id, [order.assigned_to for order in late])
    for order in late[:LIST_LIMIT]:
        whose = person(emails[order.assigned_to]) if order.assigned_to in emails else "ingen tekniker"
        result.add(f"{_order_line(order, day)}, {whose}", tools.order_source(order))
    if len(late) > LIST_LIMIT:
        result.add(f"och {len(late) - LIST_LIMIT} till")
    return result


def my_day(db: Session, actor: WorkshopActor) -> list[ToolResult]:
    """The caller's own jobs for today, the one they are on first; for
    whoever has none and plans the work, what the office should do."""
    day = today()
    mine = [order for order in tools.open_orders(db, actor) if order.assigned_to == actor.user_id]
    now_or_late = [order for order in mine
                   if order.status == "in_progress" or (order.planned_date is not None and order.planned_date <= day)]
    now_or_late.sort(key=lambda order: (order.status != "in_progress", order.planned_date or day))
    result = ToolResult("my_day", "Dina jobb idag")
    for order in now_or_late[:LIST_LIMIT]:
        result.add(_order_line(order, day), tools.order_source(order))
    if len(now_or_late) > LIST_LIMIT:
        result.add(f"och {len(now_or_late) - LIST_LIMIT} till")
    if not now_or_late:
        result.add("Du har inga jobb planerade idag.")
    rest = [order for order in mine if order not in now_or_late]
    undated = [order for order in rest if order.planned_date is None]
    coming = [order for order in rest if order.planned_date is not None]
    if undated:
        result.add(f"Dina jobb utan datum: {len(undated)} ("
                   + ", ".join(order.order_number for order in undated[:LIST_LIMIT]) + ")",
                   *(tools.order_source(order) for order in undated[:LIST_LIMIT]))
    if coming:
        result.add(f"Nästa planerade jobb: {_order_line(coming[0], day)}", tools.order_source(coming[0]))
    if not tools.plans_work(actor):
        return [result]
    points = assistant_ops.today_result(assistant_ops.today_points(
        db, actor, assistant_ops.stock_deviations(db, actor), assistant_ops.machines(db, actor)))
    return [*([result] if mine else []), points, foresee.suggestions_result(db, actor)]


def at_work(db: Session, actor: WorkshopActor) -> ToolResult:
    """Who is clocked in now, who has a break and which job each is on. The
    office sees everyone, others themselves, as under Tider."""
    everyone = has_permission(actor.role, Permission.MANAGE_WORK_ORDERS)
    result = ToolResult("at_work", "Instämplade just nu" if everyone else "Din stämpling just nu")
    days = select(WorkDayDB).where(WorkDayDB.tenant_id == actor.tenant_id, WorkDayDB.ended_at.is_(None))
    running = (
        select(WorkSessionDB.user_id, WorkOrderDB)
        .join(WorkOrderDB, WorkOrderDB.id == WorkSessionDB.work_order_id)
        .where(WorkSessionDB.tenant_id == actor.tenant_id, WorkSessionDB.started_at.is_not(None),
               WorkSessionDB.ended_at.is_(None), WorkSessionDB.user_id.is_not(None))
    )
    if not everyone:
        days = days.where(WorkDayDB.user_id == actor.user_id)
        running = running.where(WorkSessionDB.user_id == actor.user_id)
    here = {day.user_id: day for day in db.scalars(days.order_by(WorkDayDB.started_at))}
    jobs = {who: order for who, order in db.execute(running)}
    emails = tools._emails(db, actor.tenant_id, [*here, *jobs])
    zone = ZoneInfo(settings.WORKSHOP_TIMEZONE)

    def clock(moment: datetime) -> str:
        local = moment.astimezone(zone)
        return local.strftime("%H:%M") if local.date() == today() else local.strftime("%Y-%m-%d %H:%M")

    def on_job(who: uuid.UUID) -> str:
        order = jobs.get(who)
        if order is None:
            return "inget jobb igång"
        return ("internt arbete" if order.order_number in INTERNAL_ORDER_NUMBERS
                else f"jobbar med order {order.order_number}")

    if everyone:
        result.add(f"Instämplade: {len(here)}")
    elif not here:
        result.add("Du är inte instämplad.")
    for who, day in here.items():
        state = f"på rast sedan {clock(day.open_break.started_at)}" if day.open_break is not None else on_job(who)
        order = jobs.get(who)
        result.add(f"{person(emails.get(who))}: inne sedan {clock(day.started_at)}, {state}",
                   *([tools.order_source(order)] if order is not None else []))
    for who, order in jobs.items():
        if who not in here:
            result.add(f"{person(emails.get(who))}: inte instämplad, men klockan går på order {order.order_number}",
                       tools.order_source(order))
    if not everyone:
        result.add("Vilka andra som är inne ser kontoret under Tider.")
    return result


def hour_price(db: Session, actor: WorkshopActor) -> ToolResult:
    prices = company_prices(db, actor.tenant_id)
    result = ToolResult("prices", "Timpris")

    def both(amount: Decimal) -> str:
        with_vat = (amount * (100 + prices.vat_percent) / 100).quantize(Decimal("0.01"))
        return f"{kronor(amount)} exkl. moms, {kronor(with_vat)} inkl. moms"

    result.add(f"En arbetstimme kostar {both(prices.hourly_rate)}")
    result.add(f"En timmes restid kostar {both(prices.travel_rate)}" if prices.travel_rate is not None
               else "Restid kostar lika mycket som arbetstid")
    result.add("Varje påbörjad kvart räknas")
    own = [customer for customer in db.scalars(select(CustomerDB).where(
        CustomerDB.tenant_id == actor.tenant_id, CustomerDB.hourly_rate.is_not(None),
        CustomerDB.archived_at.is_(None)).order_by(CustomerDB.name))]
    if own:
        listed = ", ".join(f"{customer.name} {kronor(customer.hourly_rate)}" for customer in own[:LIST_LIMIT])
        result.add(f"Kunder med eget timpris (exkl. moms): {listed}" + (" med flera" if len(own) > LIST_LIMIT else ""))
    return result


def answers(db: Session, actor: WorkshopActor, question: str) -> tuple[list[ToolResult], list[str]] | None:
    """The answers and what the role may not see; None for other questions."""
    if INVOICED.search(question) and not NOT_YET.search(question):
        return ([invoiced(db, actor, question)], []) if tools.sees_finance(actor) else ([], [tools.OFFICE_ONLY])
    if HOUR_PRICE.search(question):
        if not has_permission(actor.role, Permission.VIEW_PRICES):
            return [], ["Priser visas bara för kontoret, lagret och administratören."]
        return [hour_price(db, actor)], []
    if AT_WORK.search(question):
        return [at_work(db, actor)], []
    if LATE.search(question):
        return [late_jobs(db, actor)], []
    # What to begin with is about the whole state (assistant_ops), not a list.
    if MY_DAY.search(question) and not re.search(r"\b(först|ta tag i|prioriter\w*)\b", question, re.I):
        return my_day(db, actor), []
    return None
