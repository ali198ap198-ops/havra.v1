"""The kinds of deviation, and how severe one is.

A kind says what a deviation is called, which group it is counted in, what
can have caused it and what to do. How severe one is follows from points,
and every point is given with its reason, so the page can say why.
"""

import uuid

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal


# In the order the page shows them. Only `billing` needs the permission to
# invoice: it is about what customers pay.
GROUPS = {
    "negative": "Negativa saldon",
    "count": "Pågående inventeringsdifferenser",
    "confirmed": "Bekräftade lageravvikelser",
    "shrinkage": "Misstänkt svinn",
    "low": "Låga lagernivåer",
    "shortage": "Materialbrist",
    "billing": "Missad debitering",
    "expired": "Utgångna produkter",
    "articles": "Artikelnummer och priser",
    "usage": "Ovanlig förbrukning",
    "slow": "Inkuranta artiklar",
    "erp": "Skillnad mot affärssystemet",
    "other": "Övrigt",
}


@dataclass(frozen=True)
class Kind:
    title: str
    group: str
    # Points before anything is known about the case (see score).
    base: int
    causes: tuple[str, ...]
    action: str
    # Already dealt with by a person: shown, never something to do.
    settled: bool = False


KINDS: dict[str, Kind] = {
    "negative_stock": Kind(
        "Negativt lagersaldo", "negative", 2,
        ("Uttag registrerades innan leveransen lades in.", "Saldot var fel från början.", "Uttaget gjordes på fel artikel."),
        "Räkna artikeln på platsen och rätta saldot.",
    ),
    "missed_transfer": Kind(
        "Missad lageröverföring", "negative", 2,
        ("Bilen lastades utan att överföringen registrerades.", "Uttaget registrerades på bilen men togs från lagret."),
        "Kontrollera om bilen har lastats och registrera överföringen, eller räkna artikeln i bilen.",
    ),
    "wrong_location": Kind(
        "Fel lagerplats", "negative", 2,
        ("Uttaget registrerades på fel plats.", "Artikeln har flyttats utan att det registrerades."),
        "Kontrollera var artikeln ligger och registrera en överföring.",
    ),
    "count_difference": Kind(
        "Lagersaldodifferens", "count", 2,
        ("Uttag som inte registrerats.", "Felräkning.", "Leverans som inte registrerats.", "Artikeln ligger på en annan plats."),
        "Granska räkningen och godkänn, avvisa eller begär omräkning.",
    ),
    "unknown_article": Kind(
        "Okänt artikelnummer vid inventering", "count", 2,
        ("Artikeln finns inte i registret.", "Numret är ersatt av ett nytt.", "Etiketten är fel."),
        "Koppla fyndet till rätt artikel, eller lägg upp artikeln.",
    ),
    "confirmed_difference": Kind(
        "Rättat lagersaldo", "confirmed", 0,
        ("Skillnaden är godkänd i en inventering eller avstämning.",),
        "Inget behöver göras. Se över rutinen om samma artikel återkommer.", settled=True,
    ),
    "recurring_count_error": Kind(
        "Återkommande inventeringsfel", "confirmed", 2,
        ("Uttag registreras inte.", "Artikeln räknas i fel enhet.", "Artikeln förvaras på flera platser."),
        "Gå igenom hur artikeln tas ut och var den förvaras.",
    ),
    "shrinkage": Kind(
        "Misstänkt svinn", "shrinkage", 1,
        ("Uttag som inte registrerats.", "Artikeln är skadad eller kasserad.", "Stöld."),
        "Jämför med de senaste uttagen och ordrarna där artikeln brukar användas.",
    ),
    "below_min": Kind(
        "Under miniminivå", "low", 1,
        ("Förbrukningen har ökat.", "Ingen beställning är lagd.", "Miniminivån är för hög."),
        "Beställ artikeln, eller ändra miniminivån.",
    ),
    "planned_shortage": Kind(
        "Materialbrist inför kommande jobb", "shortage", 3,
        ("Materialet är planerat men inte beställt.", "Flera jobb behöver samma artikel."),
        "Beställ hem materialet eller flytta jobbet.",
    ),
    "withdrawal_shortfall": Kind(
        "Uttag utan täckning i lagret", "shortage", 2,
        ("Artikeln fanns på platsen men inte i systemet.", "Uttaget registrerades på fel plats eller artikel."),
        "Räkna artikeln på platsen och rätta saldot.",
    ),
    "missing_material": Kind(
        "Möjlig saknad materialrad", "billing", 3,
        ("Materialet togs utan att registreras.", "Uttaget registrerades på en annan order.", "Materialet användes inte."),
        "Fråga teknikern och lägg till materialet, eller välj varför det inte ska med.",
    ),
    "note_conflict": Kind(
        "Anteckning och materialrad skiljer sig", "billing", 2,
        ("Fel mängd registrerades.", "Fel mängd skrevs i texten."),
        "Jämför texten med materialraden och rätta det som är fel.",
    ),
    "hours_conflict": Kind(
        "Tid och fakturaunderlag skiljer sig", "billing", 2,
        ("De debiterade timmarna har ändrats.", "Klockan glömdes på eller startades för sent."),
        "Kontrollera arbetspassen och de debiterade timmarna.",
    ),
    "unbilled_material": Kind(
        "Material utan pris", "billing", 2,
        ("Artikeln saknar försäljningspris.",),
        "Ange ett försäljningspris på artikeln eller på ordern.",
    ),
    "duplicate_withdrawal": Kind(
        "Möjlig dubblettregistrering", "billing", 2,
        ("Uttaget registrerades två gånger.", "Artikeln togs två gånger på riktigt."),
        "Fråga teknikern och lämna tillbaka det som inte användes.",
    ),
    "order_without_material": Kind(
        "Arbetsorder utan material", "billing", 2,
        ("Delar togs utan att registreras.", "Jobbet krävde inget material."),
        "Fråga teknikern om något material användes.",
    ),
    "expired_batch": Kind(
        "Utgången batch", "expired", 3,
        ("Äldre batcher har inte använts först.",),
        "Ta batchen ur lagret och skriv av den i en inventering.",
    ),
    "expiring_batch": Kind(
        "Batch som snart går ut", "expired", 1,
        ("Äldre batcher har inte använts först.",),
        "Använd batchen först.",
    ),
    "purchase_price_deviation": Kind(
        "Avvikande inköpspris", "articles", 1,
        ("Leverantören har ändrat priset.", "Priset i registret är gammalt.", "Fel pris skrevs på beställningen."),
        "Kontrollera priset och uppdatera artikeln. Se över försäljningspriset.",
    ),
    "sales_price_deviation": Kind(
        "Säljs under inköpspris", "articles", 2,
        ("Försäljningspriset har inte följt med inköpspriset.", "Priset skrevs i fel enhet."),
        "Kontrollera försäljningspriset.",
    ),
    "high_usage": Kind(
        "Ovanligt stort uttag", "usage", 1,
        ("Fler jobb än vanligt.", "Fel mängd registrerades vid ett uttag."),
        "Kontrollera de senaste uttagen.",
    ),
    "internal_withdrawal": Kind(
        "Materialuttag utan arbetsorder", "usage", -1,
        ("Förbrukningsmaterial i verkstaden.", "Uttaget skulle ha gjorts på en kundorder."),
        "Kontrollera att uttagen inte hör till en kundorder.",
    ),
    "slow_stock": Kind(
        "Inkurant artikel", "slow", 0,
        ("Artikeln används inte längre.", "Den är ersatt av en annan artikel."),
        "Sälj, returnera eller skriv av artikeln.",
    ),
    "erp_difference": Kind(
        "Skiljer sig från affärssystemet", "erp", 1,
        ("Händelser är registrerade bara i det ena systemet.", "Saldofilen är äldre än de senaste uttagen."),
        "Räkna artikeln och rätta det system som är fel.",
    ),
    # Only reported by people.
    "wrong_article_number": Kind(
        "Felaktigt artikelnummer", "articles", 2, ("Numret är fel i registret eller på etiketten.",),
        "Rätta artikelnumret.",
    ),
    "replaced_article_number": Kind(
        "Ersatt artikelnummer", "articles", 1, ("Leverantören har bytt nummer.",),
        "Lägg till det nya numret på artikeln.",
    ),
    "other": Kind("Annan avvikelse", "other", 1, (), "Utred och kommentera."),
}

