"""Questions about what is wrong or about to go wrong: material nobody has
charged for, balances that do not add up, what to count, jobs at risk of
being late, machines due for service, vans to refill, and who suits a job.

The answers are the records the pages show (app/workshop/deviations,
count_risk.py, refill_service.py), so the assistant and the pages give the
same numbers. Read-only. A cause nobody has confirmed is called possible,
and what the system cannot know is said to be missing, never guessed."""

import re
import uuid

from collections import Counter, defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.security.models import UserDB
from app.security.permissions import Permission, UserRole, has_permission
from app.services import assistant_ops
from app.services.assistant import foresee, tools
from app.services.assistant.facts import Source, ToolResult, kronor, number, person
from app.workshop import count_risk, foresight, refill_service
from app.workshop.common import CLOSED_STATUSES, INTERNAL_ORDER_NUMBERS
from app.workshop.dependencies import WorkshopActor
from app.workshop.deviations import service as deviations
from app.workshop.deviations.kinds import KINDS
from app.workshop.deviations.records import ACTIVE
from app.workshop.field_service import _interval
from app.workshop.lots import today
from app.workshop.models import (
    DeviationDB,
    MachineDB,
    PartDB,
    StockLocationDB,
    StockMovementDB,
    WorkOrderBackorderDB,
    WorkOrderDB,
)
from app.workshop.tables import local

LIST_LIMIT = tools.LIST_LIMIT

UNBILLED = re.compile(
    r"\b(sakna\w*|glöm\w*|miss\w*|tappa\w*|utebliv\w*)\b.*\b(debiter\w*|faktur\w*|materialrad\w*)"
    r"|\b(debiter\w*|faktur\w*)\b.*\b(sakna\w*|glöm\w*|miss\w*)\b|\bglömt\b.*\bmaterial|\bmaterial\w*\b.*\bglömt", re.I)
WHY_BALANCE = re.compile(r"\bvarför\b.*\b(saldo\w*|lager\w*|antal\w*|stämmer|differ\w*|avvik\w*)|\bstämmer\s+inte\b.*\bsaldo|\bsaldo\w*\b.*\bstämmer\s+inte\b", re.I)
MOST_DEVIATIONS = re.compile(r"\b(flest|mest|störst\w*|oftast|vanligast\w*)\b.*\b(avvikels\w*|lageravvikels\w*|differens\w*|lagerfel)", re.I)
TO_COUNT = re.compile(r"\b(vad|vilka|vilken|något|någon)\b.*\b(inventeras|kontrollräknas|räknas)\b|\brekommenderad\w*\s+inventering", re.I)
LATE_RISK = re.compile(r"\b(risk\w*|kan|hinn\w*|snart)\b.*\b(försena\w*|sen[at]?|i\s+tid)\b|\bförseningsrisk", re.I)
SERVICE_DUE = re.compile(r"\bmaskin\w*\b.*\bservice\b|\bservice\b.*\b(snart|dags|närmar)\b", re.I)
WHO_FITS = re.compile(r"\b(vilken|vem|vilka)\b.*\b(tekniker\w*|passar|kan ta)\b.*\b(pass\w*|bäst|ta|jobb\w*|order\w*)\b", re.I)
VANS = re.compile(r"\b(service)?bil(ar|arna|en)?\b.*\b(fyll\w*|påfyll\w*|saknar|laddas?)\b|\bfyll\w*\s+på\b.*\bbil", re.I)
FAULTS = re.compile(r"\b(fel|problem|haverier?)\b.*\b(återkom\w*|oftast|flest|vanligast\w*|igen)\b|\b(återkommande|vanligaste)\s+(fel\w*|problem\w*)", re.I)

NOT_CHARGED = "Vad som kan saknas på fakturan visas bara för den som fakturerar."
PLANNING = "Planeringen av alla jobb visas bara för kontoret och administratören."

_SERVICE = re.compile(r"\bservice\b|\bgenomgång\b", re.I)
SERVICE_SOON = timedelta(days=30)
DEVIATIONS_PAGE = Source("page", "/avvikelser", "Avvikelser")


def _more(result: ToolResult, found: list, what: str = "till") -> None:
    if len(found) > LIST_LIMIT:
        result.add(f"och {len(found) - LIST_LIMIT} {what}")


