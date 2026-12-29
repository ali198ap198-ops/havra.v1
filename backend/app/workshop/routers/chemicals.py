"""Kemikalieregistret. Everyone in the workshop may read it, technicians
too: they are the ones who handle the products. Changing it takes the
permission to manage articles."""

import uuid

from datetime import date
from pathlib import PurePath

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.workshop import chemicals, schemas
from app.workshop.dependencies import WorkshopActor, parts_manager, viewer
from app.workshop.downloads import attachment
from app.workshop.price_access import WorkshopRoute


router = APIRouter(prefix="/chemicals", route_class=WorkshopRoute)


@router.get("", response_model=list[schemas.ChemicalResponse])
def get_chemicals(db: Session = Depends(get_db), actor: WorkshopActor = Depends(viewer)):
    return chemicals.listed(db, actor.tenant_id)


@router.post("", response_model=schemas.ChemicalResponse, status_code=status.HTTP_201_CREATED)
def add_chemical(data: schemas.ChemicalCreate, db: Session = Depends(get_db), actor: WorkshopActor = Depends(parts_manager)):
    return chemicals.add(db, actor.tenant_id, actor.user_id, data)


@router.get("/{chemical_id}", response_model=schemas.ChemicalResponse)
def get_chemical(chemical_id: uuid.UUID, db: Session = Depends(get_db), actor: WorkshopActor = Depends(viewer)):
    return chemicals.detail(db, actor.tenant_id, chemical_id)


@router.patch("/{chemical_id}", response_model=schemas.ChemicalResponse)
def change_chemical(
    chemical_id: uuid.UUID, data: schemas.ChemicalUpdate, db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(parts_manager),
):
    return chemicals.change(db, actor.tenant_id, actor.user_id, chemical_id, data)


@router.delete("/{chemical_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_chemical(chemical_id: uuid.UUID, db: Session = Depends(get_db), actor: WorkshopActor = Depends(parts_manager)):
    """Out of the register; the article, the sheets and the history stay."""
    chemicals.archive(db, actor.tenant_id, actor.user_id, chemical_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{chemical_id}/sheets", response_model=schemas.ChemicalResponse, status_code=status.HTTP_201_CREATED)
def add_sheet(
    chemical_id: uuid.UUID,
    file: UploadFile = File(description="The safety data sheet as a PDF, at most 20 MB"),
    version_date: date = Form(description="The date in the sheet"),
    source: str = Form(min_length=1, max_length=300, pattern=r"\S", description="Where it was fetched"),
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(parts_manager),
):
    # One byte more than allowed is enough to tell that it is too large.
    content = file.file.read(chemicals.MAX_SHEET_BYTES + 1)
    name = PurePath((file.filename or "").replace("\\", "/")).name[-200:] or "sakerhetsdatablad.pdf"
    return chemicals.add_sheet(db, actor.tenant_id, actor.user_id, chemical_id, content=content, file_name=name,
                               version_date=version_date, source=source.strip())


@router.get("/{chemical_id}/sheets/{sheet_id}", response_class=Response)
def get_sheet(
    chemical_id: uuid.UUID, sheet_id: uuid.UUID, db: Session = Depends(get_db), actor: WorkshopActor = Depends(viewer),
):
    content, name = chemicals.sheet_file(db, actor.tenant_id, chemical_id, sheet_id)
    return attachment(content, "application/pdf", name)


@router.post("/{chemical_id}/verify", response_model=schemas.ChemicalResponse)
def verify_chemical(
    chemical_id: uuid.UUID, data: schemas.ChemicalVerify, db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(parts_manager),
):
    """What a person has read in the newest sheet: pictograms, storage and
    protection. Nothing is filled in by the app."""
    return chemicals.verify(db, actor.tenant_id, actor.user_id, chemical_id, data)
