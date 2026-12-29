"""What may be missing on an order before it is invoiced.

What the technician wrote, what was planned, what the service template
expects and what earlier jobs used are compared with the material booked
on the order. The answer is a suggestion with its sources; nothing is
charged or booked by it. A person adds the material or says why it is not
to be there (service.py).
"""

import re
import uuid

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.workshop import billing, foresight
from app.workshop.common import CLOSED_STATUSES, INTERNAL_ORDER_NUMBERS
from app.workshop.deviations import notes
from app.workshop.deviations.kinds import Finding, source
from app.workshop.field_service import _net_quantities_per_order
from app.workshop.models import (
    MachineDB,
    PartDB,
    PartWithdrawalDB,
    ServiceTemplateDB,
    WorkOrderBackorderDB,
    WorkOrderDB,
    WorkOrderPartPriceDB,
    WorkOrderPlannedPartDB,
)


ZERO = Decimal("0")

# Many hours with no parts usually means parts were taken but not booked.
MANY_HOURS = Decimal("3")
# Billed hours this much under the clock are flagged.
HOURS_SHORTFALL = Decimal("0.75")
# Billed hours this many above the clock are probably a slip of the keyboard.
HOURS_ABOVE_CLOCK = Decimal("8")
# The same withdrawal again this soon was probably pressed twice.
TWICE = timedelta(minutes=5)
# Earlier jobs on machines of the same model that are looked at.
EARLIER_JOBS = 30
# At most this many articles are suggested for one word.
CANDIDATES = 3

FLUID_UNITS = ("l", "dl", "kg")
FLUID_ROOTS = tuple(notes.root(word) for word in ("olja", "vätska", "glykol", "fett"))

BILLING_TEXT = {"fixed_price": "ingår i ett fast pris", "agreement": "ingår i ett serviceavtal"}


def number(value: Decimal) -> str:
    return f"{Decimal(value).normalize():f}".replace(".", ",")


@dataclass
class _Known:
    """What is known about one order, read for many orders at once."""

    order: WorkOrderDB
    # Part id -> how much is on it.
    booked: dict[uuid.UUID, Decimal]
    planned: dict[uuid.UUID, Decimal]
    # On order for this job; it is not missing, it has not come.
    waiting: set[uuid.UUID]
    template: ServiceTemplateDB | None
    kit: dict | None
    # Part id -> how much the latest such job took, its number, and whether
    # that was the same machine.
    history: dict[uuid.UUID, tuple[Decimal, str, uuid.UUID, bool]] = field(default_factory=dict)


def _facts(db: Session, tenant_id: uuid.UUID, orders: list[WorkOrderDB]) -> list[_Known]:
    ids = [order.id for order in orders]
    net = _net_quantities_per_order(db, tenant_id, ids)
    planned: dict[uuid.UUID, dict[uuid.UUID, Decimal]] = defaultdict(dict)
    for order_id, part_id, quantity in db.execute(
        select(WorkOrderPlannedPartDB.work_order_id, WorkOrderPlannedPartDB.part_id, WorkOrderPlannedPartDB.quantity)
        .where(WorkOrderPlannedPartDB.tenant_id == tenant_id, WorkOrderPlannedPartDB.work_order_id.in_(ids))
    ):
        planned[order_id][part_id] = quantity
    waiting: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for order_id, part_id in db.execute(
        select(WorkOrderBackorderDB.work_order_id, WorkOrderBackorderDB.part_id)
        .where(WorkOrderBackorderDB.tenant_id == tenant_id, WorkOrderBackorderDB.work_order_id.in_(ids),
               WorkOrderBackorderDB.cancelled_at.is_(None),
               WorkOrderBackorderDB.quantity > WorkOrderBackorderDB.received_quantity)
    ):
        waiting[order_id].add(part_id)
    template_ids = {order.template_id for order in orders if order.template_id}
    templates = {template.id: template for template in db.scalars(
        select(ServiceTemplateDB).where(ServiceTemplateDB.tenant_id == tenant_id, ServiceTemplateDB.id.in_(template_ids))
    )} if template_ids else {}
    kits = foresight.kits(db, tenant_id, orders)
    known = [_Known(order, {part_id: quantity for part_id, quantity in net[order.id].items() if quantity > 0},
                    planned[order.id], waiting[order.id], templates.get(order.template_id), kits.get(order.id))
             for order in orders]
    _add_history(db, tenant_id, known)
    return known


