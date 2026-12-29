"""Lägg upp lagret: a company's own lists read into Fältkoll in one go.

Parts (with opening balances), customers and machines from whatever file
the company has: an Excel workbook (.xlsx) or a CSV file with any common
delimiter and encoding, from Winbas, Pyramid or a list of its own. Nothing
is stored between the steps:

1. read: the file's columns, a few rows and a suggested column per field,
   from the names Swedish workshop systems commonly use.
2. check: what saving would do with the chosen columns (new, changed,
   unchanged, errors), without saving.
3. save: the same, saved. One bad row and nothing is saved.

Empty cells never clear a value. Opening balances are set only for new
articles, at their location in the file or else the main store; an article
that already exists keeps its balance (a stock count changes it). Machines
are linked to their owner by customer number or name, and an owner that
does not exist yet is created; so are suppliers and shelves.

Rows can be corrected or left out by the user, each one by name: nothing
is left out by the app itself. Every save is kept as a run
(setup_runs.py), with the stock before and after, and can be undone.
"""

import csv
import io
import re
import unicodedata
import uuid
import zipfile

from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from datetime import date, datetime

from fastapi import HTTPException, status
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.audit.service import AuditAction, record
from app.workshop import duplicates, ledger, setup_runs, supplier_prices
from app.workshop.barcodes import barcode_problem
from app.workshop.common import CONCURRENCY_SQLSTATES, claim_all_codes, conflict, now, sqlstate
from app.workshop.integration.fields import Field
from app.workshop.integration.files import Problem
from app.workshop.integration.service import (
    _ARTICLE_NUMBER,
    _apply_parts,
    _keys,
    _logged,
    _plan_parts,
)
from app.workshop.integration.settings import default_config
from app.workshop.integration.values import ValueProblem, read
from app.workshop.locations_service import ensure_default_location
from app.workshop.models import (
    CustomerDB,
    MachineDB,
    PartBarcodeDB,
    PartDB,
    PartNumberDB,
    StockLocationDB,
    SupplierDB,
)
from app.workshop.schemas import LocationCode
from app.workshop.setup_runs import plain_value


# A whole company's list in one file, larger than the ERP import's files
# (integration/files.py). The web server lets as much through for these
# addresses (deploy/Caddyfile).
MAX_FILE_BYTES = 50 * 1024 * 1024
# The app fetches every article at once (GET /workshop/parts): many more
# than this and the stock pages take tens of seconds to open. A statement
# also takes at most 65,535 parameters, one per article number.
MAX_ROWS = 50_000
MAX_COLUMNS = 100
# An .xlsx file is a zip: refuse one that unpacks to more than this.
MAX_UNPACKED_BYTES = 250 * 1024 * 1024
SAMPLE_ROWS = 5
# Problems and examples returned; the counts cover them all.
MAX_PROBLEMS = 50
MAX_EXAMPLES = 25
MAX_WARNINGS = 50
# A price that changes this much is pointed out: a missing decimal comma.
PRICE_JUMP = 5

ENTITIES = ("parts", "customers", "machines")
# Never guessed from a file's columns: they look like a list of articles.
ALL_ENTITIES = (*ENTITIES, "prices")

FILE_TOO_LARGE = "The file is larger than 50 MB"
UNPACKED_TOO_LARGE = "The workbook is too large to read; save the sheet as CSV"
OLD_EXCEL = "Old Excel files (.xls) cannot be read; save the file as .xlsx or CSV"
UNREADABLE = "The file is neither an Excel workbook (.xlsx) nor a text file with columns"
NO_COLUMNS = "The file has no row with column names"
UNKNOWN_COLUMN = "The column {column!r} is not in the file"
COLUMN_TWICE = "The column {column!r} is chosen for two fields"
UNKNOWN_FIELD = "Unknown field {field!r}"
MISSING_FIELD = "Choose a column for {field!r}"
MISSING_ONE_OF = "Choose a column for one of {fields}"
UNKNOWN_CORRECTION = "A correction names a row or a column that is not in the file"
ALREADY_IMPORTED = "The file has already been imported; confirm that it should be imported again"
NO_SUPPLIER = "Choose the supplier whose price file it is"
CHANGED_DURING_IMPORT = "The data changed during the import; nothing was saved. Try again"


# -------------------------
# Fields
# -------------------------

@dataclass(frozen=True)
class SetupField:
    field: Field
    # Header names that suggest the field, compared without case, spaces,
    # punctuation or Swedish letters (Benämning = benamning), best first.
    names: tuple[str, ...]
    required: bool = False


def _f(name, kind="text", max_length=None, names=(), required=False) -> SetupField:
    return SetupField(Field(name, kind, max_length), tuple(names), required)


# The names come from the systems' own column titles where they are
# published (Winbas help: Produktnummer/Nummer, Benämning, Lagersaldo,
# Lagerplacering, Beställningspunkt, Max lagerantal, Inpris, Pris 1;
# Pyramid: Artikelkod, Benämning, Varugrupp, Kalkylpris, Pris exkl,
# Saldo, Momskod) and from lists people keep themselves, best first.
PART_FIELDS = (
    _f("article_number", max_length=100, required=True, names=(
        "artikelnr", "artikelnummer", "artnr", "artikelkod", "produktnummer", "produktnr", "prodnr",
        "artikelid", "artikel", "art", "reservdelsnr", "reservdelsnummer", "detaljnr", "detaljnummer",
        "varunr", "varunummer", "itemno", "itemnumber", "partno", "partnumber", "articlenumber", "sku",
        "nummer", "nr", "kod", "id")),
    _f("name", max_length=255, names=(
        "benamning", "artikelnamn", "artikelbenamning", "produktnamn", "produktbenamning", "varunamn",
        "varubenamning", "benamning1", "namn", "name", "itemname", "beskrivning")),
    _f("description", max_length=2000, names=(
        "beskrivning", "langtext", "benamning2", "extratext", "langbeskrivning", "text", "description", "info")),
    _f("unit", max_length=10, names=(
        "enhet", "enh", "eh", "enhetskod", "forsaljningsenhet", "lagerenhet", "unit", "forpackning")),
    _f("unit_price", "money", names=(
        "utpris", "forsaljningspris", "pris1", "prislista1", "utpris1", "grundpris", "prisexkl",
        "prisexklmoms", "prisexmoms", "utprisexmoms", "listpris", "bruttopris", "pris", "apris",
        "kundpris", "nettopris", "price", "salesprice")),
    _f("purchase_price", "money", names=(
        "inpris", "inkopspris", "kalkylpris", "kostpris", "senasteinpris", "fastinpris", "standardinpris",
        "snittinpris", "snittpris", "genomsnittsinpris", "anskaffningspris", "sjalvkostnad", "cost",
        "purchaseprice")),
    _f("quantity", "quantity", names=(
        "lagersaldo", "saldo", "ilager", "antalilager", "fysisktsaldo", "saldototalt", "totaltsaldo",
        "lagerantal", "lager", "antal", "disponibelt", "disponibeltantal", "qty", "quantity", "stock", "onhand")),
    _f("min_level", "quantity", names=(
        "bestallningspunkt", "bestpunkt", "bestpkt", "minsaldo", "minlager", "minantal", "minimilager",
        "sakerhetslager", "min", "minimum", "reorderpoint")),
    _f("max_level", "quantity", names=(
        "maxlagerantal", "maxlager", "maxsaldo", "maxantal", "maximilager", "maximum", "max")),
    _f("location", max_length=30, names=(
        "lagerplacering", "lagerplats", "hyllplats", "lagerplatskod", "placering", "hylla", "plats", "fack",
        "location", "bin")),
    _f("supplier_name", max_length=255, names=(
        "leverantorsnamn", "levnamn", "huvudleverantor", "leverantor", "supplier", "vendor")),
    _f("supplier_article_number", max_length=100, names=(
        "leverantorensartikelnummer", "leverantorensartikelnr", "leverantorsartikelnummer",
        "leverantorsartikelnr", "levartikelnummer", "levartikelnr", "levartnr", "bestallningsnummer",
        "bestallningsnr", "supplierpartnumber")),
    _f("lead_time_days", "quantity", names=(
        "ledtid", "ledtiddagar", "leveranstid", "leveranstiddagar", "leadtime")),
    _f("barcode", max_length=100, names=(
        "streckkod", "eankod", "eannr", "eannummer", "ean", "gtin", "barcode")),
    _f("old_number", max_length=100, names=(
        "gammaltartikelnummer", "gammaltartikelnr", "gammaltartnr", "tidigareartikelnummer", "tidigareartikelnr",
        "alternativtartikelnummer", "alternativtartikelnr", "ersattartikelnummer", "alias", "gammaltnummer")),
)

