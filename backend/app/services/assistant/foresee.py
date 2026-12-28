"""The assistant in the daily work: what to do next, and whether a part is
free or somebody is about to use it.

It builds on app/workshop/foresight.py, so every line comes from planned
parts, earlier jobs and the stock, with the reason written out. It only
suggests: nothing is reserved, ordered or assigned until a person does it
on the page the suggestion links to. No prices, so every role may read it.
"""

import re
import uuid

from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.security.models import UserDB
from app.security.permissions import Permission, UserRole, has_permission
from app.services.assistant import tools
from app.services.assistant.facts import Source, ToolResult, number, person, route
from app.workshop import foresight
from app.workshop.common import CLOSED_STATUSES
from app.workshop.dependencies import WorkshopActor
from app.workshop.lots import today
from app.workshop.models import PartDB, PartNumberDB, StockBalanceDB, StockLocationDB, WorkOrderDB


ZERO = Decimal("0")

# Jobs this close are worth packing the van for.
PACK_DAYS = 3
# At most this many suggestions of each kind, so the list is read.
PER_KIND = 3
MAX_PARTS_NAMED = 4


def day_text(day: date | None) -> str:
    """"idag", "imorgon", "2026-12-31"; "utan planerad dag" when None."""
    if day is None:
        return "utan planerad dag"
    offset = (day - today()).days
    if offset < 0:
        return f"försenad sedan {day.isoformat()}"
    return {0: "idag", 1: "imorgon"}.get(offset, day.isoformat())


def _amount(quantity: Decimal, part: PartDB) -> str:
    return f"{number(quantity)} {part.unit}"


def _listed(texts: list[str]) -> str:
    more = len(texts) - MAX_PARTS_NAMED
    return ", ".join(texts[:MAX_PARTS_NAMED]) + (f" och {more} till" if more > 0 else "")


def _people(db: Session, actor: WorkshopActor, needs: dict[uuid.UUID, dict]) -> dict[uuid.UUID, str]:
    """Who the jobs that need parts are given to: user id -> e-mail."""
    return tools._emails(db, actor.tenant_id, {line["assigned_to"] for need in needs.values() for line in need["lines"]})


def needs_list(db: Session, actor: WorkshopActor) -> list[dict]:
    """Per part that open jobs will need: who needs it, when and why. The
    app shows it where a part is taken or looked up."""
    needs = foresight.needs(db, actor.tenant_id)
    emails = _people(db, actor, needs)
    return [
        {
            "part_id": str(part_id), "reserved": float(need["reserved"]), "expected": float(need["expected"]),
            "missing": float(foresight.missing(need)),
            "lines": [
                {"work_order_id": str(line["work_order_id"]), "order_number": line["order_number"],
                 "planned_date": line["planned_date"].isoformat() if line["planned_date"] else None,
                 "person": person(emails[line["assigned_to"]]) if line["assigned_to"] in emails else None,
                 "quantity": float(line["quantity"]), "kind": line["kind"], "reason": line["reason"]}
                for line in need["lines"]
            ],
        }
        for part_id, need in sorted(needs.items(), key=lambda each: each[1]["part"].article_number)
    ]


# ---------------------------------------------------------------------------
# Suggestions: what to do next
# ---------------------------------------------------------------------------

def _suggestion(area: str, key: str, title: str, detail: str, label: str, to: str | None) -> dict:
    return {"area": area, "key": key, "title": title, "detail": detail, "label": label, "route": to}