def unbilled(db: Session, actor: WorkshopActor) -> ToolResult:
    """Orders whose material may not all be charged for. What it may be
    worth, what was added and what was invoiced are never added up."""
    deviations.sync(db, actor.tenant_id)
    rows = [row for row in deviations.current(db, actor) if row.kind in ("missing_material", "note_conflict", "order_without_material")]
    money = deviations.money(db, actor.tenant_id)
    result = ToolResult("unbilled", "Material som kan sakna debitering")
    if not rows:
        result.add("Ingen order ser ut att sakna material just nu, efter vad som står i texterna och vad liknande jobb brukar använda.")
    orders = {order.id: order for order in db.scalars(select(WorkOrderDB).where(
        WorkOrderDB.tenant_id == actor.tenant_id, WorkOrderDB.id.in_([row.work_order_id for row in rows])))} if rows else {}
    if rows:
        result.add(f"Möjligt saknat material: {len(rows)} fall på {len(orders)} {'order' if len(orders) == 1 else 'ordrar'}")
    for row in rows[:LIST_LIMIT]:
        order = orders.get(row.work_order_id)
        sure = {"high": "starkt underlag", "medium": "troligt", "low": "osäkert"}.get(row.confidence or "", "")
        worth = f", möjligt värde {kronor(row.amount)}" if row.amount else ""
        result.add(f"Order {order.order_number if order else '?'}: {row.description.rstrip('.')}{f' ({sure})' if sure else ''}{worth}",
                   *([tools.order_source(order)] if order else []))
    _more(result, rows, "till på sidan Avvikelser")
    result.add(f"Möjlig debitering som inte är kontrollerad: {kronor(money['possible_amount'])} exkl. moms")
    result.add(f"Tillagt på ordrar efter en varning, ännu inte fakturerat: {kronor(money['added_amount'])}")
    result.add(f"Tillagt efter en varning och fakturerat: {kronor(money['invoiced_amount'])}", DEVIATIONS_PAGE)
    if rows:
        result.add("Inget läggs till av sig självt: fråga teknikern och lägg till materialet på ordern om det användes.")
    return result


def _stock_rows(db: Session, actor: WorkshopActor) -> list[DeviationDB]:
    """This year's deviations in balances, settled ones too."""
    kinds = [name for name, kind in KINDS.items() if kind.group in ("negative", "count", "confirmed", "shrinkage", "erp")]
    kinds.append("withdrawal_shortfall")
    return list(db.scalars(select(DeviationDB).where(
        DeviationDB.tenant_id == actor.tenant_id, DeviationDB.kind.in_(kinds), DeviationDB.part_id.is_not(None),
        *deviations.visible(actor.role))))


def most_deviations(db: Session, actor: WorkshopActor) -> ToolResult:
    deviations.sync(db, actor.tenant_id)
    result = ToolResult("most_deviations", "Artiklar med flest lageravvikelser")
    by_part: dict[uuid.UUID, list[DeviationDB]] = defaultdict(list)
    for row in _stock_rows(db, actor):
        by_part[row.part_id].append(row)
    if not by_part:
        result.add("Inga lageravvikelser är registrerade.")
        return result
    parts = {part.id: part for part in db.scalars(select(PartDB).where(
        PartDB.tenant_id == actor.tenant_id, PartDB.id.in_(by_part)))}
    ranked = sorted(by_part.items(), key=lambda each: (-sum(row.occurrences for row in each[1]), parts[each[0]].article_number))
    for part_id, rows in ranked[:LIST_LIMIT]:
        times = sum(row.occurrences for row in rows)
        kinds = Counter(KINDS[row.kind].title.lower() for row in rows)
        result.add(f"{parts[part_id].article_number} {parts[part_id].name}: {times} {'avvikelse' if times == 1 else 'avvikelser'} "
                   f"({', '.join(kinds)})", tools.part_source(parts[part_id]))
    _more(result, ranked, "artiklar till")
    return result


MOVEMENTS = {"opening_balance": "Startsaldo", "opening_reversal": "Startsaldo ångrat", "receipt": "Inleverans", "withdrawal": "Uttag", "return": "Retur",
             "transfer_out": "Flyttat ut", "transfer_in": "Flyttat in", "count_adjustment": "Rättat vid räkning",
             "stock_count": "Rättat vid inventering", "tracking_change": "Ändrad batchspårning"}