CUSTOMER_FIELDS = (
    _f("customer_number", max_length=50, names=(
        "kundnr", "kundnummer", "kundkod", "kundid", "customerno", "customernumber", "customerid",
        "nummer", "nr", "kod", "id")),
    _f("name", max_length=255, required=True, names=(
        "kundnamn", "namn", "namn1", "foretag", "foretagsnamn", "bolagsnamn", "firma", "fakturanamn",
        "kund", "name", "company", "soknamn")),
    _f("org_number", max_length=20, names=(
        "orgnr", "organisationsnummer", "organisationsnr", "orgnummer", "personnrorgnr", "orgnrpersonnr",
        "personorgnr", "orgno", "personnummer")),
    _f("address", max_length=255, names=(
        "adress", "gatuadress", "postadress", "utdelningsadress", "fakturaadress", "besoksadress",
        "adress1", "gatuadress1", "postadress1", "address", "street")),
    _f("postal_code", max_length=10, names=(
        "postnr", "postnummer", "postnr1", "postnummer1", "fakturapostnr", "zip", "zipcode", "postcode")),
    _f("city", max_length=100, names=("ort", "postort", "ort1", "fakturaort", "stad", "city", "town")),
    _f("phone", max_length=50, names=(
        "telefon", "tel", "telefonnr", "telefonnummer", "telnr", "telefon1", "tel1", "vaxel", "mobil",
        "mobilnr", "mobilnummer", "mobiltelefon", "phone")),
    _f("email", "email", max_length=255, names=(
        "epost", "email", "epostadress", "emailadress", "mailadress", "mail", "epost1", "fakturaepost",
        "epostfaktura", "fakturamail", "emailfaktura")),
    _f("hourly_rate", "money", names=("timpris", "timdebitering", "debiteringspris", "timkostnad")),
    _f("parts_discount_percent", "percent", names=(
        "rabatt", "rabattprocent", "rabattsats", "materialrabatt", "delrabatt", "artikelrabatt")),
    _f("terms", max_length=2000, names=("betalningsvillkor", "villkor", "betvillkor", "betvillk")),
)

MACHINE_FIELDS = (
    _f("machine_number", max_length=50, names=(
        "maskinnr", "maskinnummer", "mknr", "mk", "internnr", "internnummer", "maskinid", "fordonsnr",
        "fordonsnummer", "objektnr", "objektnummer", "objektkod", "inventarienr", "inventarienummer",
        "nummer", "nr", "id")),
    _f("make", max_length=100, names=("fabrikat", "marke", "tillverkare", "make", "brand", "manufacturer")),
    _f("model", max_length=255, names=(
        "modell", "maskinmodell", "modellbeteckning", "maskintyp", "maskin", "typ", "model", "benamning",
        "beskrivning")),
    _f("registration_number", max_length=30, names=(
        "regnr", "registreringsnummer", "registreringsnr", "regnummer", "reg", "registrering")),
    _f("serial_number", max_length=100, names=(
        "serienr", "serienummer", "tillverkningsnr", "tillverkningsnummer", "tillvnr", "chassinr",
        "chassinummer", "vin", "serial", "serialnumber")),
    _f("year", "quantity", names=(
        "arsmodell", "modellar", "tillverkningsar", "tillvar", "ar", "year")),
    _f("notes", max_length=2000, names=("anteckning", "anteckningar", "notering", "noteringar", "kommentar",
                                        "notes")),
    _f("customer_number", max_length=50, names=("kundnr", "kundnummer", "kundkod", "agarnr", "kundid")),
    _f("customer_name", max_length=255, names=("kundnamn", "kund", "agare", "agarnamn", "namn", "foretag")),
)

# A supplier's price file (supplier_prices.py). Its titles say what they
# say to the supplier: "Artikelnummer" is the supplier's number.
PRICE_FIELDS = (
    _f("supplier_article_number", max_length=100, required=True, names=(
        "artikelnr", "artikelnummer", "artnr", "artikelkod", "artikelid", "bestallningsnummer", "bestallningsnr",
        "leverantorensartikelnummer", "leverantorsartikelnummer", "produktnummer", "produktnr", "varunr", "varunummer",
        "reservdelsnr", "reservdelsnummer", "detaljnr", "detaljnummer", "itemno", "itemnumber", "partno", "partnumber",
        "articlenumber", "sku", "artikel", "nummer", "nr")),
    _f("name", max_length=255, names=(
        "benamning", "artikelnamn", "artikelbenamning", "produktnamn", "varunamn", "namn", "beskrivning", "name",
        "description")),
    _f("purchase_price", "money", names=(
        "nettopris", "ertpris", "dittpris", "inpris", "inkopspris", "avtalspris", "kundpris", "aterforsaljarpris",
        "netto", "netprice", "purchaseprice", "cost")),
    _f("unit_price", "money", names=(
        "cirkapris", "rekpris", "rekommenderatpris", "rekommenderatutpris", "bruttopris", "listpris", "utpris",
        "forsaljningspris", "brutto", "listprice", "grossprice")),
    _f("new_number", max_length=100, names=(
        "nyttartikelnummer", "nyttartikelnr", "nyttartnr", "nyttnummer", "nyttnr", "newnumber", "newpartnumber")),
    _f("replacement_number", max_length=100, names=(
        "ersattsav", "ersattav", "ersattningsartikel", "ersattningsnummer", "ersattningsartikelnummer",
        "ersattningsartnr", "replacedby", "supersededby", "replacement")),
    _f("discontinued", max_length=50, names=(
        "utgatt", "utgar", "utgangen", "utgaende", "status", "artikelstatus", "discontinued", "obsolete")),
    _f("min_order_quantity", "quantity", names=(
        "minstaorder", "minstaorderantal", "minstabestallning", "minstabestallningsantal", "minorder", "minorderantal",
        "minbestallning", "moq", "minimumorder")),
    _f("lead_time_days", "quantity", names=("ledtid", "ledtiddagar", "leveranstid", "leveranstiddagar", "leadtime")),
)

SETUP_FIELDS = {"parts": PART_FIELDS, "customers": CUSTOMER_FIELDS, "machines": MACHINE_FIELDS,
                "prices": PRICE_FIELDS}

# A column whose title holds one of these is not the field even when the
# title starts or ends with one of its names: "Leverantörens artikelnummer"
# is not ours, "Orderantal" is no balance, "Prisändringsdatum" no price.
_NOT = {
    "article_number": ("lev", "alternativ", "ean", "kund", "streck", "gammal", "tidigare", "ersatt"),
    "name": ("lev", "kund", "lagerplats", "grupp", "kontakt", "anvandar"),
    "description": ("lev",),
    "unit_price": ("datum", "valuta", "faktor", "andr", "kalkyl", "kost"),
    "purchase_price": ("datum", "valuta", "faktor", "andr"),
    "quantity": ("order", "bestallt", "reserv", "tillverk", "max", "min", "punkt", "varde", "pris",
                 "forpack", "datum"),
    "min_level": ("max",),
    "max_level": ("min", "datum"),
    "location": ("typ", "datum", "saldo", "antal"),
    "supplier_name": ("artikel", "art", "nr", "nummer", "kod", "ref", "datum", "pris"),
    "barcode": ("typ",),
    "customer_number": ("lev", "org", "person", "tel", "post", "fax", "mobil"),
    "name_customers": ("lev", "kontakt", "anvandar", "fil"),
    "org_number": (),
    "address": ("epost", "mail", "webb", "hemsida", "www", "ip"),
    "phone": ("fax",),
    "registration_number": (),
}

# Names that are only trusted when they are the whole title: "Nummer" is
# the article in Winbas, but "Telefonnummer" is not.
_WHOLE_ONLY = {"nummer", "nr", "kod", "id", "namn", "name", "pris", "antal", "lager", "art", "artikel",
               "text", "typ", "ar", "min", "reg", "mk", "kund", "maskin", "mail", "tel", "info", "ort",
               "stad", "enh", "eh", "vin", "minimum", "year", "make", "model", "brand", "unit", "cost",
               "stock", "price", "foretag", "firma", "modell", "max", "plats", "fack", "bin", "ean", "alias",
               "hylla", "location"}