BILLING_KINDS = tuple(name for name, kind in KINDS.items() if kind.group == "billing")
# Their descriptions hold prices.
PRICE_KINDS = ("purchase_price_deviation", "sales_price_deviation")
# About the count of a blind stock count: only for whoever approves it.
BLIND_KEY = "blind_count_line:"


@dataclass
class Finding:
    """One thing that does not add up, as found now."""

    kind: str
    # What it is about; the same every time it is found.
    key: str
    # The article and the numbers, in one sentence. No amounts, except for
    # PRICE_KINDS: the money is in `amount`.
    description: str
    # A settled one opens again when this has changed.
    signature: str = ""
    title: str | None = None
    part_id: uuid.UUID | None = None
    work_order_id: uuid.UUID | None = None
    machine_id: uuid.UUID | None = None
    location_id: uuid.UUID | None = None
    quantity: Decimal | None = None
    amount: Decimal | None = None
    amount_basis: str | None = None
    confidence: str | None = None
    sources: list[dict] = field(default_factory=list)
    # In place of the kind's own.
    action: str | None = None
    # Points of this case only, each with its reason.
    points: list[tuple[int, str]] = field(default_factory=list)


def source(kind: str, object_id, label: str) -> dict:
    return {"kind": kind, "id": str(object_id) if object_id is not None else None, "label": label}


AMOUNTS = ((Decimal("5000"), 3, "Stort ekonomiskt värde"), (Decimal("1000"), 2, "Betydande ekonomiskt värde"),
           (Decimal("200"), 1, "Visst ekonomiskt värde"))
OLD = timedelta(days=14)


def score(found: Finding, detected_at: datetime, occurrences: int, at: datetime) -> tuple[str, list[str]]:
    """How severe it is, and why in words."""
    kind = KINDS[found.kind]
    if kind.settled:
        return "info", ["Redan godkänd av en person"]
    total, reasons = kind.base, []
    if kind.base >= 3:
        reasons.append("Typen av avvikelse prioriteras högt")
    if found.amount is not None:
        for limit, points, text in AMOUNTS:
            if abs(found.amount) >= limit:
                total += points
                reasons.append(text)
                break
    for points, text in found.points:
        total += points
        reasons.append(text)
    if occurrences > 1:
        total += 1
        reasons.append(f"Har återkommit, {occurrences} gånger totalt")
    if at - detected_at >= OLD:
        total += 1
        reasons.append(f"Har funnits i {(at - detected_at).days} dagar")
    if found.confidence == "low":
        total -= 1
        reasons.append("Underlaget är osäkert")
    severity = ("critical" if total >= 6 else "high" if total >= 4 else "medium" if total >= 2
                else "low" if total >= 1 else "info")
    return severity, reasons or ["Inget som gör den mer brådskande"]