def why_balance(db: Session, actor: WorkshopActor, question: str) -> ToolResult:
    """What is known about one part's balance, and causes that are possible."""
    result = ToolResult("why_balance", "Varför saldot inte stämmer")
    parts = foresee.find_parts(db, actor.tenant_id, question)
    if not parts:
        result.add("Skriv artikelnumret eller namnet på artikeln, så visar jag vad som har hänt med saldot.")
        return result
    if len(parts) > 3:
        result.add("Flera artiklar passar. Skriv artikelnumret på den du menar.")
        for part in parts[:LIST_LIMIT]:
            result.add(f"{part.article_number} {part.name}", tools.part_source(part))
        return result
    deviations.sync(db, actor.tenant_id)
    rows = _stock_rows(db, actor)
    places = {place.id: place.name for place in db.scalars(select(StockLocationDB).where(
        StockLocationDB.tenant_id == actor.tenant_id))}
    for part in parts:
        held = ", ".join(f"{number(each.quantity)} {part.unit} på {places[each.location_id]}" for each in part.stock_balances)
        result.add(f"{part.article_number} {part.name}: saldot är {number(part.stock_quantity)} {part.unit}"
                   f"{f' ({held})' if held else ''}", tools.part_source(part))
        found = [row for row in rows if row.part_id == part.id]
        causes = []
        for row in found:
            settled = "" if row.status in ACTIVE else " (avslutad)"
            result.add(f"Registrerat: {row.description.rstrip('.')}{settled}")
            if row.cause:
                result.add(f"Orsak som någon har angett: {count_risk.REASON_TEXT[row.cause]}")
            else:
                causes += [cause for cause in KINDS[row.kind].causes if cause not in causes]
        if not found:
            result.add("Ingen avvikelse är registrerad på artikeln. Om hyllan visar ett annat antal, räkna artikeln så syns skillnaden.")
        elif causes:
            result.add("Möjliga orsaker, inte bekräftade: " + " ".join(causes[:4]))
        latest = list(db.scalars(select(StockMovementDB).where(
            StockMovementDB.tenant_id == actor.tenant_id, StockMovementDB.part_id == part.id)
            .order_by(StockMovementDB.sequence.desc()).limit(5)))
        for event in latest:
            result.add(f"{local(event.created_at).strftime('%Y-%m-%d %H:%M')}: {MOVEMENTS[event.kind]} "
                       f"{'+' if event.quantity > 0 else ''}{number(event.quantity)} {part.unit} på {places[event.location_id]}, "
                       f"saldo efter {number(event.balance_after)}")
    result.add("Systemet ser bara det som har registrerats. Den verkliga orsaken får du genom att räkna och fråga den som tog artikeln.")
    return result


def to_count(db: Session, actor: WorkshopActor) -> ToolResult:
    found = count_risk.recommended(db, actor.tenant_id, prices=has_permission(actor.role, Permission.VIEW_PRICES))
    result = ToolResult("to_count", "Att inventera först")
    if not found["rows"]:
        result.add("Ingen artikel sticker ut som osäker just nu.")
        return result
    result.add(f"Artiklar som bör räknas: {found['total']}")
    parts = {part.id: part for part in db.scalars(select(PartDB).where(
        PartDB.tenant_id == actor.tenant_id, PartDB.id.in_([row["part_id"] for row in found["rows"][:LIST_LIMIT]])))}
    risk = {"high": "hög risk", "medium": "medelrisk", "low": "låg risk"}
    for row in found["rows"][:LIST_LIMIT]:
        result.add(f"{row['article_number']} {row['name']} på {', '.join(row['locations'])} ({risk[row['risk']]}): "
                   + ". ".join(row["reasons"]), tools.part_source(parts[row["part_id"]]))
    _more(result, found["rows"], "till")
    if found["estimated_minutes"]:
        result.add(f"Beräknad tid för hela listan: cirka {found['estimated_minutes']} minuter, efter hur lång tid era tidigare räkningar har tagit")
    if has_permission(actor.role, Permission.COUNT_STOCK):
        result.add("Du startar räkningen på Lager, Inventering.", Source("page", "/lager/inventering", "Inventering"))
    return result


