"""The connection to the economy system, Fortnox (economy/service.py).
Reading, fetching and sending need MANAGE_INTEGRATIONS (administrators and
the office); connecting and disconnecting MANAGE_COMPANY."""

import uuid

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.security.permissions import Permission
from app.workshop.dependencies import WorkshopActor, require_workshop_permission
from app.workshop.economy import service
from app.workshop.price_access import WorkshopRoute


router = APIRouter(prefix="/economy/fortnox", route_class=WorkshopRoute)

integrator = require_workshop_permission(Permission.MANAGE_INTEGRATIONS)
owner = require_workshop_permission(Permission.MANAGE_COMPANY)


class Finish(BaseModel):
    code: str = Field(min_length=1, max_length=2000)
    state: str = Field(min_length=1, max_length=200)


class Send(BaseModel):
    work_order_ids: list[uuid.UUID] = Field(min_length=1, max_length=service.MAX_SENT)


class Settle(BaseModel):
    # The invoice's number in Fortnox; None: it is not there.
    number: str | None = Field(default=None, min_length=1, max_length=50, pattern=r"^\d+$")


class Fetch(BaseModel):
    save: bool = False


@router.get("")
def get_overview(db: Session = Depends(get_db), actor: WorkshopActor = Depends(integrator)):
    """Whether the company is connected, what waits to be sent and the
    history. `state` is "connected" only after Fortnox has answered."""
    return service.overview(db, actor.tenant_id)


@router.post("/connect")
def connect(db: Session = Depends(get_db), actor: WorkshopActor = Depends(owner)):
    """The address in Fortnox where the connection is approved."""
    return {"url": service.start(db, actor.tenant_id, actor.user_id)}


@router.post("/finish")
def finish(data: Finish, db: Session = Depends(get_db), actor: WorkshopActor = Depends(owner)):
    """The code Fortnox sent the user back with."""
    return service.finish(db, actor.tenant_id, actor.user_id, data.code, data.state)


@router.delete("")
def disconnect(db: Session = Depends(get_db), actor: WorkshopActor = Depends(owner)):
    return service.disconnect(db, actor.tenant_id, actor.user_id)


@router.post("/fetch/{entity}")
def fetch(entity: Literal["customers", "parts"], data: Fetch, db: Session = Depends(get_db),
          actor: WorkshopActor = Depends(integrator)):
    """Fortnox's customers or articles checked against the register, and
    saved with `save`. Balances are never read."""
    return service.fetch(db, actor.tenant_id, actor.user_id, entity, data.save)


@router.post("/invoices")
def send_invoices(data: Send, db: Session = Depends(get_db), actor: WorkshopActor = Depends(integrator)):
    """An unbooked invoice in Fortnox for each chosen order. A person books
    and sends it there."""
    return service.send_invoices(db, actor.tenant_id, actor.user_id, data.work_order_ids)


@router.post("/invoices/refresh")
def refresh_states(db: Session = Depends(get_db), actor: WorkshopActor = Depends(integrator)):
    return service.refresh_states(db, actor.tenant_id, actor.user_id)


@router.post("/invoices/{invoice_id}/settle")
def settle(invoice_id: uuid.UUID, data: Settle, db: Session = Depends(get_db),
           actor: WorkshopActor = Depends(integrator)):
    return service.settle(db, actor.tenant_id, actor.user_id, invoice_id, data.number)
