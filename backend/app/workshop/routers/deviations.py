"""Avvikelser: what does not add up, and what was decided about it."""

import uuid

from typing import Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.workshop import schemas
from app.workshop.dependencies import WorkshopActor, invoicer, price_viewer
from app.workshop.deviations import service
from app.workshop.price_access import WorkshopRoute


router = APIRouter(prefix="/deviations", route_class=WorkshopRoute)

# The page holds amounts, so it is for roles that see prices; the service
# checks who may do what with each kind.


@router.get("", response_model=schemas.DeviationList)
def get_deviations(
    view: Literal["todo", "info", "done"] = "todo",
    group: str | None = Query(default=None, max_length=40),
    severity: schemas.DeviationSeverity | None = None,
    search: str | None = Query(default=None, max_length=100),
    work_order_id: uuid.UUID | None = None,
    part_id: uuid.UUID | None = None,
    mine: bool = False,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(price_viewer),
):
    """What is found now, the most severe first, with the number in each
    group. Looks through the stock and the finished orders first."""
    if work_order_id is not None:
        service.sync_order(db, actor.tenant_id, work_order_id)
    elif offset == 0:
        service.sync(db, actor.tenant_id)
    return service.listed(db, actor, view=view, group=group, severity=severity, search=search,
                          work_order_id=work_order_id, part_id=part_id, mine=mine, limit=limit, offset=offset)


@router.post("", response_model=schemas.DeviationDetail, status_code=status.HTTP_201_CREATED)
def report_deviation(
    data: schemas.DeviationReport,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(price_viewer),
):
    return service.report(db, actor, data)


@router.get("/{deviation_id}", response_model=schemas.DeviationDetail)
def get_deviation(
    deviation_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(price_viewer),
):
    return service.detail(db, actor, deviation_id)


@router.patch("/{deviation_id}", response_model=schemas.DeviationDetail)
def change_deviation(
    deviation_id: uuid.UUID,
    data: schemas.DeviationChange,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(price_viewer),
):
    return service.change(db, actor, deviation_id, data)


@router.post("/{deviation_id}/comments", response_model=schemas.DeviationDetail)
def comment_deviation(
    deviation_id: uuid.UUID,
    data: schemas.DeviationComment,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(price_viewer),
):
    return service.comment(db, actor, deviation_id, data.comment)


@router.post("/{deviation_id}/status", response_model=schemas.DeviationDetail)
def decide_deviation(
    deviation_id: uuid.UUID,
    data: schemas.DeviationDecide,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(price_viewer),
):
    """Investigate, resolve, dismiss or open again. Changes no stock and
    no invoice."""
    return service.decide(db, actor, deviation_id, data)


@router.post("/{deviation_id}/recount", response_model=schemas.DeviationDetail)
def request_recount(
    deviation_id: uuid.UUID,
    data: schemas.DeviationRecount | None = None,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(price_viewer),
):
    """Flag the part for the next count of flagged articles."""
    return service.request_recount(db, actor, deviation_id, data.comment if data else None)


@router.post("/{deviation_id}/material", response_model=schemas.DeviationDetail)
def add_missing_material(
    deviation_id: uuid.UUID,
    data: schemas.DeviationMaterial,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(invoicer),
):
    """Book the missing material on the completed order, on a person's
    word: from the stock and onto the invoice, or at 0 kr."""
    return service.add_material(db, actor, deviation_id, data)