def _add_history(db: Session, tenant_id: uuid.UUID, known: list[_Known]) -> None:
    """How much of each part the latest job on the same machine took, else
    the latest on another machine of the model."""
    machine_ids = {each.order.machine_id for each in known if each.order.machine_id}
    if not machine_ids:
        return
    models = dict(db.execute(select(MachineDB.id, func.lower(MachineDB.model)).where(
        MachineDB.tenant_id == tenant_id, MachineDB.id.in_(machine_ids))).all())
    earlier: dict[str, list[WorkOrderDB]] = defaultdict(list)
    for order, model in db.execute(
        select(WorkOrderDB, func.lower(MachineDB.model))
        .join(MachineDB, (MachineDB.id == WorkOrderDB.machine_id) & (MachineDB.tenant_id == WorkOrderDB.tenant_id))
        .where(WorkOrderDB.tenant_id == tenant_id, WorkOrderDB.status.in_(CLOSED_STATUSES),
               func.lower(MachineDB.model).in_(set(models.values())))
        .order_by(WorkOrderDB.completed_at.desc().nulls_last(), WorkOrderDB.order_number.desc())
    ):
        earlier[model].append(order)
    chosen = {}
    for each in known:
        if each.order.machine_id not in models:
            continue
        jobs = [job for job in earlier[models[each.order.machine_id]] if job.id != each.order.id
                and foresight.is_before(job, each.order)]
        jobs.sort(key=lambda job, machine=each.order.machine_id: job.machine_id != machine)
        chosen[each.order.id] = jobs[:EARLIER_JOBS]
    used = _net_quantities_per_order(db, tenant_id, list({job.id for jobs in chosen.values() for job in jobs}))
    for each in known:
        for job in chosen.get(each.order.id, ()):
            for part_id, quantity in used[job.id].items():
                if quantity > 0:
                    each.history.setdefault(
                        part_id, (quantity, job.order_number, job.id, job.machine_id == each.order.machine_id))


def _articles(db: Session, tenant_id: uuid.UUID, texts: list[str]) -> list[PartDB]:
    """The company's articles whose names have some word of the notes in
    them, so that a register of 50,000 articles is not read each time."""
    words = {notes.root(word) for text in texts for word in re.findall(r"[a-zåäöéü]+", text.lower()) if len(word) >= 4}
    # "Motorolja" may be the article "Olja 10W-40".
    words |= {short for word in list(words) for short in map(notes.root, notes.CONSUMABLES) if word.endswith(short)}
    words = {word for word in words if len(word) >= 3}
    if not words:
        return []
    return list(db.scalars(
        select(PartDB).where(PartDB.tenant_id == tenant_id, PartDB.name.op("~*")("|".join(sorted(words))))
        .order_by(PartDB.article_number).options(selectinload(PartDB.balances))
    ))


def _fit(mention: notes.Mention, part: PartDB) -> int:
    """How well the word in the note fits the article."""
    return max((notes.matches(mention.root, each) for each in notes.name_roots(part.name)), default=0)


def _alike(one: PartDB, other: PartDB) -> bool:
    """Two articles for the same purpose: another brand of oil filter."""
    return bool(notes.name_roots(one.name) & notes.name_roots(other.name))


def _suggested_quantity(known: _Known, part: PartDB, mention: notes.Mention | None) -> tuple[Decimal | None, dict | None]:
    """How much is probably missing, and where that comes from. None when
    nothing says; it is never guessed."""
    if mention and mention.quantity and (mention.unit or "st") == part.unit:
        return mention.quantity, None
    if part.id in known.planned:
        return known.planned[part.id], None
    if known.template:
        for row in known.template.parts:
            if row.part_id == part.id:
                return row.quantity, None
    if part.id in known.history:
        quantity, order_number, order_id, same = known.history[part.id]
        where = "samma maskin" if same else "samma modell"
        return quantity, source("work_order", order_id,
                                f"Order {order_number}, {where}: {number(quantity)} {part.unit}")
    return None, None