def _pack(db: Session, actor: WorkshopActor, needs: dict[uuid.UUID, dict]) -> list[dict]:
    """What the user's own next jobs need that is not in their van."""
    limit = today() + timedelta(days=PACK_DAYS)
    wanted: dict[uuid.UUID, list[tuple[PartDB, dict]]] = defaultdict(list)
    for need in needs.values():
        for line in need["lines"]:
            if line["assigned_to"] == actor.user_id and line["planned_date"] is not None and line["planned_date"] <= limit:
                wanted[line["work_order_id"]].append((need["part"], line))
    if not wanted:
        return []
    van = tools.van_of(db, actor)
    part_ids = {part.id for rows in wanted.values() for part, _ in rows}
    in_van = {
        part_id: max(Decimal(quantity), ZERO) for part_id, quantity in db.execute(
            select(StockBalanceDB.part_id, StockBalanceDB.quantity).where(
                StockBalanceDB.tenant_id == actor.tenant_id, StockBalanceDB.location_id == van.id,
                StockBalanceDB.part_id.in_(part_ids)))
    } if van is not None else {}
    shelves = dict(db.execute(select(StockLocationDB.id, StockLocationDB.code).where(
        StockLocationDB.tenant_id == actor.tenant_id,
        StockLocationDB.id.in_({part.default_location_id for rows in wanted.values() for part, _ in rows
                                if part.default_location_id}))).all())
    found = []
    for order_id, rows in sorted(wanted.items(), key=lambda each: (each[1][0][1]["planned_date"], each[1][0][1]["order_number"])):
        take, guessed = [], False
        for part, line in sorted(rows, key=lambda row: row[0].name.lower()):
            # What the van has goes to the first job that needs it.
            from_van = min(in_van.get(part.id, ZERO), line["quantity"])
            in_van[part.id] = in_van.get(part.id, ZERO) - from_van
            left = line["quantity"] - from_van
            if left <= 0:
                continue
            shelf = shelves.get(part.default_location_id)
            take.append(f"{_amount(left, part)} {part.name}" + (f" (hylla {shelf})" if shelf else ""))
            guessed = guessed or line["kind"] == "expected"
        if take:
            line = rows[0][1]
            found.append(_suggestion(
                "field", f"pack:{order_id}", f"Ta med till order {line['order_number']} ({day_text(line['planned_date'])})",
                f"{_listed(take)}. " + ("Finns inte i din bil. " if van is not None else "")
                + ("Bygger delvis på vad tidigare jobb använde." if guessed else "Planerat av kontoret."),
                "Öppna jobbet", route("work_order", order_id, actor.role)))
    return found[:PER_KIND]


def _short(needs: dict[uuid.UUID, dict]) -> list[dict]:
    """Parts that will not be enough for the jobs that are coming."""
    short = [(foresight.missing(need), need) for need in needs.values()]
    short = sorted(((lack, need) for lack, need in short if lack > 0),
                   key=lambda each: (each[1]["lines"][0]["planned_date"] is None,
                                     each[1]["lines"][0]["planned_date"] or today(), each[1]["part"].article_number))
    return [
        _suggestion(
            "warehouse", f"short:{need['part'].id}:{number(lack)}", f"{need['part'].name} räcker inte till kommande jobb",
            f"{_amount(need['reserved'] + need['expected'], need['part'])} behövs"
            + (f", varav {_amount(need['expected'], need['part'])} är en gissning från tidigare jobb" if need["expected"] else "")
            + f". {_amount(need['stock'], need['part'])} i lager"
            + (f" och {_amount(need['on_order'], need['part'])} på väg" if need["on_order"] else "")
            + f": {_amount(lack, need['part'])} fattas till order "
            + ", ".join(dict.fromkeys(line["order_number"] for line in need["lines"])) + ".",
            "Till inköp", "/lager/inkop")
        for lack, need in short[:PER_KIND]
    ]


def _run_out(db: Session, actor: WorkshopActor) -> list[dict]:
    return [
        _suggestion(
            "warehouse", f"runs_out:{each['part'].id}",
            f"{each['part'].name} tar slut om cirka {each['days']} {'dag' if each['days'] == 1 else 'dagar'}",
            f"{_amount(each['free'], each['part'])} fria i lager i samma takt som de senaste månaderna. "
            + (f"Leveransen tar {each['lead_time_days']} dagar." if each["lead_time_days"] is not None
               else "Ingen leveranstid är angiven på artikeln."),
            "Visa artikeln", route("part", each["part"].id, actor.role))
        for each in foresight.running_out(db, actor.tenant_id)[:PER_KIND]
    ]


def _plan(actor: WorkshopActor, needs: dict[uuid.UUID, dict]) -> list[dict]:
    """Jobs that will probably need parts nobody has planned."""
    per_order: dict[uuid.UUID, list[tuple[PartDB, dict]]] = defaultdict(list)
    for need in needs.values():
        for line in need["lines"]:
            if line["kind"] == "expected":
                per_order[line["work_order_id"]].append((need["part"], line))
    rows = sorted(per_order.items(), key=lambda each: (each[1][0][1]["planned_date"] is None,
                                                       each[1][0][1]["planned_date"] or today(), each[1][0][1]["order_number"]))
    return [
        _suggestion(
            "office", f"plan:{order_id}", f"Order {parts[0][1]['order_number']} behöver troligen material",
            _listed([f"{_amount(line['quantity'], part)} {part.name}" for part, line in
                     sorted(parts, key=lambda row: row[0].name.lower())])
            + f". Det {parts[0][1]['reason']}. Lägg det på plocklistan om det stämmer.",
            "Öppna ordern", route("work_order", order_id, actor.role))
        for order_id, parts in rows[:PER_KIND]
    ]