def late_risk(db: Session, actor: WorkshopActor) -> ToolResult:
    """Open jobs that are late, or have a reason to become it."""
    result = ToolResult("late_risk", "Jobb som riskerar att bli försenade")
    day = today()
    orders = {order.id: order for order in tools.open_orders(db, actor) if order.kind == "job"}
    why: dict[uuid.UUID, list[str]] = defaultdict(list)
    for order in orders.values():
        if order.planned_date is None:
            continue
        if order.planned_date < day:
            why[order.id].append(f"redan försenad, planerad {order.planned_date.isoformat()}")
        elif order.assigned_to is None and order.planned_date <= day + timedelta(days=2):
            why[order.id].append(f"ingen tekniker, planerad {foresee.day_text(order.planned_date)}")
    for need in foresight.needs(db, actor.tenant_id).values():
        lack = foresight.missing(need)
        if lack > 0:
            part = need["part"]
            for line in need["lines"]:
                if line["work_order_id"] in orders and line["planned_date"] is not None:
                    sure = "saknas" if line["kind"] == "planned" else "fattas troligen, efter tidigare jobb"
                    why[line["work_order_id"]].append(f"{part.article_number} {part.name} {sure}")
    for order_id, name in db.execute(
        select(WorkOrderBackorderDB.work_order_id, PartDB.name)
        .join(PartDB, PartDB.id == WorkOrderBackorderDB.part_id)
        .where(WorkOrderBackorderDB.tenant_id == actor.tenant_id, WorkOrderBackorderDB.cancelled_at.is_(None),
               WorkOrderBackorderDB.received_quantity < WorkOrderBackorderDB.quantity)
    ):
        if order_id in orders:
            why[order_id].append(f"väntar på beställd {name}")
    if not why:
        result.add("Inget öppet jobb visar någon risk: inga har passerat sitt datum, saknar tekniker nära inpå eller saknar material.")
        return result
    ranked = sorted(why, key=lambda each: (orders[each].planned_date or date.max, orders[each].order_number))
    result.add(f"Jobb med risk: {len(ranked)}")
    for order_id in ranked[:LIST_LIMIT]:
        order = orders[order_id]
        result.add(f"Order {order.order_number}{f' {order.description[:50].rstrip(chr(46))}' if order.description else ''}: "
                   + "; ".join(dict.fromkeys(why[order_id])), tools.order_source(order))
    _more(result, ranked)
    return result


def service_due(db: Session, actor: WorkshopActor) -> ToolResult:
    """Machines whose services have come regularly and are due again."""
    result = ToolResult("service_due", "Maskiner som snart behöver service")
    visits: dict[uuid.UUID, set[date]] = defaultdict(set)
    booked = set()
    for order in db.scalars(select(WorkOrderDB).where(
            WorkOrderDB.tenant_id == actor.tenant_id, WorkOrderDB.machine_id.is_not(None))):
        text = f"{order.description or ''} {order.work_text or ''}"
        if not (_SERVICE.search(text) or _interval(order.description)):
            continue
        if order.status not in CLOSED_STATUSES:
            booked.add(order.machine_id)
        elif order.completed_at is not None:
            visits[order.machine_id].add(local(order.completed_at).date())
    machines = {machine.id: machine for machine in db.scalars(select(MachineDB).where(
        MachineDB.tenant_id == actor.tenant_id, MachineDB.archived_at.is_(None)))}
    day, due = today(), []
    regular = 0
    for machine_id, days in visits.items():
        if machine_id not in machines or len(days) < 3:
            continue
        regular += 1
        ordered = sorted(days)
        between = (ordered[-1] - ordered[0]).days / (len(ordered) - 1)
        expected = ordered[-1] + timedelta(days=round(between))
        if expected <= day + SERVICE_SOON and machine_id not in booked:
            due.append((expected, machines[machine_id], ordered[-1], round(between)))
    due.sort(key=lambda each: (each[0], each[1].machine_number))
    for expected, machine, latest, between in due[:LIST_LIMIT]:
        label = f"{machine.machine_number} {machine.model}"
        result.add(f"{label}: väntas {'sedan ' if expected < day else ''}{expected.isoformat()} "
                   f"(senaste service {latest.isoformat()}, i snitt var {between}:e dag)", Source("machine", machine.id, label))
    _more(result, due)
    if not due:
        result.add("Ingen maskin är på väg mot service efter sin tidigare takt.")
    if booked & machines.keys():
        result.add(f"Maskiner som redan har en öppen serviceorder: {len(booked & machines.keys())}")
    missing = len(machines) - regular
    if missing:
        result.add(f"Maskiner som inte kan bedömas: {missing}. De har färre än tre avslutade servicar i systemet.")
    result.add("Beräkningen går på datum. Maskinernas mätarställning finns inte i systemet.")
    return result