# Titles that tell which system wrote the file.
_SOURCES = {
    "winbas": {"produktnummer", "produktnr", "lagerplacering", "produktgrupp", "maxlagerantal", "pris1",
               "prislista1", "orderantal", "bestalltantal", "soknamn", "leverantorensartikelnummer",
               "kundnummer"},
    "pyramid": {"artikelkod", "varugrupp", "kalkylpris", "grundpris", "prisexkl", "kundkod", "momskod",
                "leverantorskod", "objektkod", "artikeltyp"},
}


def _plain(text: str) -> str:
    """A header as compared: lower case, Swedish letters as a and o, only
    letters and digits."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]", "", text)


def _score(entity: str, item: SetupField, title: str) -> int:
    """How well a column title (plain) names the field: 0 is not at all.
    The whole title beats a title that starts or ends with a name; earlier
    names beat later ones."""
    if not title:
        return 0
    bare = title.rstrip("0123456789") or title
    banned = _NOT.get(f"{item.field.name}_{entity}", _NOT.get(item.field.name, ()))
    best = 0
    for rank, name in enumerate(item.names):
        if title == name:
            return 1000 - rank
        if bare == name and name not in _WHOLE_ONLY:
            best = max(best, 800 - rank)
        elif (len(name) >= 5 and name not in _WHOLE_ONLY and (title.startswith(name) or title.endswith(name))
              and not any(word in title.replace(name, "", 1) for word in banned)):
            best = max(best, 500 - rank)
    return best


def _assign(entity: str, headers: list[str]) -> dict[str, str | None]:
    """The best column per field by title, each column for one field."""
    pairs = []
    for header in headers:
        title = _plain(header)
        for order, item in enumerate(SETUP_FIELDS[entity]):
            score = _score(entity, item, title)
            if score:
                pairs.append((score, -order, item.field.name, header))
    result: dict[str, str | None] = {item.field.name: None for item in SETUP_FIELDS[entity]}
    taken: set[str] = set()
    for _, _, name, header in sorted(pairs, reverse=True):
        if result[name] is None and header not in taken:
            result[name] = header
            taken.add(header)
    return result


def suggest(entity: str, headers: list[str]) -> dict[str, str | None]:
    """The column that most likely holds each field by its title, or None.
    A column is suggested for one field at most."""
    return _assign(entity, headers)


# What a column holds when its title says nothing: the shape of its values.
_EMAIL = re.compile(r"^[^\s@,;]+@[^\s@,;]+\.[a-z]{2,}$", re.IGNORECASE)
_ORG_NUMBER = re.compile(r"^(16|19|20)?\d{6}-?\d{4}$")
_POSTAL_CODE = re.compile(r"^(SE-?)?\d{3} ?\d{2}$", re.IGNORECASE)
_PHONE = re.compile(r"^(\+\d{1,3}|00\d{1,3}|0)[\d\s\-()/]{5,18}$")
# "Postadress" in many systems: postal code and town ("123 45 Ort").
_POSTAL_TOWN = re.compile(r"^(SE-?)?\d{3} ?\d{2}\s+\D", re.IGNORECASE)
_REGISTRATION = re.compile(r"^[A-ZÅÄÖ]{3} ?\d{2}[A-Z0-9]$", re.IGNORECASE)
_UNITS = {"st", "st.", "styck", "pcs", "m", "meter", "mm", "cm", "kg", "g", "l", "liter", "lit", "h", "tim",
          "timme", "par", "set", "sats", "forp", "förp", "förp.", "pkt", "paket", "rle", "rulle", "fl", "flaska",
          "dunk", "hink", "ask", "kartong", "m2", "m3", "pall", "ea"}

_SHAPES = (
    ("customers", "email", lambda text: bool(_EMAIL.match(text))),
    ("customers", "org_number", lambda text: bool(_ORG_NUMBER.match(text))),
    ("customers", "postal_code", lambda text: bool(_POSTAL_CODE.match(text))),
    ("customers", "city", lambda text: bool(_POSTAL_TOWN.match(text))),
    ("customers", "phone", lambda text: bool(_PHONE.match(text)) and sum(c.isdigit() for c in text) >= 7),
    ("machines", "registration_number", lambda text: bool(_REGISTRATION.match(text))),
    ("machines", "year", lambda text: text.isdigit() and 1950 <= int(text) <= date.today().year + 1),
    ("parts", "unit", lambda text: text.strip().lower() in _UNITS),
)


def _column_values(table: "Table", header: str, limit: int = 200) -> list[str]:
    index = table.headers.index(header)
    values = []
    for _, cells in table.rows:
        if cells[index]:
            values.append(cells[index].strip())
            if len(values) >= limit:
                break
    return values


def _by_content(table: "Table", entity: str, mapping: dict[str, str | None]) -> list[str]:
    """Fields still without a column whose values clearly match a free
    column (at least 4 of 5 filled cells): e-mail, org. number, postal
    code, "postal code and town" (as the town; saved with the address),
    phone, registration number, year, unit. Filled into mapping;
    returns the fields guessed."""
    taken = {column for column in mapping.values() if column}
    guessed = []
    for shape_entity, name, fits in _SHAPES:
        if shape_entity != entity:
            continue
        if mapping.get(name, "missing") is not None:
            continue
        for header in table.headers:
            if header in taken:
                continue
            values = _column_values(table, header)
            if len(values) >= 1 and sum(1 for value in values if fits(value)) >= max(1, 0.8 * len(values)):
                mapping[name] = header
                taken.add(header)
                guessed.append(name)
                break
    return guessed


def recognise(table: "Table") -> dict:
    """Everything the file's titles and values tell: which list it is,
    which system wrote it, the column per field and the fields guessed
    from their values."""
    plain = {_plain(header) for header in table.headers}
    hits = {source: len(plain & names) for source, names in _SOURCES.items()}
    source = max(hits, key=hits.get) if max(hits.values()) and len(set(hits.values())) > 1 else None
    suggestions, guessed = {}, {}
    for entity in ALL_ENTITIES:
        suggestions[entity] = _assign(entity, table.headers)
        guessed[entity] = _by_content(table, entity, suggestions[entity])
    supplier = suggestions["parts"].get("supplier_name")
    if supplier:
        # The supplier's number in the old system says nothing here: a
        # supplier called "55" would be created.
        values = _column_values(table, supplier)
        if values and all(value.replace(" ", "").isdigit() for value in values):
            suggestions["parts"]["supplier_name"] = None
    return {"entity": _entity(suggestions), "source": source, "suggestions": suggestions, "guessed": guessed}


# Titles that fit any list: they count half when telling the lists apart.
_GENERIC = {"nummer", "nr", "kod", "id", "namn", "name", "benamning", "beskrivning", "kund"}


def _entity(suggestions: dict[str, dict[str, str | None]]) -> str:
    """The list whose fields the columns fit best; articles on a tie."""
    def weight(entity: str) -> float:
        return sum(0.5 if _plain(column) in _GENERIC else 1.0
                   for column in suggestions[entity].values() if column)

    scores = {entity: weight(entity) for entity in ENTITIES}
    if not suggestions["parts"]["article_number"]:
        scores["parts"] = 0
    best = max(scores.values())
    return next(entity for entity in ENTITIES if scores[entity] == best) if best else "parts"


def guess_entity(headers: list[str]) -> str:
    """Which list the file most likely is, by the fields its columns
    suggest: machines when it names models or registrations, customers
    when it names customers and no articles, otherwise parts."""
    return _entity({entity: suggest(entity, headers) for entity in ENTITIES})


def _title_hits(cells: list[str | None]) -> int:
    """How many cells of a row read as column titles of any list."""
    hits = 0
    for cell in cells:
        title = _plain(cell or "")
        if title and any(_score(entity, item, title) for entity in ENTITIES for item in SETUP_FIELDS[entity]):
            hits += 1
    return hits


# -------------------------
# Reading the file
# -------------------------

@dataclass
class Table:
    kind: str
    headers: list[str]
    # Each row's line in the file and its cells (None when empty), as long
    # as the headers.
    rows: list[tuple[int, list[str | None]]]
    sheet: str | None = None


def _text(value) -> str | None:
    """A spreadsheet cell as text: numbers with a decimal point, dates as
    YYYY-MM-DD."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return format(Decimal(repr(value)), "f")
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    return text or None