def _assign(db: Session, actor: WorkshopActor) -> list[dict]:
    """Who has room for an urgent or due job without a technician, by the
    jobs in the schedule that day. Whoever knows the machine goes first
    when two have as much to do."""
    orders = tools.open_orders(db, actor)
    day = today()
    loose = [o for o in orders if o.assigned_to is None and o.kind == "job"
             and (o.priority in ("urgent", "high") or (o.planned_date is not None and o.planned_date <= day + timedelta(days=1)))]
    if not loose:
        return []
    people = dict(db.execute(select(UserDB.id, UserDB.email).where(
        UserDB.tenant_id == actor.tenant_id, UserDB.is_active.is_(True), UserDB.role == UserRole.TECHNICIAN.value)).all())
    if not people:
        return []
    knows: Counter = Counter()
    for machine_id, user_id in db.execute(select(WorkOrderDB.machine_id, WorkOrderDB.assigned_to).where(
            WorkOrderDB.tenant_id == actor.tenant_id, WorkOrderDB.status.in_(CLOSED_STATUSES),
            WorkOrderDB.assigned_to.in_(people), WorkOrderDB.machine_id.in_({o.machine_id for o in loose if o.machine_id}))):
        knows[machine_id, user_id] += 1
    priority = {"urgent": 0, "high": 1}
    loose.sort(key=lambda o: (priority.get(o.priority, 2), o.planned_date or day, o.order_number))
    found = []
    for order in loose[:PER_KIND]:
        # A job that is late, or urgent without a day, is for today.
        target = max(order.planned_date or day, day)
        load = {user_id: sum(1 for o in orders if o.assigned_to == user_id and o.planned_date is not None
                             and (o.planned_date == target or (target == day and o.planned_date < day)))
                for user_id in people}
        best = min(people, key=lambda each: (load[each], -knows[order.machine_id, each], people[each]))
        times = knows[order.machine_id, best] if order.machine_id else 0
        found.append(_suggestion(
            "office", f"assign:{order.id}:{best}", f"Order {order.order_number} kan gå till {person(people[best])}",
            f"{'Akut order' if order.priority == 'urgent' else 'Ordern'} utan tekniker"
            + (f": {order.description[:60].rstrip('. ')}" if order.description else "")
            + f". {person(people[best])} har {load[best]} jobb i schemat {day_text(target)}"
            + (", minst av alla" if len(people) > 1 and load[best] < min(load[u] for u in people if u != best) else "")
            + (f", och har gjort {times} jobb på maskinen förut" if times else "") + ".",
            "Öppna ordern", route("work_order", order.id, actor.role)))
    return found


def suggestions(db: Session, actor: WorkshopActor) -> list[dict]:
    """The role's suggestions, each with its reason and where to do it.
    `area` is the page it belongs on: field, office or warehouse."""
    needs = foresight.needs(db, actor.tenant_id)
    found = []
    if has_permission(actor.role, Permission.WORK_ON_JOBS):
        found += _pack(db, actor, needs)
    if has_permission(actor.role, Permission.MANAGE_WORK_ORDERS):
        found += _assign(db, actor) + _plan(actor, needs)
    if has_permission(actor.role, Permission.MANAGE_PARTS):
        found += _short(needs) + _run_out(db, actor)
    return found


def suggestions_result(db: Session, actor: WorkshopActor) -> ToolResult:
    """The same suggestions as facts, for a question about what is coming."""
    result = ToolResult("foresight", "Det här är på väg att behövas")
    found = suggestions(db, actor)
    for each in found:
        result.add(f"{each['title']}: {each['detail']}")
    if not found:
        result.add("Inget i planen eller i tidigare jobb pekar på att något behöver förberedas.")
    return result


# ---------------------------------------------------------------------------
# "Finns den här delen, eller ska någon använda den?"
# ---------------------------------------------------------------------------

# Questions that can be about one part's stock and who needs it.
ABOUT_PART = re.compile(
    r"\bfinns\b|\bhar vi\b|\bkvar\b|\bledig|\bfri(a|tt)?\b|använd|\bbehöv|reserv|\bräck|\bsaldo|\bhur m(ånga|ycket)\b|\bvar (är|ligger)\b"
    r"|\bta(r|git)?\b", re.I)
_TOKEN = re.compile(r"[\w][\w./-]*")
# Words of such a question that name no part.
_NO_PART = {foresight.stem(word) for word in (
    "finns vilka vilken vilket någon något några använda används använder behöver behövas behövs beställa beställas "
    "lager lagret lagersaldo saldo artikel artiklar artikeln reservdel reservdelar delen delar order ordrar arbetsorder "
    "jobb jobbet jobben maskin maskinen maskiner idag imorgon vecka veckan snart framöver kommer många mycket ligger "
    "eller annan annars redan ledig lediga reserverad reserverade räcker denna detta grejen saken servicebil bilen "
    "inventeras inventera saknas negativt negativa skulle kunna kunden historik tidigare tekniker teknikern fler "
    "först ska kan kvar just den det har till från med för och att som vad var när hur inte min mitt mina").split()}