def missing(db: Session, tenant_id: uuid.UUID, orders: list[WorkOrderDB],
            texts: dict[uuid.UUID, str] | None = None) -> dict[uuid.UUID, list[Finding]]:
    """Order id -> material that seems to be missing on it, and notes that
    say another amount than what is booked. `texts`: what the technician
    has written but not sent yet, in place of the order's own text."""
    if not orders:
        return {}
    texts = {order.id: (texts or {}).get(order.id, order.work_text) or "" for order in orders}
    known = _facts(db, tenant_id, orders)
    articles = _articles(db, tenant_id, list(texts.values()))
    wanted = {part_id for each in known for part_id in (*each.booked, *each.planned, *each.waiting,
                                                        *(each.kit["quantities"] if each.kit else ()),
                                                        *(row.part_id for row in (each.template.parts if each.template else ())))}
    parts = {part.id: part for part in articles}
    rest = wanted - set(parts)
    if rest:
        parts.update({part.id: part for part in db.scalars(
            select(PartDB).where(PartDB.tenant_id == tenant_id, PartDB.id.in_(rest)).options(selectinload(PartDB.balances)))})
    vocabulary = notes.Vocabulary(part.name for part in parts.values())
    return {each.order.id: _missing_on(each, texts[each.order.id], parts, articles, vocabulary) for each in known}


def _missing_on(known: _Known, text: str, parts: dict[uuid.UUID, PartDB], articles: list[PartDB],
                vocabulary: notes.Vocabulary) -> list[Finding]:
    order = known.order
    here = {part_id: parts[part_id] for part_id in known.booked}
    coming = [parts[part_id] for part_id in known.waiting]
    # Rows of the template, and the articles that may be used instead.
    template_rows = {row.id: row for row in (known.template.parts if known.template else ())}
    expected = {row.part_id: row for row in template_rows.values() if row.replaces_id is None}
    instead = defaultdict(list)
    for row in template_rows.values():
        if row.replaces_id is not None and row.replaces_id in template_rows:
            instead[template_rows[row.replaces_id].part_id].append(row.part_id)
    included = BILLING_TEXT.get(known.template.billing) if known.template else None
    template_parts = {row.part_id for row in template_rows.values()}

    found: list[Finding] = []
    handled: set[uuid.UUID] = set()
    # A fluid on the order whose name does not say which ("Rimula R4
    # 15W-40"): it may be the oil the note means.
    unnamed_fluid = any(part.unit in FLUID_UNITS and not notes.is_consumable(part.name) for part in here.values())

    def add(part: PartDB | None, mention: notes.Mention | None, candidates: list[PartDB], sources: list[dict],
            confidence: str, says: str, points: list[tuple[int, str]]) -> None:
        quantity, from_job = (mention.quantity if mention else None), None
        if part is not None:
            quantity, from_job = _suggested_quantity(known, part, mention)
            handled.add(part.id)
        what = mention.word if mention else part.name
        free = included if part is not None and part.id in template_parts else None
        sentence = f"Möjlig saknad materialrad. {what[:1].upper()}{what[1:]} {says} men saknas bland registrerade artiklar."
        if part is not None and mention:
            sentence += f" Trolig artikel: {part.article_number} {part.name}."
        if part is not None and quantity is None:
            sentence += " Mängden framgår inte av underlaget."
        if free:
            sentence += f" Materialet {free} och debiteras inte extra."
        found.append(Finding(
            "missing_material",
            f"missing_material:{order.id}:{mention.root[:60] if mention else part.id}", sentence,
            title=f"Möjlig saknad materialrad: {what}"[:250], part_id=part.id if part else None,
            work_order_id=order.id, machine_id=order.machine_id, quantity=quantity,
            amount=billing.money(quantity * part.unit_price) if part and quantity and not free else None,
            amount_basis="sales" if part and quantity and not free else None, confidence=confidence,
            sources=[*sources, *([from_job] if from_job else []),
                     *(source("part", each.id, f"{each.article_number} {each.name}")
                       for each in ([part] if part else candidates))],
            action="Registrera uttaget så att lagret stämmer. Kunden debiteras inte extra." if free else None,
            points=points,
        ))

    for mention in notes.read(text, vocabulary):
        quote = source("note", order.id, f"Texten: \"{mention.quote[:200]}\"")
        same = [part for part in here.values() if _fit(mention, part)]
        if same:
            handled.update(part.id for part in same)
            _compare_amounts(known, mention, same, quote, found)
            continue
        if any(_fit(mention, part) for part in coming):
            continue
        best = max((_fit(mention, part) for part in articles), default=0)
        fitting = [part for part in articles if best and _fit(mention, part) == best]
        # The one that was expected here, else the one this machine had last.
        likely = [part for part in fitting if part.id in known.planned or part.id in template_parts]
        by_history = [part for part in fitting if part.id in known.history]
        by_history.sort(key=lambda part: not known.history[part.id][3])
        part = (likely or by_history or (fitting if len(fitting) == 1 else [None]))[0]
        confidence = "high" if part is not None and (likely or best == 3) else "medium"
        if unnamed_fluid and any(mention.root.endswith(each) for each in FLUID_ROOTS):
            confidence = "low"
        add(part, mention, fitting[:CANDIDATES], [quote], confidence, "nämns i arbetsbeskrivningen", [])

    def covered(part: PartDB) -> bool:
        return (part.id in here or part.id in handled or part.id in known.waiting
                or any(each in here for each in instead[part.id])
                or any(_alike(part, other) for other in here.values()))

    for part_id in known.planned:
        part = parts[part_id]
        if not covered(part):
            add(part, None, [], [source("work_order", order.id, f"Planerat: {number(known.planned[part_id])} {part.unit}")],
                "medium", "var planerat på ordern", [])
    for part_id in expected:
        part = parts[part_id]
        if not covered(part):
            add(part, None, [], [source("template", known.template.id, f"Servicemall: {known.template.name}")],
                "medium", f"ingår i servicemallen {known.template.name}", [(-1, "Texten nämner det inte")])
    # A chosen template knows better than earlier jobs.
    if known.kit and known.template is None:
        kit = known.kit
        service = kit["similar_jobs"] is None and kit["same_machine"]
        for part_id in kit["quantities"]:
            part = parts[part_id]
            if not covered(part):
                add(part, None, [], [], "medium" if service else "low",
                    f"användes {'vid förra servicen' if kit['similar_jobs'] is None else 'på liknande jobb'}, "
                    f"order {kit['order'].order_number},", [(-2, "Bygger bara på tidigare jobb")])
    return found