def _decode(content: bytes) -> str:
    if content.startswith(b"\xef\xbb\xbf"):
        return content[3:].decode("utf-8")
    for bom, encoding in ((b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")):
        if content.startswith(bom):
            return content[2:].decode(encoding)
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        # Excel's "CSV" on Windows, Winbas and Pyramid: Windows-1252.
        return content.decode("windows-1252", errors="replace")


def _delimiter(text: str) -> str:
    """The delimiter that splits the first lines most evenly."""
    lines = [line for line in text.splitlines()[:20] if line.strip()]
    best, score = ";", -1
    for candidate in (";", "\t", ",", "|"):
        counts = [line.count(candidate) for line in lines]
        if not counts or counts[0] == 0:
            continue
        common = Counter(counts).most_common(1)[0]
        value = common[1] * 100 + common[0]
        if value > score:
            best, score = candidate, value
    return best


def _table(kind: str, raw: list[tuple[int, list[str | None]]], sheet: str | None = None) -> Table:
    """The header row is the one among the first 30 with the most known
    column titles, else the first with two or more cells (or the only
    column); the rows after it are the records."""
    start = None
    # A report export (Winbas, Pyramid) can start with a title, a date and
    # a page number: the row with the most known column titles wins.
    hits = [_title_hits(cells[:MAX_COLUMNS]) for _, cells in raw[:30]]
    best = max(hits, default=0)
    if best >= 2:
        start = hits.index(best)
    widest = max((sum(1 for cell in cells if cell) for _, cells in raw[:30]), default=0)
    for index, (_, cells) in enumerate(raw[:30] if start is None else ()):
        filled = sum(1 for cell in cells if cell)
        if filled >= min(2, widest) and filled > 0:
            start = index
            break
    if start is None:
        raise HTTPException(status_code=422, detail=NO_COLUMNS)
    header_cells = list(raw[start][1][:MAX_COLUMNS])
    # Columns after the last name are empty (a spreadsheet pads its rows)
    # unless a record has something there.
    last = max((index for _, cells in raw[start:] for index, cell in enumerate(cells[:MAX_COLUMNS]) if cell),
               default=-1)
    header_cells = header_cells[:last + 1] + [None] * (last + 1 - len(header_cells))
    headers, seen = [], Counter()
    for number, cell in enumerate(header_cells, start=1):
        name = (cell or "").strip().lstrip("\ufeff") or f"Kolumn {number}"
        seen[name.upper()] += 1
        if seen[name.upper()] > 1:
            name = f"{name} ({seen[name.upper()]})"
        headers.append(name)
    width = len(headers)
    rows = []
    for line, cells in raw[start + 1:]:
        cells = list(cells[:width]) + [None] * (width - len(cells[:width]))
        if any(cells):
            rows.append((line, cells))
    if len(rows) > MAX_ROWS:
        raise HTTPException(status_code=422, detail=f"The file has more than {MAX_ROWS} rows; split it")
    return Table(kind, headers, rows, sheet)


def _read_xlsx(content: bytes) -> Table:
    from openpyxl import load_workbook

    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sum(info.file_size for info in archive.infolist()) > MAX_UNPACKED_BYTES:
                raise HTTPException(status_code=413, detail=UNPACKED_TOO_LARGE)
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(status_code=422, detail=UNREADABLE) from error
    try:
        # The first sheet with anything on it.
        for sheet in workbook.worksheets:
            raw = []
            for line, values in enumerate(sheet.iter_rows(values_only=True, max_col=MAX_COLUMNS), start=1):
                if line > MAX_ROWS + 31:
                    raise HTTPException(status_code=422, detail=f"The file has more than {MAX_ROWS} rows; split it")
                raw.append((line, [_text(value) for value in values]))
            if any(any(cells) for _, cells in raw):
                return _table("xlsx", raw, sheet.title)
    finally:
        workbook.close()
    raise HTTPException(status_code=422, detail=NO_COLUMNS)


def _read_text(content: bytes) -> Table:
    text = _decode(content)
    if "\x00" in text:
        raise HTTPException(status_code=422, detail=UNREADABLE)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=_delimiter(text))
    raw = []
    try:
        for cells in reader:
            if len(raw) > MAX_ROWS + 31:
                raise HTTPException(status_code=422, detail=f"The file has more than {MAX_ROWS} rows; split it")
            raw.append((reader.line_num, [cell.strip() or None for cell in cells]))
    except csv.Error as error:
        raise HTTPException(status_code=422, detail=UNREADABLE) from error
    if not raw:
        raise HTTPException(status_code=422, detail=NO_COLUMNS)
    return _table("csv", raw)


def read_table(content: bytes) -> Table:
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=FILE_TOO_LARGE)
    if not content.strip():
        raise HTTPException(status_code=422, detail=NO_COLUMNS)
    if content.startswith(b"PK\x03\x04"):
        return _read_xlsx(content)
    if content.startswith(b"\xd0\xcf\x11\xe0"):
        raise HTTPException(status_code=422, detail=OLD_EXCEL)
    return _read_text(content)


def describe(content: bytes) -> dict:
    """Step 1: the file's columns, the first rows and the suggestions."""
    table = read_table(content)
    return {
        "kind": table.kind,
        "sheet": table.sheet,
        "headers": table.headers,
        "sample": [cells for _, cells in table.rows[:SAMPLE_ROWS]],
        "rows": len(table.rows),
        **recognise(table),
    }


# -------------------------
# Values
# -------------------------

_CONFIG = default_config().model_copy(update={"decimal_separator": "."})
_SPACES = (" ", "\u00a0", "\u202f", "'")
_SUFFIX = re.compile(r"\s*(kr|sek|:-|%|st|pcs)\.?$", re.IGNORECASE)


def _number_text(text: str) -> str:
    """A number as written by people or programs, with a decimal point:
    "1 234,50 kr", "1234.5", "1,234.50", "12 %"."""
    cleaned = _SUFFIX.sub("", text.strip())
    for space in _SPACES:
        cleaned = cleaned.replace(space, "")
    if "," in cleaned and "." in cleaned:
        # The last of the two is the decimal separator.
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif cleaned.count(",") == 1:
        cleaned = cleaned.replace(",", ".")
    return cleaned


def _value(field: Field, text: str):
    if field.kind in ("text", "email"):
        return read(field, text, _CONFIG)
    return read(field, _number_text(text), _CONFIG)


def _rows(table: Table, entity: str, mapping: dict[str, str],
          problems: list[Problem]) -> list[tuple[int, dict]]:
    """Every row's values by field; problems for values that cannot be read."""
    fields = {item.field.name: item.field for item in SETUP_FIELDS[entity]}
    positions = {name: table.headers.index(column) for name, column in mapping.items()}
    result = []
    for line, cells in table.rows:
        values = {}
        for name, index in positions.items():
            text = cells[index]
            if text is None:
                continue
            try:
                values[name] = _value(fields[name], text)
            except ValueProblem as problem:
                problems.append(Problem(problem.code, row=line, field=name, column=mapping[name],
                                        value=text[:100]))
        result.append((line, values))
    return result


def check_mapping(table: Table, entity: str, mapping: dict[str, str | None]) -> dict[str, str]:
    """The chosen columns, checked against the file: each field at most
    one column, each column at most one field, the required fields set."""
    fields = {item.field.name: item for item in SETUP_FIELDS[entity]}
    chosen: dict[str, str] = {}
    used: set[str] = set()
    for name, column in mapping.items():
        if name not in fields:
            raise HTTPException(status_code=422, detail=UNKNOWN_FIELD.format(field=name))
        if not column:
            continue
        if column not in table.headers:
            raise HTTPException(status_code=422, detail=UNKNOWN_COLUMN.format(column=column))
        if column in used:
            raise HTTPException(status_code=422, detail=COLUMN_TWICE.format(column=column))
        used.add(column)
        chosen[name] = column
    for name, item in fields.items():
        if item.required and name not in chosen:
            raise HTTPException(status_code=422, detail=MISSING_FIELD.format(field=name))
    if entity == "machines":
        if not {"model", "make"} & set(chosen):
            raise HTTPException(status_code=422, detail=MISSING_ONE_OF.format(fields="'model', 'make'"))
        if not {"customer_number", "customer_name"} & set(chosen):
            raise HTTPException(status_code=422,
                                detail=MISSING_ONE_OF.format(fields="'customer_number', 'customer_name'"))
    return chosen


# -------------------------
# Plans
# -------------------------

def _change(current, new) -> dict | None:
    if current == new:
        return None
    return {"from": _logged(current), "to": _logged(new)}


