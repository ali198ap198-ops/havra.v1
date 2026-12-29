"""Kemikalieregistret: the articles that are chemical products, their
safety data sheets, and what a person has read in them.

The app never says anything about a chemical by itself. Hazard
pictograms, storage and protection are written in by a person from the
newest sheet, and are marked as old when a newer sheet comes. The register
helps to keep track; it is no proof that any law is followed.
"""

import hashlib
import os
import uuid

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import AuditAction, record
from app.core.config import settings
from app.workshop.common import commit, conflict, not_found, now
from app.workshop.locations_service import path_names
from app.workshop.lots import today
from app.workshop.models import (
    ChemicalDB,
    ChemicalSheetDB,
    PartDB,
    StockBalanceDB,
    StockLocationDB,
    StockLotBalanceDB,
    StockLotDB,
)


MAX_SHEET_BYTES = 20 * 1024 * 1024
# "Soon", for a batch's date and for the date to look for a newer sheet.
SOON = timedelta(days=30)

NOT_A_PDF = "The safety data sheet must be a PDF"
SHEET_TOO_LARGE = "The safety data sheet is larger than 20 MB"
SHEET_KNOWN = "This file is already in the chemical's history"
SHEET_IN_FUTURE = "The date of the sheet is in the future"
ALREADY_THERE = "The article is already in the chemical register"
NEWER_SHEET = "There is a newer safety data sheet. Read that one."


def sheet_dir(tenant_id: uuid.UUID) -> Path:
    return settings.STORAGE_DIR / "chemical-sheets" / str(tenant_id)


def _get(db: Session, tenant_id: uuid.UUID, chemical_id: uuid.UUID, lock: bool = False) -> ChemicalDB:
    query = select(ChemicalDB).where(ChemicalDB.tenant_id == tenant_id, ChemicalDB.id == chemical_id)
    found = db.scalar(query.with_for_update() if lock else query)
    if found is None:
        raise not_found("Chemical not found")
    return found


# -------------------------
# Reading
# -------------------------

def _attention(chemical: ChemicalDB, current: ChemicalSheetDB | None, dates: list[date]) -> list[str]:
    """What somebody should do something about, the most urgent first."""
    day = today()
    found = []
    if any(each < day for each in dates):
        found.append("expired")
    if current is None:
        found.append("no_sheet")
    elif chemical.verified_sheet_id != current.id:
        found.append("not_read")
    if chemical.review_due is not None and chemical.review_due <= day + SOON:
        found.append("review_due" if chemical.review_due <= day else "review_soon")
    if any(day <= each <= day + SOON for each in dates):
        found.append("expiring")
    return found


