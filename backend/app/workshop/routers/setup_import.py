"""Lägg upp lagret: the company's own lists of articles, customers and
machines read in (setup_import.py), the history of it, undoing one and
taking the lists out again (setup_runs.py). Articles need MANAGE_PARTS (stock and
administrators); customers and machines MANAGE_REGISTRY (office and
administrators)."""

import json
import uuid

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.security.permissions import Permission, has_permission
from app.workshop import setup_import, setup_runs
from app.workshop.dependencies import WorkshopActor, require_workshop_permission
from app.workshop.downloads import attachment
from app.workshop.price_access import WorkshopRoute


router = APIRouter(prefix="/setup-import", route_class=WorkshopRoute)

setup_user = require_workshop_permission(Permission.MANAGE_PARTS, Permission.MANAGE_REGISTRY)

Entity = Literal["parts", "customers", "machines", "prices"]
System = Literal["pyramid", "winbas", "fortnox", "other"]
_NEEDS = {"parts": Permission.MANAGE_PARTS, "customers": Permission.MANAGE_REGISTRY,
          "machines": Permission.MANAGE_REGISTRY, "prices": Permission.MANAGE_PARTS}


def _allowed(actor: WorkshopActor) -> list[str]:
    return [entity for entity in setup_import.ALL_ENTITIES if has_permission(actor.role, _NEEDS[entity])]


def _check_entity(actor: WorkshopActor, entity: str) -> None:
    if entity not in _allowed(actor):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")


def _mapping(text: str) -> dict[str, str | None]:
    try:
        value = json.loads(text)
    except ValueError as error:
        raise HTTPException(status_code=422, detail="The column choice is not valid JSON") from error
    if not isinstance(value, dict) or not all(
        isinstance(key, str) and (item is None or isinstance(item, str)) for key, item in value.items()
    ):
        raise HTTPException(status_code=422, detail="The column choice must map each field to a column name")
    return value


@router.get("/fields")
def fields(actor: WorkshopActor = Depends(setup_user)):
    """The fields of each list, and which lists this user may read in."""
    return {"fields": setup_import.field_names(), "allowed": _allowed(actor)}


@router.post("/read")
def read_file(
    file: UploadFile = File(description="An Excel workbook (.xlsx) or a CSV file, at most 50 MB"),
    actor: WorkshopActor = Depends(setup_user),
):
    """The file's columns, its first rows, what list it most likely is and
    the suggested column for every field. Nothing is saved."""
    content = file.file.read(setup_import.MAX_FILE_BYTES + 1)
    result = setup_import.describe(content)
    allowed = _allowed(actor)
    if result["entity"] not in allowed:
        result["entity"] = allowed[0]
    return result


def _lines(text: str) -> set[int]:
    try:
        value = json.loads(text)
    except ValueError as error:
        raise HTTPException(status_code=422, detail="The rows to leave out are not valid JSON") from error
    if not isinstance(value, list) or not all(type(line) is int for line in value):
        raise HTTPException(status_code=422, detail="The rows to leave out must be a list of row numbers")
    return set(value)


def _corrections(text: str) -> dict[int, dict[str, str]]:
    try:
        value = json.loads(text)
        lines = {int(line): fields for line, fields in value.items()}
    except (ValueError, AttributeError) as error:
        raise HTTPException(status_code=422, detail="The corrections are not valid JSON") from error
    if not all(isinstance(fields, dict) and all(isinstance(each, str) and len(each) <= 2000
                                                for each in fields.values()) for fields in lines.values()):
        raise HTTPException(status_code=422, detail="The corrections must map each row to its new values")
    return lines


FileField = File(description="The same file as in read")
MappingField = Form(description='JSON: {"field": "column name"}')
ExcludeField = Form(default="[]", description="JSON: the rows of the file to leave out, e.g. [4, 17]")
SupplierField = Form(default=None, description="Whose price file it is, for prices")
CorrectionsField = Form(default="{}", description='JSON: new values by row, e.g. {"4": {"unit_price": "12,50"}}')