def _address(values: dict) -> None:
    """Street, postal code and town in the one address field:
    "Storgatan 1, 123 45 Ort"."""
    town = " ".join(part for part in (values.pop("postal_code", None), values.pop("city", None)) if part)
    if town:
        street = values.get("address")
        values["address"] = f"{street}, {town}" if street and town not in street else (street or town)
        values["address"] = values["address"][:255]


def _customer_index(db: Session, customers: list[CustomerDB], extra: list[str]):
    keys = _keys(db, [customer.name for customer in customers] + extra)
    by_number = {customer.customer_number_key: customer for customer in customers if customer.customer_number}
    by_name: dict[str, list[CustomerDB]] = defaultdict(list)
    for customer in customers:
        by_name[keys[customer.name]].append(customer)
    return keys, by_number, by_name


def _plan_customers(db: Session, tenant_id: uuid.UUID, rows: list[tuple[int, dict]],
                    problems: list[Problem], lock: bool) -> list[dict]:
    """Found by customer number, else by name (one customer of that name
    without another number); otherwise new."""
    if lock:
        duplicates.claim_registry(db, tenant_id)
    query = select(CustomerDB).where(CustomerDB.tenant_id == tenant_id).order_by(CustomerDB.id)
    customers = list(db.scalars(query.with_for_update() if lock else query))
    for _, values in rows:
        _address(values)
    extra = [values[name] for _, values in rows for name in ("customer_number", "name") if name in values]
    keys, by_number, by_name = _customer_index(db, customers, extra)
    plan, seen, claimed = [], set(), set()
    for row, values in rows:
        if "name" not in values:
            problems.append(Problem("required", row=row, field="name"))
            continue
        number = values.get("customer_number")
        key = (("number", keys[number]) if number
               else ("name", keys[values["name"]], duplicates.org_key(values.get("org_number"))))
        if key in seen:
            problems.append(Problem("duplicate_key", row=row, field="customer_number" if number else "name",
                                    value=number or values["name"]))
            continue
        seen.add(key)
        customer = by_number.get(keys[number]) if number else None
        action = "updated"
        if customer is None:
            customer = duplicates.same_customer(values, by_name.get(keys[values["name"]], []), customers, claimed)
            if customer is not None:
                action = "linked" if number else "updated"
        if customer is None:
            plan.append({"row": row, "action": "created", "key": number or "", "name": values["name"],
                         "fields": {name: {"from": None, "to": _logged(value)} for name, value in values.items()},
                         "_customer": None, "_values": values})
            continue
        claimed.add(customer.id)
        fields = {}
        for name, value in values.items():
            change = _change(getattr(customer, name), value)
            if change:
                fields[name] = change
        plan.append({"row": row, "action": action if fields else "unchanged", "key": number or "",
                     "name": values["name"], "fields": fields, "_customer": customer, "_values": values})
    return plan


def _apply_customers(db: Session, tenant_id: uuid.UUID, plan: list[dict]) -> None:
    for change in plan:
        if change["action"] == "created":
            change["_customer"] = CustomerDB(tenant_id=tenant_id, **change["_values"])
            db.add(change["_customer"])
        elif change["action"] in ("updated", "linked"):
            for name in change["fields"]:
                setattr(change["_customer"], name, change["_values"][name])
    db.flush()


def _machine_values(values: dict) -> None:
    """Make and model as one model ("Volvo L60H"); the serial number in
    the notes."""
    make, model = values.pop("make", None), values.get("model")
    if make and (not model or not model.lower().startswith(make.lower())):
        values["model"] = f"{make} {model}".strip() if model else make
    values["model"] = values["model"][:255] if values.get("model") else values.get("model")
    serial = values.pop("serial_number", None)
    if serial:
        note = f"Serienr: {serial}"
        values["notes"] = f"{values['notes']}\n{note}" if values.get("notes") else note


def _next_numbers(existing: list[str]):
    """New MK numbers after the highest one in use: MK-1001, MK-1002 …"""
    highest = 1000
    for number in existing:
        match = re.fullmatch(r"MK-?(\d{1,9})", number.strip(), re.IGNORECASE)
        if match:
            highest = max(highest, int(match.group(1)))
    while True:
        highest += 1
        yield f"MK-{highest}"


def _plan_machines(db: Session, tenant_id: uuid.UUID, rows: list[tuple[int, dict]],
                   problems: list[Problem], lock: bool) -> tuple[list[dict], list[dict]]:
    """Found by machine number, else by registration number, else by owner
    and model; otherwise new, with the next free MK number when the file
    has none. Owners found by customer number or name, else created."""
    if lock:
        duplicates.claim_registry(db, tenant_id)
    query = select(CustomerDB).where(CustomerDB.tenant_id == tenant_id).order_by(CustomerDB.id)
    customers = list(db.scalars(query.with_for_update() if lock else query))
    machine_query = select(MachineDB).where(MachineDB.tenant_id == tenant_id).order_by(MachineDB.id)
    machines = list(db.scalars(machine_query.with_for_update() if lock else machine_query))
    for _, values in rows:
        _machine_values(values)
    extra = [values[name] for _, values in rows for name in ("customer_number", "customer_name") if name in values]
    keys, by_number, by_name = _customer_index(db, customers, extra)
    machine_number = {machine.machine_number.upper(): machine for machine in machines}
    registration = {_plain(machine.registration_number): machine for machine in machines
                    if machine.registration_number}
    by_owner_model = {(machine.customer_id, machine.model.strip().upper()): machine for machine in machines}
    numbers = _next_numbers([machine.machine_number for machine in machines])
    # Which machine has each registration number, active ones only.
    plates = {duplicates.registration_key(machine.registration_number): machine.id for machine in machines
              if machine.archived_at is None}

    new_owners: dict[tuple, dict] = {}
    plan, seen = [], set()
    for row, values in rows:
        if not values.get("model"):
            problems.append(Problem("required", row=row, field="model"))
            continue
        year = values.get("year")
        if year is not None:
            if year != year.to_integral_value() or not 1900 <= year <= 2100:
                problems.append(Problem("invalid_year", row=row, field="year", value=str(year)))
                continue
            values["year"] = int(year)
        # The owner.
        number, name = values.pop("customer_number", None), values.pop("customer_name", None)
        if not number and not name:
            problems.append(Problem("required", row=row, field="customer_name"))
            continue
        owner = by_number.get(keys[number]) if number else None
        if owner is None and name:
            candidates = by_name.get(keys[name], [])
            if number:
                candidates = [item for item in candidates if not item.customer_number]
            owner = candidates[0] if len(candidates) == 1 else None
        if owner is None:
            if not name:
                problems.append(Problem("unknown_customer", row=row, field="customer_number", value=number))
                continue
            owner_key = ("number", keys[number]) if number else ("name", keys[name])
            new_owner = new_owners.setdefault(owner_key, {"name": name, "customer_number": number, "rows": []})
            new_owner["rows"].append(row)
        # The machine.
        given = values.get("machine_number")
        if given and given.upper() in seen:
            problems.append(Problem("duplicate_key", row=row, field="machine_number", value=given))
            continue
        machine = machine_number.get(given.upper()) if given else None
        reg = values.get("registration_number")
        if machine is None and not given and reg:
            machine = registration.get(_plain(reg))
        if machine is None and not given and owner is not None:
            machine = by_owner_model.get((owner.id, values["model"].strip().upper()))
        if machine is not None and machine.id in seen:
            problems.append(Problem("duplicate_key", row=row, field="machine_number",
                                    value=given or reg or values["model"]))
            continue
        plate = duplicates.registration_key(reg)
        if plate is not None and (machine is None or plate != duplicates.registration_key(
                machine.registration_number)):
            if plate in plates:
                problems.append(Problem("duplicate_key", row=row, field="registration_number", value=reg))
                continue
            plates[plate] = None
        if machine is not None:
            seen.add(machine.id)
            if owner is not None and owner.id != machine.customer_id:
                values["customer_id"] = owner.id
            fields = {}
            for field, value in values.items():
                change = _change(getattr(machine, field), value)
                if change:
                    fields[field] = change
            if owner is None:
                fields["customer_id"] = {"from": None, "to": name}
            plan.append({"row": row, "action": "updated" if fields else "unchanged",
                         "key": machine.machine_number, "name": values["model"], "fields": fields,
                         "_machine": machine, "_values": values, "_owner": owner,
                         "_new_owner": None if owner else owner_key})
            continue
        if given:
            seen.add(given.upper())
        else:
            values["machine_number"] = next(numbers)
            while values["machine_number"].upper() in machine_number or values["machine_number"].upper() in seen:
                values["machine_number"] = next(numbers)
            seen.add(values["machine_number"].upper())
        plan.append({"row": row, "action": "created", "key": values["machine_number"], "name": values["model"],
                     "fields": {field: {"from": None, "to": _logged(value)} for field, value in values.items()},
                     "owner": owner.name if owner else name,
                     "_machine": None, "_values": values, "_owner": owner,
                     "_new_owner": None if owner else owner_key})
    owners = [{"name": item["name"], "customer_number": item["customer_number"], "rows": item["rows"],
               "_key": key} for key, item in new_owners.items()]
    return plan, owners


