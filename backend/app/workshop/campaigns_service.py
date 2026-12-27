"""Campaigns: a discount for orders booked during a period.

An order belongs to the period by the day it was made, so a job booked in
February and done in April keeps the winter campaign. A campaign's terms
never change; ending it early archives it, and orders that have it keep it.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import AuditAction, record
from app.workshop.billing import local_day
from app.workshop.common import commit, conflict, not_found, now
from app.workshop.models import CampaignDB, WorkOrderDB


CAMPAIGN_ARCHIVED = "The campaign has ended"
OUTSIDE_PERIOD = "The work order was not booked during the campaign"


def list_campaigns(db: Session, tenant_id: uuid.UUID) -> list[CampaignDB]:
    return list(db.scalars(
        select(CampaignDB).where(CampaignDB.tenant_id == tenant_id)
        .order_by(CampaignDB.ends_on.desc(), CampaignDB.created_at.desc())
    ))


def create_campaign(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, data) -> CampaignDB:
    try:
        campaign = CampaignDB(tenant_id=tenant_id, created_by=user_id, **data.model_dump())
        db.add(campaign)
        db.flush()
        record(db, AuditAction.CAMPAIGN_CREATED, tenant_id=tenant_id, actor_id=user_id, entity_type="campaign",
               entity_id=campaign.id, details={
                   "name": campaign.name, "percent": f"{campaign.percent:.2f}",
                   "starts_on": campaign.starts_on.isoformat(), "ends_on": campaign.ends_on.isoformat(),
                   "on_labor": campaign.on_labor, "on_parts": campaign.on_parts,
               })
        commit(db)
        db.refresh(campaign)
        return campaign
    except Exception:
        db.rollback()
        raise


def archive_campaign(db: Session, tenant_id: uuid.UUID, campaign_id: uuid.UUID, user_id: uuid.UUID) -> CampaignDB:
    try:
        campaign = db.scalar(select(CampaignDB).where(
            CampaignDB.id == campaign_id, CampaignDB.tenant_id == tenant_id).with_for_update())
        if campaign is None:
            raise not_found("Campaign")
        if campaign.archived_at is not None:
            raise conflict(CAMPAIGN_ARCHIVED)
        campaign.archived_at = now()
        record(db, AuditAction.CAMPAIGN_ARCHIVED, tenant_id=tenant_id, actor_id=user_id, entity_type="campaign",
               entity_id=campaign.id, details={"name": campaign.name})
        commit(db)
        db.refresh(campaign)
        return campaign
    except Exception:
        db.rollback()
        raise


def campaign_for(db: Session, tenant_id: uuid.UUID, campaign_id: uuid.UUID, work_order: WorkOrderDB) -> CampaignDB:
    """The campaign, or an error when the order may not have it."""
    campaign = db.scalar(select(CampaignDB).where(CampaignDB.id == campaign_id, CampaignDB.tenant_id == tenant_id))
    if campaign is None:
        raise not_found("Campaign")
    if campaign.archived_at is not None:
        raise conflict(CAMPAIGN_ARCHIVED)
    if not campaign.starts_on <= local_day(work_order.created_at or now()) <= campaign.ends_on:
        raise conflict(OUTSIDE_PERIOD)
    return campaign
