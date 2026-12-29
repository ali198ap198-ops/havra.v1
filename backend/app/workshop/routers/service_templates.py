"""Servicemallar, and the template and check points of a job."""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.workshop import schemas, templates_service
from app.workshop.dependencies import WorkshopActor, job_editor, viewer, work_order_manager
from app.workshop.price_access import WorkshopRoute


router = APIRouter(route_class=WorkshopRoute)


@router.get("/service-templates", response_model=list[schemas.ServiceTemplateResponse])
def get_service_templates(
    archived: bool = False,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    return templates_service.listed(db, actor.tenant_id, archived)


@router.get("/service-templates/suggested", response_model=list[schemas.ServiceTemplateResponse])
def get_suggested_templates(
    text: str | None = Query(default=None, max_length=2000),
    machine_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    """The templates that fit an order's description and machine."""
    return templates_service.suggested(db, actor.tenant_id, text, machine_id)


@router.post("/service-templates", response_model=schemas.ServiceTemplateResponse, status_code=status.HTTP_201_CREATED)
def create_service_template(
    data: schemas.ServiceTemplateSave,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    return templates_service.save(db, actor.tenant_id, actor.user_id, data)


@router.put("/service-templates/{template_id}", response_model=schemas.ServiceTemplateResponse)
def replace_service_template(
    template_id: uuid.UUID,
    data: schemas.ServiceTemplateSave,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    return templates_service.save(db, actor.tenant_id, actor.user_id, data, template_id)


@router.post("/service-templates/{template_id}/archive", status_code=status.HTTP_204_NO_CONTENT)
def archive_service_template(
    template_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    templates_service.archive(db, actor.tenant_id, actor.user_id, template_id)


@router.put("/work-orders/{work_order_id}/template", response_model=schemas.JobTemplate)
def choose_template(
    work_order_id: uuid.UUID,
    data: schemas.JobTemplateChoice,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    """The job gets the template's planned material and check points."""
    return templates_service.choose(db, actor.tenant_id, actor.user_id, work_order_id, data.template_id)


@router.patch("/work-orders/{work_order_id}/checks/{check_id}", response_model=schemas.JobTemplate)
def tick_check(
    work_order_id: uuid.UUID,
    check_id: uuid.UUID,
    data: schemas.CheckTick,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    return templates_service.tick(db, actor.tenant_id, actor.user_id, actor.role, work_order_id, check_id, data.done)