def who_fits(db: Session, actor: WorkshopActor, question: str) -> ToolResult:
    """Who suits a job: how much each technician has that day and how often
    they have worked on the machine or the model."""
    result = ToolResult("who_fits", "Vilken tekniker som passar")
    orders = tools.open_orders(db, actor)
    named = [order for order in orders if re.search(rf"(?<!\w){re.escape(order.order_number)}(?!\w)", question, re.I)]
    if not named:
        found = foresee._assign(db, actor)
        for each in found[:LIST_LIMIT]:
            result.add(f"{each['title']}: {each['detail']}")
        if not found:
            result.add("Inget brådskande jobb saknar tekniker. Skriv ett ordernummer, så visar jag vem som passar för just det jobbet.")
        return result
    people = dict(db.execute(select(UserDB.id, UserDB.email).where(
        UserDB.tenant_id == actor.tenant_id, UserDB.is_active.is_(True), UserDB.role == UserRole.TECHNICIAN.value)).all())
    if not people:
        result.add("Inga aktiva tekniker finns i företaget.")
        return result
    order = named[0]
    day = max(order.planned_date or today(), today())
    machine = db.get(MachineDB, order.machine_id) if order.machine_id else None
    on_machine, on_model = Counter(), Counter()
    if machine is not None:
        for machine_id, user_id in db.execute(
            select(WorkOrderDB.machine_id, WorkOrderDB.assigned_to).join(MachineDB, MachineDB.id == WorkOrderDB.machine_id)
            .where(WorkOrderDB.tenant_id == actor.tenant_id, WorkOrderDB.status.in_(CLOSED_STATUSES),
                   WorkOrderDB.assigned_to.in_(people), MachineDB.model == machine.model)
        ):
            on_model[user_id] += 1
            on_machine[user_id] += machine_id == machine.id
    load = Counter(each.assigned_to for each in orders if each.id != order.id and each.planned_date is not None
                   and (each.planned_date == day or (day == today() and each.planned_date < day)))
    ranked = sorted(people, key=lambda each: (-min(on_machine[each], 1), -min(on_model[each], 1), load[each],
                                              -on_model[each], people[each]))
    result.add(f"Order {order.order_number}, {foresee.day_text(day)}"
               + (f", {machine.machine_number} {machine.model}" if machine else ", ingen maskin angiven"), tools.order_source(order))
    for user_id in ranked[:LIST_LIMIT]:
        knows = (f"har gjort {on_machine[user_id]} jobb på maskinen" if on_machine[user_id]
                 else f"har gjort {on_model[user_id]} jobb på samma modell" if on_model[user_id] else "har inte jobbat på modellen")
        result.add(f"{person(people[user_id])}: {load[user_id]} jobb i schemat {foresee.day_text(day)}, {knows}")
    result.add("Listan bygger på schemat och tidigare jobb. Behörigheter och frånvaro finns inte i systemet, så det avgör du.")
    return result