def _compare_amounts(known: _Known, mention: notes.Mention, same: list[PartDB], quote: dict,
                     found: list[Finding]) -> None:
    """The note says 4 litres and the order has 3."""
    if mention.quantity is None or len(same) != 1:
        return
    part, order = same[0], known.order
    booked = known.booked[part.id]
    if (mention.unit or "st") != part.unit or booked == mention.quantity:
        return
    diff = mention.quantity - booked
    found.append(Finding(
        "note_conflict", f"note_conflict:{order.id}:{part.id}",
        f"Texten säger {number(mention.quantity)} {part.unit} {mention.word} men {number(booked)} {part.unit} "
        f"{part.name} är registrerat.",
        signature=f"{number(mention.quantity)}/{number(booked)}", part_id=part.id, work_order_id=order.id,
        machine_id=order.machine_id, quantity=diff, amount=billing.money(abs(diff) * part.unit_price),
        amount_basis="sales", confidence="medium",
        sources=[quote, source("part", part.id, f"{part.article_number} {part.name}")],
    ))


def only_history(found: Finding) -> bool:
    """Nothing but earlier jobs says that the material was used."""
    return all(each["kind"] in ("work_order", "part") and not each["label"].startswith("Planerat")
               for each in found.sources)


def needs_confirming(found: Finding) -> bool:
    """Whether the office has to look at it before it approves the order:
    the technician's own words or the office's plan say so. What only a
    template or earlier jobs suggest is shown, not asked."""
    if found.kind == "note_conflict":
        return True
    return (found.kind == "missing_material" and found.confidence in ("high", "medium")
            and any(each["kind"] == "note" or each["label"].startswith("Planerat") for each in found.sources))


# -------------------------
# The rest of the order
# -------------------------

def hours_differ(hours: Decimal, clock: Decimal) -> str | None:
    """"below" or "above" when the hours to bill are far from the clock."""
    if clock >= 1 and hours < clock * HOURS_SHORTFALL:
        return "below"
    return "above" if hours - clock > HOURS_ABOVE_CLOCK else None


