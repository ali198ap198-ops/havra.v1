"""Connecting the company to Fortnox and what is sent between them.

Who owns what (OWNERSHIP): Havra owns the stock balances, the articles'
places and the work orders; the economy system owns the invoices, the
payments and the bookkeeping. Balances are never read from it nor written
to it, so the stock is kept in one place.

An invoice basis is sent only when a person asks for that order, only when
the order has been invoiced here, and once: the row in economy_invoices is
saved before the request is made. If the answer never comes the row stays
"uncertain" until a person has looked in Fortnox.
"""

import hashlib
import secrets as random
import uuid

from contextlib import contextmanager
from datetime import datetime, timedelta

import httpx

from fastapi import HTTPException, status
from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import AuditAction, record
from app.core.config import settings
from app.security.models import UserDB
from app.workshop import billing, setup_import
from app.workshop.common import conflict, not_found, now
from app.workshop.economy import fortnox
from app.workshop.economy.adapter import (
    DraftLine,
    EconomyError,
    EconomySystem,
    InvoiceDraft,
    NotAuthorized,
    Tokens,
    Uncertain,
)
from app.workshop.economy.secrets import seal, unseal
from app.workshop.integration.service import _exported, _local_date
from app.workshop.models import (
    CustomerDB,
    EconomyConnectionDB,
    EconomyEventDB,
    EconomyInvoiceDB,
    InvoiceBasisDB,
    WorkOrderDB,
)
from app.workshop.tables import Column, Table, to_csv


SYSTEM = "fortnox"
PENDING_MINUTES = 15
MAX_SENT = 25
HISTORY = 50

NOT_CONFIGURED = "Fortnox is not set up on this server"
NOT_CONNECTED = "The company is not connected to Fortnox"
CONNECTION_EXPIRED = "The connection was not finished in time; start again"
ALREADY_SENT = "The invoice basis has already been sent to Fortnox"
NOT_UNCERTAIN = "Only an invoice whose answer is missing is settled by hand"
MESSAGES = {
    "failed": "Fortnox could not do it",
    "not_authorized": "Fortnox no longer accepts the connection; connect again",
    "refused": "Fortnox refused the request",
    "busy": "Fortnox does not answer right now; try again in a while",
    "uncertain": "Fortnox did not answer in time",
}

# What each system decides, shown to the user as it is.
OWNERSHIP = {
    "stock": "havra", "work_orders": "havra", "articles": "havra", "customers": "shared",
    "invoices": "fortnox", "payments": "fortnox", "bookkeeping": "fortnox",
}


def new_client() -> httpx.Client:
    """Replaced in the tests by one that answers without a network."""
    return httpx.Client()


def configured() -> bool:
    return all((settings.FORTNOX_CLIENT_ID, settings.FORTNOX_CLIENT_SECRET, settings.FORTNOX_REDIRECT_URL,
                settings.INTEGRATION_SECRET_KEY))


def _need_configured() -> None:
    if not configured():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=NOT_CONFIGURED)


def _connection(db: Session, tenant_id: uuid.UUID, lock: bool = False) -> EconomyConnectionDB | None:
    query = select(EconomyConnectionDB).where(EconomyConnectionDB.tenant_id == tenant_id,
                                              EconomyConnectionDB.system == SYSTEM)
    return db.scalar(query.with_for_update().execution_options(populate_existing=True) if lock else query)


def _event(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID | None, action: str,
           error: EconomyError | None = None, detail: str | None = None) -> None:
    db.add(EconomyEventDB(tenant_id=tenant_id, system=SYSTEM, action=action, created_by=user_id,
                          error=error.code if error else None,
                          detail=(error.detail or None) if error else detail))


def _failed(error: EconomyError) -> HTTPException:
    """For the user; Fortnox's own words are in the history."""
    return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=MESSAGES[error.code])


# -------------------------
# Connecting
# -------------------------