def vans(db: Session, actor: WorkshopActor) -> ToolResult:
    """Vans below their own levels, or without what tomorrow's jobs need."""
    result = ToolResult("van_refill", "Servicebilar att fylla på")
    query = select(StockLocationDB).where(
        StockLocationDB.tenant_id == actor.tenant_id, StockLocationDB.kind == "vehicle", StockLocationDB.archived_at.is_(None))
    if not tools.sees_all_vans(actor):
        query = query.where(StockLocationDB.technician_id == actor.user_id)
    found = list(db.scalars(query.order_by(StockLocationDB.name)))
    if not found:
        result.add("Ingen servicebil finns registrerad.")
        return result
    parts = {part.id: part for part in db.scalars(select(PartDB).where(PartDB.tenant_id == actor.tenant_id)
                                                  .options(selectinload(PartDB.balances)))}
    full, without = [], []
    for van in found:
        levels = refill_service.levels(db, actor.tenant_id, van.id)
        low = [row for row in levels if row["refill"] > 0]
        for row in low[:LIST_LIMIT]:
            short = "" if row["source_stock"] >= row["refill"] else f", men bara {number(row['source_stock'])} finns att hämta"
            result.add(f"{van.name}: {row['article_number']} {row['name']}, fyll på {number(row['refill'])} {row['unit']} "
                       f"(har {number(row['stock'])}, ska ha minst {number(row['min_level'])}){short}",
                       tools.part_source(parts[row["part_id"]]))
        _more(result, low, f"artiklar till i {van.name}")
        if not levels:
            without.append(van.name)
        elif not low:
            full.append(van.name)
    if full:
        result.add(f"Behöver inget: {', '.join(full)}")
    if without:
        result.add(f"Saknar nivåer, så de kan inte bedömas: {', '.join(without)}")
    if tools.sees_all_vans(actor):
        result.add("Nivåer och plocklista finns på Lager, Fyll på bilar.", Source("page", "/lager/pafyllning", "Fyll på bilar"))
    return result


def faults(db: Session, actor: WorkshopActor) -> ToolResult:
    """The same description again on the same machine or model, in a year."""
    result = ToolResult("recurring_faults", "Fel som återkommer")
    since = today() - timedelta(days=365)
    rows = db.execute(
        select(WorkOrderDB, MachineDB).outerjoin(MachineDB, MachineDB.id == WorkOrderDB.machine_id)
        .where(WorkOrderDB.tenant_id == actor.tenant_id, WorkOrderDB.kind == "job",
               WorkOrderDB.order_number.not_in(INTERNAL_ORDER_NUMBERS))).all()
    recent = [(order, machine) for order, machine in rows if local(order.created_at).date() >= since]
    found = assistant_ops.recurring_faults([order for order, _ in recent])
    for each in found[:LIST_LIMIT]:
        models = Counter(machine.model for order, machine in recent
                         if machine is not None and (order.description or "").strip().lower() == each["text"].lower())
        where = ", ".join(f"{model} {times} ggr" for model, times in models.most_common(3))
        result.add(f"{each['text'].rstrip('.')}: {each['times']} jobb senaste året{f' ({where})' if where else ''}")
    if not found:
        result.add("Ingen beskrivning återkommer på flera jobb det senaste året.")
    result.add("Räknat på hur jobben är beskrivna. Samma fel med olika ord räknas som olika.")
    return result


def _named(question: str) -> str | None:
    """What the question asks for, by the function that answers it."""
    asks_when = re.search(r"\b(snart|dags|behöv\w*|närmar)\b", question, re.I)
    for name, pattern, also in (
        ("unbilled", UNBILLED, True), ("why_balance", WHY_BALANCE, True), ("most_deviations", MOST_DEVIATIONS, True),
        ("to_count", TO_COUNT, not re.search(r"beställ|köp", question, re.I)), ("late_risk", LATE_RISK, True),
        ("who_fits", WHO_FITS, True), ("vans", VANS, True), ("faults", FAULTS, True), ("service_due", SERVICE_DUE, asks_when),
    ):
        if also and pattern.search(question):
            return name
    return None


def answers(db: Session, actor: WorkshopActor, question: str) -> tuple[list[ToolResult], list[str]] | None:
    """The answers and what the role may not see; None for other questions,
    and for a question about one machine, whose history answers it."""
    asked = _named(question)
    if asked is None or tools.find_machines(db, actor.tenant_id, question):
        return None
    if asked == "unbilled" and not tools.sees_finance(actor):
        return [], [NOT_CHARGED]
    if asked == "who_fits" and not tools.plans_work(actor):
        return [], [PLANNING]
    if asked in ("why_balance", "who_fits"):
        return [{"why_balance": why_balance, "who_fits": who_fits}[asked](db, actor, question)], []
    return [{"unbilled": unbilled, "most_deviations": most_deviations, "to_count": to_count, "late_risk": late_risk,
             "vans": vans, "faults": faults, "service_due": service_due}[asked](db, actor)], []