def detect(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID | None = None) -> list[Finding]:
    """Everything that may make an invoice wrong, on the orders that are
    done and not invoiced, or on one of them."""
    query = select(WorkOrderDB).where(WorkOrderDB.tenant_id == tenant_id, WorkOrderDB.status == "completed",
                                      WorkOrderDB.order_number.not_in(INTERNAL_ORDER_NUMBERS))
    if work_order_id is not None:
        query = query.where(WorkOrderDB.id == work_order_id)
    orders = list(db.scalars(query.order_by(WorkOrderDB.order_number)))
    if not orders:
        return []
    found = [each for listed in missing(db, tenant_id, orders).values() for each in listed]
    with_gaps = {each.work_order_id for each in found if each.kind == "missing_material"}
    ids = [order.id for order in orders]
    net = _net_quantities_per_order(db, tenant_id, ids)
    parts = {part.id: part for part in db.scalars(select(PartDB).where(
        PartDB.tenant_id == tenant_id, PartDB.id.in_({part_id for each in net.values() for part_id in each})))}
    templates = {template.id: template for template in db.scalars(select(ServiceTemplateDB).where(
        ServiceTemplateDB.tenant_id == tenant_id, ServiceTemplateDB.id.in_({order.template_id for order in orders})))}
    own_prices = set(db.execute(select(WorkOrderPartPriceDB.work_order_id, WorkOrderPartPriceDB.part_id).where(
        WorkOrderPartPriceDB.tenant_id == tenant_id, WorkOrderPartPriceDB.work_order_id.in_(ids))).all())
    prices = billing.company_prices(db, tenant_id)
    for order in orders:
        where = source("work_order", order.id, f"Order {order.order_number}")
        booked = {part_id: quantity for part_id, quantity in net[order.id].items() if quantity > 0}
        hours = Decimal(order.billed_hours or 0)
        clock = Decimal(order.worked_seconds) / 3600
        differ = hours_differ(hours, clock) if order.billed_hours is not None and order.worked_seconds else None
        if differ:
            _, customer = billing.machine_and_customer(db, tenant_id, order)
            rate, _ = billing.order_rate(order, customer, prices)
            clocked = clock.quantize(Decimal("0.1"))
            found.append(Finding(
                "hours_conflict", f"hours:{order.id}",
                f"Klockan visar {number(clocked)} h men {number(hours)} h ska debiteras på order {order.order_number}.",
                signature=f"{number(hours)}/{number(clocked)}", work_order_id=order.id, machine_id=order.machine_id,
                quantity=(hours - clocked), amount=billing.money(abs(clocked - hours) * rate), amount_basis="sales",
                confidence="high", sources=[where],
            ))
        if hours >= MANY_HOURS and not booked and order.id not in with_gaps:
            found.append(Finding(
                "order_without_material", f"no_material:{order.id}",
                f"Order {order.order_number} har {number(hours)} h arbete men inget material.",
                work_order_id=order.id, machine_id=order.machine_id, confidence="low", sources=[where],
            ))
        template = templates.get(order.template_id)
        included = {row.part_id for row in template.parts} if template and template.billing != "normal" else set()
        for part_id, quantity in booked.items():
            part = parts[part_id]
            if part_id not in included and part.unit_price == 0 and (order.id, part_id) not in own_prices:
                found.append(Finding(
                    "unbilled_material", f"unbilled:{order.id}:{part_id}",
                    f"{number(quantity)} {part.unit} {part.article_number} {part.name} på order {order.order_number} "
                    "har inget försäljningspris och debiteras inte.",
                    signature=number(quantity), part_id=part_id, work_order_id=order.id, machine_id=order.machine_id,
                    quantity=quantity, amount=billing.money(quantity * part.purchase_price) if part.purchase_price else None,
                    amount_basis="purchase" if part.purchase_price else None, confidence="high",
                    sources=[where, source("part", part.id, f"{part.article_number} {part.name}")],
                ))
    numbers = {order.id: order for order in orders}
    taken: dict[tuple, list] = defaultdict(list)
    for row in db.execute(
        select(PartWithdrawalDB.work_order_id, PartWithdrawalDB.part_id, PartWithdrawalDB.user_id,
               PartWithdrawalDB.quantity, PartWithdrawalDB.created_at)
        .where(PartWithdrawalDB.tenant_id == tenant_id, PartWithdrawalDB.work_order_id.in_(ids))
        .order_by(PartWithdrawalDB.created_at)
    ):
        taken[row[:4]].append(row.created_at)
    for (order_id, part_id, _, quantity), times in taken.items():
        again = sum(1 for before, after in zip(times, times[1:], strict=False) if after - before <= TWICE)
        # What was given back is already dealt with.
        if not again or net[order_id][part_id] < quantity * 2:
            continue
        order, part = numbers[order_id], parts[part_id]
        found.append(Finding(
            "duplicate_withdrawal", f"duplicate:{order_id}:{part_id}",
            f"{number(quantity)} {part.unit} {part.article_number} {part.name} registrerades {again + 1} gånger inom "
            f"fem minuter på order {order.order_number}.",
            signature=str(again + 1), part_id=part_id, work_order_id=order_id, machine_id=order.machine_id,
            quantity=quantity * again, amount=billing.money(quantity * again * part.unit_price), amount_basis="sales",
            confidence="medium", sources=[source("work_order", order_id, f"Order {order.order_number}"),
                                          source("part", part.id, f"{part.article_number} {part.name}")],
        ))
    unique = {each.key: each for each in found}
    return list(unique.values())