def listed(db: Session, tenant_id: uuid.UUID, chemical_id: uuid.UUID | None = None) -> list[dict]:
    query = (select(ChemicalDB, PartDB).join(PartDB, PartDB.id == ChemicalDB.part_id)
             .where(ChemicalDB.tenant_id == tenant_id, PartDB.tenant_id == tenant_id))
    query = query.where(ChemicalDB.archived_at.is_(None) if chemical_id is None else ChemicalDB.id == chemical_id)
    rows = db.execute(query.order_by(PartDB.name, PartDB.article_number)).all()
    if not rows:
        return []
    part_ids = [part.id for _, part in rows]
    sheets: dict[uuid.UUID, list[ChemicalSheetDB]] = defaultdict(list)
    for sheet in db.scalars(
        select(ChemicalSheetDB).where(ChemicalSheetDB.tenant_id == tenant_id,
                                      ChemicalSheetDB.chemical_id.in_([chemical.id for chemical, _ in rows]))
        .order_by(ChemicalSheetDB.version_date.desc(), ChemicalSheetDB.uploaded_at.desc())
    ):
        sheets[sheet.chemical_id].append(sheet)
    paths = path_names(list(db.scalars(select(StockLocationDB).where(StockLocationDB.tenant_id == tenant_id))))
    places: dict[uuid.UUID, list[dict]] = defaultdict(list)
    for balance in db.scalars(select(StockBalanceDB).where(
            StockBalanceDB.tenant_id == tenant_id, StockBalanceDB.part_id.in_(part_ids), StockBalanceDB.quantity != 0)):
        places[balance.part_id].append({"location_id": balance.location_id, "location": paths.get(balance.location_id, ""),
                                        "quantity": balance.quantity})
    lots: dict[uuid.UUID, list[dict]] = defaultdict(list)
    for lot, balance in db.execute(
        select(StockLotDB, StockLotBalanceDB).join(StockLotBalanceDB, StockLotBalanceDB.lot_id == StockLotDB.id)
        .where(StockLotDB.tenant_id == tenant_id, StockLotDB.part_id.in_(part_ids), StockLotBalanceDB.quantity > 0)
        .order_by(StockLotDB.best_before.asc().nulls_last(), StockLotDB.number)
    ):
        lots[lot.part_id].append({"lot_id": lot.id, "number": lot.number, "best_before": lot.best_before,
                                  "location": paths.get(balance.location_id, ""), "quantity": balance.quantity})
    result = []
    for chemical, part in rows:
        history = sheets[chemical.id]
        current = history[0] if history else None
        result.append({
            "id": chemical.id, "part_id": part.id, "article_number": part.article_number, "name": part.name,
            "unit": part.unit, "manufacturer": chemical.manufacturer, "notes": chemical.notes,
            "review_due": chemical.review_due, "pictograms": chemical.pictograms, "storage_info": chemical.storage_info,
            "protective_equipment": chemical.protective_equipment, "verified_sheet_id": chemical.verified_sheet_id,
            "verified_by": chemical.verified_by, "verified_at": chemical.verified_at, "archived_at": chemical.archived_at,
            "quantity": sum((each["quantity"] for each in places[part.id]), Decimal("0")),
            "places": sorted(places[part.id], key=lambda each: each["location"]), "lots": lots[part.id],
            "sheets": history, "current_sheet_id": current.id if current else None,
            "attention": _attention(chemical, current, [each["best_before"] for each in lots[part.id] if each["best_before"]]),
        })
    return result


def detail(db: Session, tenant_id: uuid.UUID, chemical_id: uuid.UUID) -> dict:
    found = listed(db, tenant_id, chemical_id)
    if not found:
        raise not_found("Chemical not found")
    return found[0]


def sheet_file(db: Session, tenant_id: uuid.UUID, chemical_id: uuid.UUID, sheet_id: uuid.UUID) -> tuple[bytes, str]:
    sheet = db.scalar(select(ChemicalSheetDB).where(
        ChemicalSheetDB.tenant_id == tenant_id, ChemicalSheetDB.chemical_id == chemical_id, ChemicalSheetDB.id == sheet_id))
    path = sheet_dir(tenant_id) / sheet.stored_name if sheet else None
    if path is None or not path.is_file():
        raise not_found("Safety data sheet not found")
    return path.read_bytes(), sheet.file_name


# -------------------------
# Changing
# -------------------------

def _log(db: Session, action: AuditAction, chemical: ChemicalDB, user_id: uuid.UUID, **details) -> None:
    part = db.get(PartDB, chemical.part_id)
    record(db, action, tenant_id=chemical.tenant_id, actor_id=user_id, entity_type="chemical", entity_id=chemical.id,
           details={"article_number": part.article_number, "name": part.name, **details})


def add(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, data) -> dict:
    try:
        # The part's row is held, so two people cannot add it at once.
        if db.scalar(select(PartDB.id).where(PartDB.tenant_id == tenant_id, PartDB.id == data.part_id).with_for_update()) is None:
            raise not_found("Part not found")
        chemical = db.scalar(select(ChemicalDB).where(ChemicalDB.tenant_id == tenant_id, ChemicalDB.part_id == data.part_id))
        if chemical is not None and chemical.archived_at is None:
            raise conflict(ALREADY_THERE)
        if chemical is None:
            chemical = ChemicalDB(id=uuid.uuid4(), tenant_id=tenant_id, part_id=data.part_id, created_by=user_id, pictograms=[])
            db.add(chemical)
        # Added again: its sheets are still there.
        chemical.archived_at = None
        chemical.manufacturer = data.manufacturer or chemical.manufacturer
        db.flush()
        _log(db, AuditAction.CHEMICAL_ADDED, chemical, user_id)
        commit(db)
        return detail(db, tenant_id, chemical.id)
    except Exception:
        db.rollback()
        raise