def start(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> str:
    """The address where the company's administrator approves the
    connection in Fortnox."""
    _need_configured()
    state, verifier = random.token_urlsafe(32), random.token_urlsafe(64)
    row = _connection(db, tenant_id, lock=True)
    if row is None:
        row = EconomyConnectionDB(tenant_id=tenant_id, system=SYSTEM)
        db.add(row)
    row.pending_state = hashlib.sha256(state.encode()).hexdigest()
    row.pending_verifier = seal(verifier)
    row.pending_until = now() + timedelta(minutes=PENDING_MINUTES)
    _event(db, tenant_id, user_id, "connect_started")
    db.commit()
    return fortnox.authorize_url(settings.FORTNOX_CLIENT_ID, settings.FORTNOX_REDIRECT_URL, state, verifier)


def _keep(row: EconomyConnectionDB, tokens: Tokens) -> None:
    row.access_token, row.refresh_token = seal(tokens.access_token), seal(tokens.refresh_token)
    row.token_expires_at = tokens.expires_at


def finish(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, code: str, state: str) -> dict:
    """The user is back from Fortnox with a code: tokens, and then the
    company's name as proof that they work. Only then is it connected."""
    _need_configured()
    row = _connection(db, tenant_id, lock=True)
    given = hashlib.sha256(state.encode()).hexdigest()
    verifier = unseal(row.pending_verifier) if row and row.pending_verifier else None
    if (row is None or verifier is None or row.pending_state is None or row.pending_until is None
            or not random.compare_digest(row.pending_state, given) or row.pending_until < now()):
        db.rollback()
        raise conflict(CONNECTION_EXPIRED)
    # The code and the state are for one use, however it goes.
    row.pending_state = row.pending_verifier = row.pending_until = None
    try:
        with new_client() as client:
            tokens = fortnox.exchange_code(client, settings.FORTNOX_CLIENT_ID, settings.FORTNOX_CLIENT_SECRET,
                                           settings.FORTNOX_REDIRECT_URL, code, verifier)
            name, org_number = fortnox.Fortnox(client, tokens.access_token).company()
        if not name:
            raise EconomyError("No company name in the answer")
    except EconomyError as error:
        _event(db, tenant_id, user_id, "connected", error)
        db.commit()
        raise _failed(error) from error
    _keep(row, tokens)
    row.company_name, row.company_org_number = name[:255], org_number[:30]
    row.verified_at, row.connected_by = now(), user_id
    row.last_error = row.last_error_at = None
    _event(db, tenant_id, user_id, "connected", detail=name)
    record(db, AuditAction.ECONOMY_CONNECTED, tenant_id=tenant_id, actor_id=user_id, entity_type="economy",
           entity_id=None, details={"system": SYSTEM, "company": name})
    db.commit()
    return overview(db, tenant_id)


def disconnect(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> dict:
    """Forgets the tokens. What has been sent stays in the history."""
    row = _connection(db, tenant_id, lock=True)
    if row is not None:
        if row.access_token is not None:
            _event(db, tenant_id, user_id, "disconnected")
            record(db, AuditAction.ECONOMY_DISCONNECTED, tenant_id=tenant_id, actor_id=user_id,
                   entity_type="economy", entity_id=None, details={"system": SYSTEM, "company": row.company_name})
        db.delete(row)
    db.commit()
    return overview(db, tenant_id)


@contextmanager
def _system(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID):
    """The connected system with a token that holds. Refreshed under the
    row's lock: the refresh token is for one use."""
    _need_configured()
    row = _connection(db, tenant_id, lock=True)
    access = unseal(row.access_token) if row and row.access_token else None
    renew = unseal(row.refresh_token) if row and row.refresh_token else None
    if row is None or row.verified_at is None or access is None or renew is None:
        db.rollback()
        raise conflict(NOT_CONNECTED)
    with new_client() as client:
        if row.token_expires_at is None or row.token_expires_at < now() + timedelta(minutes=2):
            try:
                tokens = fortnox.refresh(client, settings.FORTNOX_CLIENT_ID, settings.FORTNOX_CLIENT_SECRET, renew)
            except EconomyError as error:
                _problem(db, tenant_id, user_id, "refreshed", error)
                raise _failed(error) from error
            _keep(row, tokens)
            access = tokens.access_token
        db.commit()
        yield fortnox.Fortnox(client, access)


def _problem(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, action: str, error: EconomyError) -> None:
    """An error in the history, and on the connection. One that says the
    connection is no longer valid ends it."""
    row = _connection(db, tenant_id, lock=True)
    if row is not None:
        row.last_error, row.last_error_at = error.code, now()
        if isinstance(error, NotAuthorized):
            row.access_token = row.refresh_token = row.verified_at = row.token_expires_at = None
    _event(db, tenant_id, user_id, action, error)
    db.commit()


# -------------------------
# Customers and articles from Fortnox
# -------------------------

def fetch(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, entity: str, save: bool) -> dict:
    """Fortnox's customers or articles read in the same way as a file: the
    same checks, the same history and the same way to undo it."""
    with _system(db, tenant_id, user_id) as system:
        try:
            records = system.customers() if entity == "customers" else system.articles()
        except EconomyError as error:
            _problem(db, tenant_id, user_id, f"read_{entity}", error)
            raise _failed(error) from error
    if not records:
        _event(db, tenant_id, user_id, f"read_{entity}", detail="0")
        db.commit()
        return {"rows": 0, "saved": False}
    titles = list(records[0])
    content = to_csv(Table(entity, [Column(title) for title in titles],
                           [[each[title] for title in titles] for each in records]))
    mapping = setup_import.suggest(entity, titles)
    result = setup_import.run(db, tenant_id, user_id, entity, content, mapping, save,
                              f"Fortnox {now():%Y-%m-%d %H.%M}", again=True, system=SYSTEM)
    _event(db, tenant_id, user_id, f"{'saved' if save and result['saved'] else 'read'}_{entity}",
           detail=str(len(records)))
    db.commit()
    return result


# -------------------------
# Invoice bases
# -------------------------

def _waiting(db: Session, tenant_id: uuid.UUID, order_ids: list[uuid.UUID] | None = None):
    """The invoiced orders that have gone neither to Fortnox nor to the
    ERP, latest first. A credit is made by hand in Fortnox."""
    query = (
        select(WorkOrderDB, InvoiceBasisDB, CustomerDB)
        .join(InvoiceBasisDB, (InvoiceBasisDB.work_order_id == WorkOrderDB.id)
              & (InvoiceBasisDB.tenant_id == WorkOrderDB.tenant_id))
        .outerjoin(CustomerDB, (CustomerDB.id == InvoiceBasisDB.customer_id)
                   & (CustomerDB.tenant_id == InvoiceBasisDB.tenant_id))
        .where(WorkOrderDB.tenant_id == tenant_id, WorkOrderDB.status == "invoiced",
               InvoiceBasisDB.kind == "invoice", ~billing.taken_back(), ~_exported(InvoiceBasisDB.id),
               ~exists().where(EconomyInvoiceDB.basis_id == InvoiceBasisDB.id))
        .order_by(InvoiceBasisDB.created_at.desc(), WorkOrderDB.order_number))
    if order_ids is not None:
        query = query.where(WorkOrderDB.id.in_(order_ids))
    return db.execute(query.limit(200)).all()


def _why_not(customer: CustomerDB | None) -> str | None:
    if customer is None:
        return "no_customer"
    return None if customer.customer_number else "no_customer_number"


def _draft(basis: InvoiceBasisDB, customer_number: str) -> InvoiceDraft:
    return InvoiceDraft(
        reference=basis.order_number, customer_number=customer_number, invoice_date=_local_date(now()),
        lines=[DraftLine(description=line.description, quantity=line.quantity, unit=line.unit,
                         unit_price=line.unit_price, discount_percent=line.discount_percent,
                         article_number=line.article_number if line.kind == "part" else None)
               for line in basis.lines],
    )


def send_invoices(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, order_ids: list[uuid.UUID]) -> list[dict]:
    """A draft in Fortnox for each chosen order. Nothing is booked or sent
    to the customer."""
    chosen = {order.id: (basis, customer) for order, basis, customer in _waiting(db, tenant_id, order_ids)}
    ready = [(basis.id, _draft(basis, customer.customer_number)) for basis, customer in chosen.values()
             if _why_not(customer) is None]
    results = [{"order_number": basis.order_number, "number": None, "error": _why_not(customer), "detail": None}
               for basis, customer in chosen.values() if _why_not(customer)]
    if not ready:
        return results
    with _system(db, tenant_id, user_id) as system:
        for basis_id, draft in ready:
            result = _send(db, tenant_id, user_id, system, basis_id, draft)
            results.append(result)
            if result["error"] == NotAuthorized.code:
                break
    return results


def _send(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, system: EconomySystem, basis_id: uuid.UUID,
          draft: InvoiceDraft) -> dict:
    row = EconomyInvoiceDB(id=uuid.uuid4(), tenant_id=tenant_id, system=SYSTEM, basis_id=basis_id,
                           order_number=draft.reference, state="sending", created_by=user_id)
    result: dict = {"order_number": draft.reference, "number": None, "error": None, "detail": None}
    try:
        # Saved first: someone else who sends the same order is refused.
        db.add(row)
        db.commit()
    except IntegrityError:
        db.rollback()
        return {**result, "error": "already_sent"}
    try:
        row.number = system.create_draft(draft)
        row.state = "draft"
    except Uncertain as error:
        row.state = "uncertain"
        db.flush()
        _problem(db, tenant_id, user_id, "sent_invoice", error)
        return {**result, "error": error.code, "detail": error.detail}
    except EconomyError as error:
        # Fortnox said no: the order can be sent again when it is put right.
        db.delete(row)
        db.flush()
        _problem(db, tenant_id, user_id, "sent_invoice", error)
        return {**result, "error": error.code, "detail": error.detail}
    _event(db, tenant_id, user_id, "sent_invoice", detail=f"{draft.reference}: {row.number}")
    record(db, AuditAction.ECONOMY_INVOICE_SENT, tenant_id=tenant_id, actor_id=user_id, entity_type="economy",
           entity_id=row.id, details={"system": SYSTEM, "order_number": draft.reference, "number": row.number})
    db.commit()
    return {**result, "number": row.number}


def settle(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, invoice_id: uuid.UUID, number: str | None) -> dict:
    """An invoice whose answer never came, after a look in Fortnox: its
    number there, or None when it is not there and may be sent again."""
    row = db.scalar(select(EconomyInvoiceDB).where(EconomyInvoiceDB.id == invoice_id,
                                                   EconomyInvoiceDB.tenant_id == tenant_id).with_for_update())
    if row is None:
        raise not_found("Invoice")
    # "sending" that stays is a server that stopped in the middle.
    if row.state != "uncertain" and not (row.state == "sending" and row.created_at < now() - timedelta(minutes=5)):
        db.rollback()
        raise conflict(NOT_UNCERTAIN)
    if number:
        row.number, row.state = number, "draft"
        _event(db, tenant_id, user_id, "settled_invoice", detail=f"{row.order_number}: {number}")
    else:
        _event(db, tenant_id, user_id, "settled_invoice", detail=row.order_number)
        db.delete(row)
    db.commit()
    return overview(db, tenant_id)


def refresh_states(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> dict:
    """What has become of the drafts: booked, paid or cancelled in Fortnox."""
    rows = db.scalars(select(EconomyInvoiceDB).where(
        EconomyInvoiceDB.tenant_id == tenant_id, EconomyInvoiceDB.state.in_(("draft", "booked")),
    ).order_by(EconomyInvoiceDB.checked_at.asc().nulls_first()).limit(100)).all()
    with _system(db, tenant_id, user_id) as system:
        changed = 0
        try:
            for row in rows:
                if row.number is None:
                    continue
                state = system.invoice_state(row.number).state
                changed += state != row.state
                row.state, row.checked_at = state, now()
        except EconomyError as error:
            db.flush()
            _problem(db, tenant_id, user_id, "read_invoices", error)
            raise _failed(error) from error
    _event(db, tenant_id, user_id, "read_invoices", detail=str(changed))
    db.commit()
    return overview(db, tenant_id)


# -------------------------
# The page
# -------------------------

def _state(row: EconomyConnectionDB | None) -> str:
    if not configured():
        return "not_configured"
    return "connected" if row is not None and row.verified_at is not None else "not_connected"


def overview(db: Session, tenant_id: uuid.UUID) -> dict:
    row = _connection(db, tenant_id)
    state = _state(row)
    events = db.execute(
        select(EconomyEventDB, UserDB.email).outerjoin(UserDB, UserDB.id == EconomyEventDB.created_by)
        .where(EconomyEventDB.tenant_id == tenant_id).order_by(EconomyEventDB.created_at.desc()).limit(HISTORY)).all()
    invoices = db.scalars(select(EconomyInvoiceDB).where(EconomyInvoiceDB.tenant_id == tenant_id)
                          .order_by(EconomyInvoiceDB.created_at.desc()).limit(HISTORY)).all()

    def when(value: datetime | None) -> datetime | None:
        return value if state == "connected" else None

    return {
        "system": SYSTEM, "state": state, "ownership": OWNERSHIP,
        "company_name": row.company_name if row and state == "connected" else None,
        "verified_at": when(row.verified_at if row else None),
        "last_error": row.last_error if row else None, "last_error_at": row.last_error_at if row else None,
        "waiting": [
            {"work_order_id": order.id, "order_number": order.order_number, "customer_name": basis.customer_name,
             "customer_number": customer.customer_number if customer else None, "invoiced_at": basis.created_at,
             "total_amount": basis.total_amount, "problem": _why_not(customer)}
            for order, basis, customer in _waiting(db, tenant_id)
        ] if state == "connected" else [],
        "invoices": [{"id": each.id, "order_number": each.order_number, "state": each.state, "number": each.number,
                      "created_at": each.created_at, "checked_at": each.checked_at} for each in invoices],
        "events": [{"action": event.action, "error": event.error, "detail": event.detail,
                    "created_at": event.created_at, "created_by": email} for event, email in events],
    }
