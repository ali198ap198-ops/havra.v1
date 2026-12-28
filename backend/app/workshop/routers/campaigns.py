"""Campaign discounts, and support calls."""

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.workshop import campaigns_service, schemas
from app.workshop.dependencies import WorkshopActor, invoicer, job_worker, viewer
from app.workshop.price_access import WorkshopRoute
from app.workshop.work_order_service import work_order_service


router = APIRouter(route_class=WorkshopRoute)


@router.get("/campaigns", response_model=list[schemas.CampaignResponse])
def get_campaigns(
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    """Every campaign, the one that ends last first; ended ones too."""
    return campaigns_service.list_campaigns(db, actor.tenant_id)


@router.post("/campaigns", response_model=schemas.CampaignResponse, status_code=status.HTTP_201_CREATED)
def create_campaign(
    data: schemas.CampaignCreate,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(invoicer),
):
    return campaigns_service.create_campaign(db, actor.tenant_id, actor.user_id, data)


@router.post("/campaigns/{campaign_id}/archive", response_model=schemas.CampaignResponse)
def archive_campaign(
    campaign_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(invoicer),
):
    """End the campaign early. Orders that have it keep their discount."""
    return campaigns_service.archive_campaign(db, actor.tenant_id, campaign_id, actor.user_id)


@router.post("/phone-calls", response_model=schemas.WorkOrderResponse, status_code=status.HTTP_201_CREATED)
def start_phone_call(
    data: schemas.PhoneCallStart,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_worker),
):
    """A customer calls: the running clock is paused and a support order
    starts. It is ended like any job (complete): a call within the company's
    free minutes is closed without an invoice."""
    return work_order_service.start_phone_call(db, actor.tenant_id, actor.user_id, actor.role, data)