def find_parts(db: Session, tenant_id: uuid.UUID, question: str) -> list[PartDB]:
    """The parts a question names, by article number or alias, else by the
    words of the name; the best matches only."""
    tokens = [token.strip(".-/").lower() for token in _TOKEN.findall(question)]
    numbers = {token.upper() for token in tokens if any(char.isdigit() for char in token)}
    options = selectinload(PartDB.balances)
    if numbers:
        named = list(db.scalars(
            select(PartDB).join(PartNumberDB, (PartNumberDB.part_id == PartDB.id) & (PartNumberDB.tenant_id == PartDB.tenant_id))
            .where(PartDB.tenant_id == tenant_id, PartNumberDB.retired_at.is_(None),
                   PartNumberDB.normalized_number.in_(numbers)).options(options).distinct()))
        if named:
            return named
    stems = {foresight.stem(token) for token in tokens if len(token) >= 3} - _NO_PART
    # A short word is too common inside other words; "h7" and "m8x25" are not.
    stems = {each for each in stems if len(each) >= 4 or any(char.isdigit() for char in each)}
    if not stems:
        return []
    hits = list(db.scalars(
        select(PartDB).where(PartDB.tenant_id == tenant_id,
                             or_(*(PartDB.name.icontains(each, autoescape=True) for each in stems)))
        .options(options).order_by(PartDB.article_number).limit(200)))
    if not hits:
        return []
    score = {part.id: sum(each in part.name.lower() for each in stems) for part in hits}
    best = max(score.values())
    return [part for part in hits if score[part.id] == best]


def _verdict(part: PartDB, need: dict | None, free: Decimal) -> str:
    """The answer in one sentence."""
    name = f"{part.name} ({part.article_number})"
    stock = part.stock_quantity
    if stock <= 0:
        return f"Nej, {name} finns inte i lager just nu."
    if need is None:
        return f"Ja, {name} finns: {_amount(stock, part)}, och inget öppet jobb behöver den."
    if free <= 0:
        return f"{name} finns ({_amount(stock, part)}), men allt behövs till andra jobb."
    return f"Ja, {name} finns: {_amount(stock, part)}, varav {_amount(free, part)} är fria."


def part_outlook(db: Session, actor: WorkshopActor, question: str) -> ToolResult | None:
    """Whether the part the question names is there, where, and who is
    about to use it. None when it names no part."""
    if not ABOUT_PART.search(question):
        return None
    parts = find_parts(db, actor.tenant_id, question)
    if not parts:
        return None
    needs = foresight.needs(db, actor.tenant_id)
    emails = _people(db, actor, needs)
    places = {place.id: place for place in db.scalars(select(StockLocationDB).where(
        StockLocationDB.tenant_id == actor.tenant_id,
        StockLocationDB.id.in_({balance.location_id for part in parts for balance in part.balances})))}
    result = ToolResult("part_outlook", "Finns den, och ska någon använda den?")
    for part in parts[:MAX_PARTS_NAMED]:
        need = needs.get(part.id)
        free = part.stock_quantity - (need["reserved"] + need["expected"] if need else ZERO)
        result.add(_verdict(part, need, free), tools.part_source(part))
        where = [f"{places[b.location_id].name if places[b.location_id].kind == 'vehicle' else places[b.location_id].code}: "
                 f"{_amount(b.quantity, part)}"
                 for b in sorted(part.balances, key=lambda b: -b.quantity) if b.quantity != 0 and b.location_id in places]
        if where:
            result.add("Ligger på " + _listed(where) + ".")
        for line in (need["lines"] if need else []):
            who = person(emails[line["assigned_to"]]) if line["assigned_to"] in emails else "ingen tekniker än"
            what = "Reserverat" if line["kind"] == "planned" else "Behövs troligen"
            result.add(
                f"{what}: {_amount(line['quantity'], part)} till order {line['order_number']} ({who}, "
                f"{day_text(line['planned_date'])})" + (f". Det {line['reason']}" if line["reason"] else "") + ".",
                Source("work_order", line["work_order_id"], f"Order {line['order_number']}"))
        if need and need["on_order"]:
            result.add(f"På väg från leverantör: {_amount(need['on_order'], part)}.")
    if len(parts) > MAX_PARTS_NAMED:
        result.add(f"{len(parts) - MAX_PARTS_NAMED} artiklar till matchar. Skriv artikelnumret för ett säkert svar.")
    return result
