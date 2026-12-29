import uuid

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.workshop import insights, labels, reports, schemas
from app.workshop.dependencies import WorkshopActor, invoicer, price_viewer, viewer
from app.workshop.downloads import attachment
from app.workshop.price_access import WorkshopRoute


router = APIRouter(prefix="/reports", route_class=WorkshopRoute)


@router.get("/stock-value.{file_format}", response_class=Response)
def get_stock_value(
    file_format: Literal["csv", "xlsx"],
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(price_viewer),
):
    """The stock value list: every balance at the part's purchase and
    sales price as they are now."""
    content, media_type, name = reports.stock_value_file(db, actor.tenant_id, file_format)
    return attachment(content, media_type, name)


@router.get("/movements.{file_format}", response_class=Response)
def get_movements(
    file_format: Literal["csv", "xlsx"],
    date_from: date = Query(alias="from"),
    date_to: date = Query(alias="to"),
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(price_viewer),
):
    """Every stock movement in the period (at most a year), as the ledger
    holds it."""
    content, media_type, name = reports.movements_file(db, actor.tenant_id, date_from, date_to, file_format)
    return attachment(content, media_type, name)


@router.get("/slow-movers.{file_format}", response_class=Response)
def get_slow_movers(
    file_format: Literal["csv", "xlsx"],
    months: int = Query(default=12, ge=1, le=60),
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(price_viewer),
):
    """Parts in stock with no withdrawal for `months` months."""
    content, media_type, name = reports.slow_movers_file(db, actor.tenant_id, months, file_format)
    return attachment(content, media_type, name)


@router.get("/shrinkage", response_model=schemas.ShrinkageReport)
def get_shrinkage(
    date_from: date = Query(alias="from"),
    date_to: date = Query(alias="to"),
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(price_viewer),
):
    """Oil and other goods that go missing: per part, what went to jobs and
    to the workshop's own use, and what the counts found missing."""
    return reports.shrinkage(db, actor.tenant_id, date_from, date_to)


@router.get("/insights", response_model=schemas.KeyFigures)
def get_insights(
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(price_viewer),
):
    """The company's key figures now. What may be missing on invoices is
    told only to whoever invoices."""
    return insights.key_figures(db, actor)


@router.get("/value", response_model=schemas.ValueReport)
def get_value_report(
    months: int = Query(default=12, ge=1, le=36),
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(invoicer),
):
    """What the app has found over the last months and what became of it."""
    return insights.value_report(db, actor.tenant_id, months)


@router.get("/labels/parts.pdf", response_class=Response)
def get_part_labels(
    part_id: list[uuid.UUID] = Query(min_length=1, max_length=labels.MAX_LABELS),
    copies: int = Query(default=1, ge=1, le=50),
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    """Labels for parts on an A4 sheet of 3 x 8."""
    return attachment(labels.part_labels(db, actor.tenant_id, part_id, copies), "application/pdf", "etiketter-artiklar.pdf")


@router.get("/labels/locations.pdf", response_class=Response)
def get_location_labels(
    location_id: list[uuid.UUID] = Query(min_length=1, max_length=labels.MAX_LABELS),
    copies: int = Query(default=1, ge=1, le=50),
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    """Shelf labels: the location code as a barcode for counting."""
    return attachment(labels.location_labels(db, actor.tenant_id, location_id, copies), "application/pdf",
                      "etiketter-platser.pdf")