def _apply_machines(db: Session, tenant_id: uuid.UUID, plan: list[dict], owners: list[dict]) -> None:
    created = {}
    for owner in owners:
        customer = CustomerDB(tenant_id=tenant_id, name=owner["name"], customer_number=owner["customer_number"])
        db.add(customer)
        created[owner["_key"]] = owner["_customer"] = customer
    db.flush()
    for change in plan:
        owner = change["_owner"] or created.get(change["_new_owner"])
        values = dict(change["_values"])
        values.pop("customer_id", None)
        if change["action"] == "created":
            change["_machine"] = MachineDB(tenant_id=tenant_id, customer_id=owner.id, **values)
            db.add(change["_machine"])
        elif change["action"] == "updated":
            machine = change["_machine"]
            for field, value in values.items():
                setattr(machine, field, value)
            machine.customer_id = owner.id
    db.flush()


# What the file can say about an article besides the ERP's fields
# (integration/fields.py): numbers and texts kept on the article itself,
# and things of their own that belong to it.
_OWN = ("min_level", "max_level", "supplier_article_number", "lead_time_days")
_BESIDE = ("quantity", "location", "supplier_name", "barcode", "old_number")
_LOCATION_CODE = TypeAdapter(LocationCode)


def _pairs(db: Session, key, value, table_filter, keys: list[str]) -> dict:
    return dict(db.execute(select(key, value).where(*table_filter, key.in_(keys))).all()) if keys else {}


@dataclass
class _Beside:
    """What the rows' extra columns refer to, looked up in one go."""

    keys: dict[str, str]
    numbers: dict[str, uuid.UUID]
    barcodes: dict[str, uuid.UUID]
    suppliers: dict[str, SupplierDB]
    supplier_names: dict[uuid.UUID, str]
    locations: dict[str, StockLocationDB]
    location_codes: dict[uuid.UUID, str]
    main: StockLocationDB | None


def _look_up(db: Session, tenant_id: uuid.UUID, extras: dict[int, dict]) -> _Beside:
    def given(name: str) -> list[str]:
        return [values[name] for values in extras.values() if name in values]

    keys = _keys(db, given("supplier_name") + given("barcode") + given("old_number"))
    codes = sorted({keys[value] for value in given("barcode")})
    old = sorted({keys[value] for value in given("old_number")})
    active = (PartNumberDB.tenant_id == tenant_id, PartNumberDB.retired_at.is_(None))
    printed = (PartBarcodeDB.tenant_id == tenant_id,)
    suppliers = list(db.scalars(select(SupplierDB).where(SupplierDB.tenant_id == tenant_id)))
    locations = list(db.scalars(select(StockLocationDB).where(StockLocationDB.tenant_id == tenant_id)))
    return _Beside(
        keys=keys,
        numbers={**_pairs(db, PartNumberDB.normalized_number, PartNumberDB.part_id, active, codes),
                 **_pairs(db, PartNumberDB.normalized_number, PartNumberDB.part_id, active, old)},
        barcodes={**_pairs(db, PartBarcodeDB.normalized_code, PartBarcodeDB.part_id, printed, codes),
                  **_pairs(db, PartBarcodeDB.normalized_code, PartBarcodeDB.part_id, printed, old)},
        suppliers={supplier.name_key: supplier for supplier in suppliers},
        supplier_names={supplier.id: supplier.name for supplier in suppliers},
        locations={location.code: location for location in locations if location.archived_at is None},
        location_codes={location.id: location.code for location in locations},
        main=next((location for location in locations if location.is_default), None),
    )


def _beside_value(name: str, value, whole: bool) -> tuple[object, str | None]:
    """The value as kept, and what is wrong with it."""
    if name in ("quantity", "min_level", "max_level"):
        if value < 0:
            return value, "negative"
        if whole and value != value.to_integral_value():
            return value, "not_whole"
    elif name == "lead_time_days":
        if value != value.to_integral_value() or not 0 <= value <= 365:
            return value, "invalid_days"
        return int(value), None
    elif name == "location":
        try:
            return _LOCATION_CODE.validate_python(value), None
        except ValidationError:
            return value, "invalid_location"
    elif name in ("barcode", "old_number"):
        try:
            return _ARTICLE_NUMBER.validate_python(value), None
        except ValidationError:
            return value, "invalid_article_number"
    return value, None


def _plan_setup_parts(db: Session, tenant_id: uuid.UUID, rows: list[tuple[int, dict]],
                      problems: list[Problem], lock: bool) -> tuple[list[dict], dict]:
    """The ERP import's plan for the articles, plus opening balances,
    levels, supplier, shelf, barcode and earlier number. Returns the plan
    and what else happens."""
    extras = {}
    for row, values in rows:
        extras[row] = {name: values.pop(name) for name in (*_OWN, *_BESIDE) if name in values}
        if "article_number" not in values:
            problems.append(Problem("required", row=row, field="article_number"))
    plan = _plan_parts(db, tenant_id, rows, problems, _CONFIG, lock=lock)
    beside = _look_up(db, tenant_id, extras)
    in_file = {key.upper() for key in (change["key"].strip() for change in plan)}
    reopened = setup_runs.taken_back(db, tenant_id, [
        change["_part"].id for change in plan
        if change["_part"] is not None and extras[change["row"]].get("quantity")
    ])
    summary: dict = {"opening": 0, "kept": 0, "suppliers": {}, "locations": {}}
    codes_seen: set[str] = set()

    for change in plan:
        row, part, fields = change["row"], change["_part"], change["fields"]
        whole = fields["whole_units"]["to"] if part is None else part.whole_units
        values, change["_set"] = {}, {}
        for name, raw in extras[row].items():
            value, wrong = _beside_value(name, raw, whole)
            if wrong:
                problems.append(Problem(wrong, row=row, field=name, value=str(plain_value(value))))
            else:
                values[name] = value

        for name in _OWN:
            current = getattr(part, name) if part is not None else None
            if name in values and current != values[name]:
                fields[name] = {"from": plain_value(current), "to": plain_value(values[name])}
                change["_set"][name] = values[name]
        lowest = values.get("min_level", part.min_level if part is not None else None)
        highest = values.get("max_level", part.max_level if part is not None else None)
        if lowest is not None and highest is not None and lowest > highest:
            problems.append(Problem("over_max_level", row=row, field="min_level", value=str(plain_value(lowest))))

        if "supplier_name" in values:
            name = values["supplier_name"]
            key = beside.keys[name]
            supplier = beside.suppliers.get(key)
            if supplier is not None and supplier.archived_at is not None:
                problems.append(Problem("supplier_archived", row=row, field="supplier_name", value=name))
            elif part is None or supplier is None or part.supplier_id != supplier.id:
                current = beside.supplier_names.get(part.supplier_id) if part is not None else None
                fields["supplier_name"] = {"from": current, "to": supplier.name if supplier else name}
                change["_supplier"] = key
                if supplier is None:
                    summary["suppliers"].setdefault(key, name)

        location = None
        if "location" in values:
            code = values["location"]
            location = beside.locations.get(code)
            if location is not None and location.kind == "vehicle":
                problems.append(Problem("location_is_vehicle", row=row, field="location", value=code))
            elif location is None and (
                    beside.main is not None and beside.main.kind not in ("warehouse", "zone")):
                problems.append(Problem("unknown_location", row=row, field="location", value=code))
            else:
                if location is None:
                    summary["locations"][code] = None
                if part is None or location is None or part.default_location_id != location.id:
                    current = beside.location_codes.get(part.default_location_id) if part is not None else None
                    fields["location"] = {"from": current, "to": code}
                    change["_location"] = code

        for name, taken in (("barcode", "barcode_taken"), ("old_number", "number_taken")):
            if name not in values:
                continue
            key = beside.keys[values[name]] if values[name] in beside.keys else values[name].upper()
            owner = beside.numbers.get(key) or beside.barcodes.get(key)
            if part is not None and owner == part.id:
                continue
            if key == change["key"].strip().upper():
                # The file repeats the article number: nothing to add.
                continue
            if key in codes_seen:
                problems.append(Problem("duplicate_key", row=row, field=name, value=values[name]))
            elif owner is not None or key in in_file:
                problems.append(Problem(taken, row=row, field=name, value=values[name]))
            else:
                codes_seen.add(key)
                fields[name] = {"from": None, "to": values[name]}
                change[f"_{name}"] = values[name]

        quantity = values.get("quantity")
        if quantity:
            if part is None or part.id in reopened:
                fields["quantity"] = {"from": None, "to": plain_value(quantity)}
                change["_quantity"] = quantity
                summary["opening"] += 1
            else:
                summary["kept"] += 1
        if change["action"] == "unchanged" and fields:
            change["action"] = "updated"
    return plan, summary