def change(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, chemical_id: uuid.UUID, data) -> dict:
    try:
        chemical = _get(db, tenant_id, chemical_id, lock=True)
        changes = {}
        for name in data.model_fields_set:
            before, after = getattr(chemical, name), getattr(data, name)
            if before != after:
                changes[name] = {"from": str(before) if before is not None else None,
                                 "to": str(after) if after is not None else None}
                setattr(chemical, name, after)
        if changes:
            _log(db, AuditAction.CHEMICAL_CHANGED, chemical, user_id, changes=changes)
        commit(db)
        return detail(db, tenant_id, chemical_id)
    except Exception:
        db.rollback()
        raise


def archive(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, chemical_id: uuid.UUID) -> None:
    """Out of the register. The article and the sheets are kept."""
    try:
        chemical = _get(db, tenant_id, chemical_id, lock=True)
        if chemical.archived_at is None:
            chemical.archived_at = now()
            _log(db, AuditAction.CHEMICAL_ARCHIVED, chemical, user_id)
        commit(db)
    except Exception:
        db.rollback()
        raise


def add_sheet(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, chemical_id: uuid.UUID, *, content: bytes,
              file_name: str, version_date: date, source: str) -> dict:
    if len(content) > MAX_SHEET_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail=SHEET_TOO_LARGE)
    # A PDF begins with its mark within the first kilobyte and has an end.
    if b"%PDF-" not in content[:1024] or b"%%EOF" not in content[-2048:]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=NOT_A_PDF)
    if version_date > today():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=SHEET_IN_FUTURE)
    stored = None
    try:
        chemical = _get(db, tenant_id, chemical_id, lock=True)
        digest = hashlib.sha256(content).hexdigest()
        if db.scalar(select(ChemicalSheetDB.id).where(ChemicalSheetDB.chemical_id == chemical.id, ChemicalSheetDB.sha256 == digest)):
            raise conflict(SHEET_KNOWN)
        stored = _write(tenant_id, content)
        db.add(ChemicalSheetDB(tenant_id=tenant_id, chemical_id=chemical.id, version_date=version_date, source=source,
                               file_name=file_name, stored_name=stored.name, file_size=len(content), sha256=digest,
                               uploaded_by=user_id))
        _log(db, AuditAction.CHEMICAL_SHEET_ADDED, chemical, user_id, file_name=file_name, source=source,
             version_date=version_date.isoformat())
        commit(db)
    except Exception:
        db.rollback()
        if stored is not None:
            stored.unlink(missing_ok=True)
        raise
    return detail(db, tenant_id, chemical_id)


def _write(tenant_id: uuid.UUID, content: bytes) -> Path:
    """The file under a name of our own; whole or not at all."""
    directory = sheet_dir(tenant_id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{uuid.uuid4().hex}.pdf"
    temporary = path.with_name(f".{path.name}.partial")
    try:
        with open(temporary, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return path


def verify(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, chemical_id: uuid.UUID, data) -> dict:
    """What a person has read in the newest sheet. It takes the place of
    what was written from an earlier one."""
    try:
        chemical = _get(db, tenant_id, chemical_id, lock=True)
        current = detail(db, tenant_id, chemical_id)["current_sheet_id"]
        if current is None:
            raise not_found("Safety data sheet not found")
        if current != data.sheet_id:
            raise conflict(NEWER_SHEET)
        chemical.pictograms = sorted(data.pictograms)
        chemical.storage_info, chemical.protective_equipment = data.storage_info, data.protective_equipment
        chemical.review_due = data.review_due
        chemical.verified_sheet_id, chemical.verified_by, chemical.verified_at = current, user_id, now()
        _log(db, AuditAction.CHEMICAL_VERIFIED, chemical, user_id, sheet_id=str(current), pictograms=chemical.pictograms,
             storage_info=data.storage_info, protective_equipment=data.protective_equipment)
        commit(db)
        return detail(db, tenant_id, chemical_id)
    except Exception:
        db.rollback()
        raise