@router.post("/check")
def check_file(
    file: UploadFile = FileField,
    entity: Entity = Form(),
    mapping: str = MappingField,
    exclude: str = ExcludeField,
    corrections: str = CorrectionsField,
    all_problems: bool = Form(default=False, description="Every error and warning, for the error report"),
    supplier_id: uuid.UUID | None = SupplierField,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(setup_user),
):
    """What saving would do: new, changed and unchanged rows, every error
    and what looks odd. Nothing is saved."""
    _check_entity(actor, entity)
    content = file.file.read(setup_import.MAX_FILE_BYTES + 1)
    return setup_import.run(db, actor.tenant_id, actor.user_id, entity, content, _mapping(mapping), False,
                            file.filename, exclude=_lines(exclude), corrections=_corrections(corrections),
                            all_problems=all_problems, supplier_id=supplier_id)


@router.post("/save")
def save_file(
    file: UploadFile = FileField,
    entity: Entity = Form(),
    mapping: str = MappingField,
    exclude: str = ExcludeField,
    corrections: str = CorrectionsField,
    again: bool = Form(default=False, description="Import the file although it has been imported before"),
    system: System | None = Form(default=None, description="The system the file comes from"),
    supplier_id: uuid.UUID | None = SupplierField,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(setup_user),
):
    """The same as check, saved, when no row has an error. With any error
    nothing is saved and `saved` is false. A file that has already been
    imported is refused (409) unless `again`."""
    _check_entity(actor, entity)
    content = file.file.read(setup_import.MAX_FILE_BYTES + 1)
    return setup_import.run(db, actor.tenant_id, actor.user_id, entity, content, _mapping(mapping), True,
                            file.filename, exclude=_lines(exclude), corrections=_corrections(corrections),
                            again=again, system=system, supplier_id=supplier_id)


@router.get("/runs")
def list_runs(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(setup_user),
):
    """The imports of the lists this user may read in, latest first."""
    return setup_runs.list_runs(db, actor.tenant_id, _allowed(actor), limit, offset)


@router.get("/runs/{run_id}")
def get_run(
    run_id: uuid.UUID,
    outcome: Literal["undone", "zeroed", "kept"] | None = None,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(setup_user),
):
    """One import with the stock before and after and its first 100
    changes; `outcome` picks those an undo left alone, for example."""
    return setup_runs.get_run(db, actor.tenant_id, run_id, _allowed(actor), outcome=outcome)


@router.get("/runs/{run_id}/skipped.csv", response_class=Response)
def get_skipped(run_id: uuid.UUID, db: Session = Depends(get_db), actor: WorkshopActor = Depends(setup_user)):
    """The rows the user left out of the import, to correct and read in
    later."""
    content, name = setup_runs.skipped_file(db, actor.tenant_id, run_id, _allowed(actor))
    return attachment(content, "text/csv; charset=utf-8", name)


@router.post("/runs/{run_id}/undo-check")
def check_undo(run_id: uuid.UUID, db: Session = Depends(get_db), actor: WorkshopActor = Depends(setup_user)):
    """What undoing the import would do, and what would be kept since it
    has been changed or used. Nothing is saved."""
    return setup_runs.undo(db, actor.tenant_id, actor.user_id, run_id, _allowed(actor), save=False)


@router.post("/runs/{run_id}/undo")
def undo_run(run_id: uuid.UUID, db: Session = Depends(get_db), actor: WorkshopActor = Depends(setup_user)):
    """Undo the import: what is still as it left it goes back, the rest is
    kept."""
    return setup_runs.undo(db, actor.tenant_id, actor.user_id, run_id, _allowed(actor), save=True)


@router.get("/export/{entity}.{file_format}", response_class=Response)
def export_list(
    entity: Literal["parts", "customers", "machines"],
    file_format: Literal["csv", "xlsx"],
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(setup_user),
):
    """The company's own list as it is now, to take elsewhere or read in
    again."""
    _check_entity(actor, entity)
    content, media_type, name = setup_runs.export(db, actor.tenant_id, entity, file_format)
    return attachment(content, media_type, name)