def _apply_beside(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, summary: dict,
                  record_change) -> tuple[dict, dict]:
    """The suppliers and shelves the file names that do not exist yet."""
    suppliers = {supplier.name_key: supplier for supplier in db.scalars(
        select(SupplierDB).where(SupplierDB.tenant_id == tenant_id))}
    new_suppliers = {key: SupplierDB(tenant_id=tenant_id, name=name) for key, name in summary["suppliers"].items()}
    locations = {location.code: location for location in db.scalars(
        select(StockLocationDB).where(StockLocationDB.tenant_id == tenant_id, StockLocationDB.archived_at.is_(None)))}
    main = ensure_default_location(db, tenant_id)
    new_locations = {code: StockLocationDB(tenant_id=tenant_id, kind="shelf", code=code, name=f"Hylla {code}",
                                           parent_id=main.id, created_by=user_id)
                     for code in summary["locations"]}
    db.add_all([*new_suppliers.values(), *new_locations.values()])
    db.flush()
    for supplier in new_suppliers.values():
        record_change("supplier", supplier.id, supplier.name, True, {"name": (None, supplier.name)})
    for location in new_locations.values():
        record_change("location", location.id, location.code, True, {"name": (None, location.name)})
    return {**suppliers, **new_suppliers}, {**locations, **new_locations}


def _apply_setup_parts(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, plan: list[dict], summary: dict,
                       record_change) -> None:
    suppliers, locations = _apply_beside(db, tenant_id, user_id, summary, record_change)
    shown = {id(change): change["fields"] for change in plan}
    before = {}
    for change in plan:
        part = change["_part"]
        # Only the ERP's own fields are for _apply_parts.
        change["fields"] = {name: value for name, value in change["fields"].items()
                            if name not in (*_OWN, *_BESIDE)}
        if part is not None:
            before[part.id] = {name: getattr(part, name) for name in
                               (*change["fields"], *_OWN, "supplier_id", "default_location_id")}
    _apply_parts(db, tenant_id, user_id, None, plan, _CONFIG)
    created = [change["_values"]["article_number"] for change in plan if change["action"] == "created"]
    parts = {part.article_number: part for part in db.scalars(
        select(PartDB).where(PartDB.tenant_id == tenant_id, PartDB.article_number.in_(created))
    )} if created else {}
    main = ensure_default_location(db, tenant_id)
    opening: dict[uuid.UUID, dict[uuid.UUID, Decimal]] = defaultdict(dict)
    codes = []
    at = now()
    for change in plan:
        change["fields"] = shown[id(change)]
        if change["action"] == "unchanged":
            continue
        new = change["action"] == "created"
        part = parts[change["_values"]["article_number"]] if new else change["_part"]
        for name, value in change["_set"].items():
            setattr(part, name, value)
        if "_supplier" in change:
            part.supplier_id = suppliers[change["_supplier"]].id
        if "_location" in change:
            part.default_location_id = locations[change["_location"]].id
        label = f"{part.article_number} {part.name}"
        # The values an undo compares with and goes back to.
        old = before.get(part.id, {})
        names = ("name", "unit", "unit_price", "purchase_price", "description", *_OWN, "supplier_id",
                 "default_location_id") if new else tuple(old)
        changed = {name: (old.get(name), getattr(part, name)) for name in names if old.get(name) != getattr(part, name)}
        if "_quantity" in change:
            place = part.default_location_id or main.id
            opening[place][part.id] = change["_quantity"]
            changed["opening_balance"] = (place, change["_quantity"])
        record_change("part", part.id, label, new, changed)
        if "_barcode" in change:
            code = change["_barcode"]
            codes.append(("barcode", label, PartBarcodeDB(
                id=uuid.uuid4(), tenant_id=tenant_id, part_id=part.id, code=code,
                symbology="ean13" if len(code) == 13 and barcode_problem("ean13", code) is None else "other",
                factor=Decimal("1"), created_by=user_id, created_at=at)))
        if "_old_number" in change:
            codes.append(("alias", label, PartNumberDB(
                id=uuid.uuid4(), tenant_id=tenant_id, part_id=part.id, number=change["_old_number"], kind="alias",
                note="Från import", created_by=user_id, created_at=at)))
    db.add_all([code for _, _, code in codes])
    db.flush()
    for kind, label, code in codes:
        text = code.code if kind == "barcode" else code.number
        record_change(kind, code.id, f"{text} ({label})", True, {"part_id": (None, code.part_id)})
    for location_id, quantities in opening.items():
        ledger.post_opening_balances(db, tenant_id=tenant_id, location_id=location_id, quantities=quantities,
                                     user_id=user_id)


def _part_warnings(db: Session, tenant_id: uuid.UUID, plan: list[dict]) -> list[Problem]:
    """What can be read but looks wrong, for the user to judge."""
    warnings = []
    bare = {}
    for number in db.scalars(select(PartDB.article_number).where(PartDB.tenant_id == tenant_id)):
        bare[re.sub(r"[\s\-./]", "", number).upper().lstrip("0")] = number
    for change in plan:
        row, fields = change["row"], change["fields"]

        def warn(code, field, value):
            warnings.append(Problem(code, row=row, field=field, value=str(value)))  # noqa: B023

        if change["action"] == "created":
            similar = bare.get(re.sub(r"[\s\-./]", "", change["key"]).upper().lstrip("0"))
            if similar:
                warn("similar_number", "article_number", f"{change['key']} / {similar}")
            if fields["unit"]["to"].strip().lower() not in _UNITS:
                warn("unusual_unit", "unit", fields["unit"]["to"])
        price, cost = change["_values"].get("unit_price"), change["_values"].get("purchase_price")
        if price and cost and cost > price:
            warn("cost_over_price", "purchase_price", plain_value(cost))
        for name in ("unit_price", "purchase_price"):
            old = getattr(change["_part"], name) if change["_part"] is not None else None
            new = change["_values"].get(name)
            if old and new and (new >= old * PRICE_JUMP or new * PRICE_JUMP <= old):
                warn("price_jump", name, f"{plain_value(old)} / {plain_value(new)}")
    return warnings


# -------------------------
# Check and save
# -------------------------

_BROKEN = re.compile("\ufffd|Ã[¤¥¶„…–]|Â ")


def _broken_text(rows: list[tuple[int, dict]]) -> list[Problem]:
    """Letters that were lost when the file was saved with another
    encoding than it says."""
    return [Problem("broken_letters", row=row, field=name, value=value[:100])
            for row, values in rows for name, value in values.items()
            if isinstance(value, str) and _BROKEN.search(value)]


def _corrected(table: Table, mapping: dict[str, str], corrections: dict[int, dict[str, str]]) -> None:
    """The user's corrections put in the cells of their rows."""
    if not corrections:
        return
    lines = {line: index for index, (line, _) in enumerate(table.rows)}
    for line, values in corrections.items():
        if line not in lines or any(name not in mapping for name in values):
            raise HTTPException(status_code=422, detail=UNKNOWN_CORRECTION)
        cells = list(table.rows[lines[line]][1])
        for name, text in values.items():
            cells[table.headers.index(mapping[name])] = text.strip() or None
        table.rows[lines[line]] = (line, cells)


