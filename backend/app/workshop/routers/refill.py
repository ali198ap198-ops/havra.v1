"""Van levels and refill, planned parts of a job, and the pick list."""

import uuid

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.workshop import refill_service, schemas
from app.workshop.dependencies import WorkshopActor, parts_manager, planner, viewer
from app.workshop.price_access import WorkshopRoute


router = APIRouter(route_class=WorkshopRoute)


@router.get("/locations/{location_id}/levels", response_model=list[schemas.LocationLevelResponse])
def get_levels(
    location_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    """What the location (a service van) should carry, its stock and what
    to refill. Levels are set by those who manage parts (the warehouse)."""
    return refill_service.levels(db, actor.tenant_id, location_id)


@router.put("/locations/{location_id}/levels/{part_id}", response_model=list[schemas.LocationLevelResponse])
def put_level(
    location_id: uuid.UUID,
    part_id: uuid.UUID,
    data: schemas.LocationLevelUpdate,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(parts_manager),
):
    return refill_service.set_level(db, actor.tenant_id, actor.user_id, location_id, part_id,
                                    data.min_level, data.max_level)


@router.get("/locations/{location_id}/unused", response_model=list[schemas.UnusedPart])
def get_unused(
    location_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    """What lies in a van that neither its levels nor its technician's open
    jobs need, and where it belongs."""
    return refill_service.unused(db, actor.tenant_id, location_id)


@router.get("/work-orders/{work_order_id}/planned-parts", response_model=list[schemas.PlannedPartResponse])
def get_planned_parts(
    work_order_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    return refill_service.planned_parts(db, actor.tenant_id, work_order_id)


@router.put("/work-orders/{work_order_id}/planned-parts", response_model=list[schemas.PlannedPartResponse])
def put_planned_parts(
    work_order_id: uuid.UUID,
    data: schemas.PlannedPartsUpdate,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(planner),
):
    return refill_service.replace_planned_parts(
        db, actor.tenant_id, actor.user_id, work_order_id, [(line.part_id, line.quantity) for line in data.lines],
    )


@router.get("/pick-list", response_model=list[schemas.PickListJob])
def get_pick_list(
    day: date = Query(alias="date"),
    days: int = Query(default=1, ge=1, le=14, description="How many days from the date"),
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    """Open jobs planned on the day (or the days from it) with planned parts.
    The same goods are never promised to two jobs."""
    return refill_service.pick_list(db, actor.tenant_id, day, day + timedelta(days=days - 1))