def _expected(before: dict, plan: list[dict], balances: dict[uuid.UUID, Decimal]) -> dict:
    """What the stock should be after the import, from what it was and
    what the plan does: number of articles, units and purchase value."""
    def worth(quantity: Decimal, price: Decimal | None) -> Decimal:
        return (quantity * (price or 0)).quantize(Decimal("0.01"), ROUND_HALF_UP)

    parts, quantity, value = before["parts"], before["quantity"], before["value"]
    for change in plan:
        if change["action"] == "unchanged":
            continue
        part, new = change["_part"], change.get("_quantity", Decimal("0"))
        # Read before the plan is carried out.
        old_price = part.purchase_price if part is not None else None
        price = change["_values"].get("purchase_price", old_price)
        held = balances.get(part.id, Decimal("0")) if part is not None else Decimal("0")
        parts += part is None
        quantity += new
        value += worth(held + new, price) - worth(held, old_price)
    return {"parts": parts, "quantity": quantity, "value": value}


def run(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, entity: str, content: bytes,
        mapping: dict[str, str | None], save: bool, file_name: str | None = None, *,
        exclude: set[int] | None = None, corrections: dict[int, dict[str, str]] | None = None,
        again: bool = False, system: str | None = None, all_problems: bool = False,
        supplier_id: uuid.UUID | None = None) -> dict:
    """Steps 2 and 3: what the file does with these columns; saved only
    when `save` and nothing is wrong. `exclude`: the lines of the file the
    user leaves out. `corrections`: new texts per line and field. `again`:
    the user knows that the same file has been imported before.
    `supplier_id`: whose price file it is, for "prices"."""
    table = read_table(content)
    chosen = check_mapping(table, entity, mapping)
    _corrected(table, chosen, corrections or {})
    skipped = [(line, cells) for line, cells in table.rows if line in (exclude or set())]
    total = len(table.rows)
    table.rows = [(line, cells) for line, cells in table.rows if line not in (exclude or set())]
    problems: list[Problem] = []
    rows = _rows(table, entity, chosen, problems)
    warnings = _broken_text(rows)
    extra: dict = {}
    owners: list[dict] = []
    prices: dict | None = None
    supplier = None
    if entity == "prices":
        supplier = db.scalar(select(SupplierDB).where(
            SupplierDB.id == supplier_id, SupplierDB.tenant_id == tenant_id, SupplierDB.archived_at.is_(None)))
        if supplier is None:
            raise HTTPException(status_code=422, detail=NO_SUPPLIER)
    try:
        if save:
            setup_runs.one_at_a_time(db, tenant_id)
        earlier = setup_runs.earlier_import(db, tenant_id, entity, content)
        if save and earlier is not None and not again:
            raise conflict(ALREADY_IMPORTED)
        if entity == "parts":
            plan, extra = _plan_setup_parts(db, tenant_id, rows, problems, lock=save)
            warnings += _part_warnings(db, tenant_id, plan)
        elif entity == "prices":
            if save:
                claim_all_codes(db, tenant_id)
            plan, prices = supplier_prices.plan(db, tenant_id, rows, problems, warnings, supplier, lock=save)
        elif entity == "customers":
            plan = _plan_customers(db, tenant_id, rows, problems, lock=save)
        else:
            plan, owners = _plan_machines(db, tenant_id, rows, problems, lock=save)
        counts = Counter(change["action"] for change in plan)
        problems.sort(key=lambda item: (item.row or 0, item.field or ""))
        warnings.sort(key=lambda item: (item.row or 0, item.field or ""))
        result = {
            "entity": entity,
            "rows": total,
            "created": counts["created"],
            "updated": counts["updated"] + counts["linked"],
            "unchanged": counts["unchanged"],
            "skipped": len(skipped),
            "corrected": len(corrections or {}),
            "errors": len(problems),
            "error_rows": sorted({problem.row for problem in problems if problem.row}),
            "problems": [problem.as_dict() for problem in (problems if all_problems else problems[:MAX_PROBLEMS])],
            "warning_count": len(warnings),
            "warnings": [warning.as_dict() for warning in (warnings if all_problems else warnings[:MAX_WARNINGS])],
            "examples": [
                {key: value for key, value in change.items() if not key.startswith("_")}
                for change in plan if change["action"] != "unchanged"
            ][:MAX_EXAMPLES],
            "new_customers": [owner["name"] for owner in owners][:MAX_EXAMPLES],
            "new_suppliers": list(extra.get("suppliers", {}).values())[:MAX_EXAMPLES],
            "new_locations": list(extra.get("locations", {}))[:MAX_EXAMPLES],
            "opening_balances": extra.get("opening", 0),
            "balances_kept": extra.get("kept", 0),
            "already_imported": earlier,
            "prices": prices,
            "saved": False,
            "run_id": None,
            "control": None,
        }
        if not save or problems:
            db.rollback()
            return result

        changes = setup_runs.Changes()
        before = setup_runs.totals(db, tenant_id, entity)
        if entity in ("parts", "prices"):
            expected = _expected(before, plan, setup_runs.balances(db, tenant_id, [
                change["_part"].id for change in plan
                if change["_part"] is not None and change["action"] != "unchanged"
            ]))
            if entity == "parts":
                _apply_setup_parts(db, tenant_id, user_id, plan, extra, changes.add)
            else:
                supplier_prices.apply(db, tenant_id, user_id, plan, supplier, changes.add)
        elif entity == "customers":
            old = {id(change): {name: getattr(change["_customer"], name) for name in change["fields"]}
                   if change["_customer"] else {} for change in plan}
            expected = {"customers": before["customers"] + counts["created"]}
            _apply_customers(db, tenant_id, plan)
            _record(changes, "customer", "_customer", plan, old)
        else:
            old = {id(change): {name: getattr(change["_machine"], name) for name in change["fields"]}
                   if change["_machine"] else {} for change in plan}
            expected = {"machines": before["machines"] + counts["created"],
                        "customers": before["customers"] + len(owners)}
            _apply_machines(db, tenant_id, plan, owners)
            for owner in owners:
                customer = owner["_customer"]
                changes.add("customer", customer.id, customer.name, True,
                            {"name": (None, customer.name), "customer_number": (None, customer.customer_number)})
            _record(changes, "machine", "_machine", plan, old)
        control = setup_runs.control(before, expected, setup_runs.totals(db, tenant_id, entity))
        run_id = setup_runs.save(
            db, tenant_id, user_id, entity=entity, system=system or recognise(table)["source"] or "other",
            supplier_name=supplier.name if supplier else None,
            file_name=file_name, content=content, mapping=chosen, control=control, changes=changes,
            counts={name: result[name] for name in (
                "rows", "created", "updated", "unchanged", "skipped", "corrected", "opening_balances",
                "balances_kept")}
            | {"new_customers": len(owners), "new_suppliers": len(extra.get("suppliers", {})),
               "new_locations": len(extra.get("locations", {})), "warnings": len(warnings)},
            skipped={"headers": table.headers, "rows": [[line, *cells] for line, cells in skipped]} if skipped else None,
        )
        record(db, AuditAction.SETUP_IMPORTED, tenant_id=tenant_id, actor_id=user_id,
               entity_type="setup_import", entity_id=run_id,
               details={"entity": entity, **({"supplier": supplier.name} if supplier else {}), "file_name": (file_name or "")[:255], "rows": result["rows"],
                        "created": result["created"], "updated": result["updated"], "skipped": len(skipped),
                        "new_customers": len(owners), "opening_balances": result["opening_balances"]})
        db.commit()
        return {**result, "saved": True, "run_id": str(run_id), "control": control}
    except (IntegrityError, OperationalError) as error:
        db.rollback()
        if isinstance(error, OperationalError) and sqlstate(error) not in CONCURRENCY_SQLSTATES:
            raise
        raise conflict(CHANGED_DURING_IMPORT) from error
    except Exception:
        db.rollback()
        raise


def _record(changes: "setup_runs.Changes", kind: str, key: str, plan: list[dict], old: dict[int, dict]) -> None:
    """The customers or machines of a carried out plan, for the run."""
    for change in plan:
        if change["action"] == "unchanged":
            continue
        thing, new = change[key], change["action"] == "created"
        names = [name for name in change["_values"] if hasattr(thing, name)] if new else list(change["fields"])
        if kind == "machine" and new:
            names.append("customer_id")
        was = old[id(change)]
        changes.add(kind, thing.id, " ".join(part for part in (change["key"], change["name"]) if part), new,
                    {name: (was.get(name), getattr(thing, name)) for name in names})


def field_names() -> dict[str, list[dict]]:
    return {entity: [{"name": item.field.name, "required": item.required} for item in fields]
            for entity, fields in SETUP_FIELDS.items()}

