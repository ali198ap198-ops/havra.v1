"""Work orders: creating and assigning them, the technician's clock,
completing for invoicing, and the work order as the technician sees it.

Every lookup is filtered on the tenant, and the composite (id, tenant_id)
foreign keys keep references inside it. The acting user always comes from
the session.
"""

import math
import uuid

from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import AuditAction, list_entries, record
from app.core.config import settings
from app.security.models import UserDB
from app.security.permissions import ASSIGNABLE_ROLES, Permission, has_permission
from app.workshop.common import (
    INTERNAL_ORDER_NOT_COMPLETED,
    INTERNAL_ORDER_NUMBERS,
    CLOSED_STATUSES,
    CONCURRENT_CHANGE,
    WORK_ORDER_CLOSED,
    check_may_work_on,
    commit,
    conflict,
    get_work_order,
    is_office,
    not_found,
    now,
)
from app.workshop import approval, backorders, billing, templates_service
from app.workshop.campaigns_service import campaign_for
from app.workshop.deviations import materials, records
from app.workshop.material_trace import material_events
from app.workshop.models import (
    CampaignDB,
    CustomerDB,
    IntegrationRunOrderDB,
    MachineDB,
    PartDB,
    StockLotDB,
    WorkOrderDB,
    WorkOrderPartPriceDB,
    WorkOrderReviewDB,
    WorkOrderTextVersionDB,
    WorkSessionDB,
)
from app.workshop.work_breaks import end_break
from app.workshop.field_service import charges_of, machine_history, photos_of
from app.workshop.stock_service import net_lot_quantities, net_quantities


WORK_ORDER_EXISTS = "Work order already exists"
FIRST_ORDER_NUMBER = 1001
SECONDS_PER_QUARTER = 900

# Fields on a work order that only the office may change.
OFFICE_FIELDS = {
    "description", "assigned_to", "billed_hours", "priority", "planned_date", "hourly_rate", "machine_id",
    "customer_reference", "campaign_id", "customer_id",
}


def _reference(value: str | None) -> str | None:
    """The customer's reference as written, or None when blank."""
    return (value or "").strip() or None
CLOCK_RUNS_FOR_SOMEONE_ELSE = "The clock on this work order runs for someone else. Pause it first."
MACHINE_ARCHIVED = "The machine is archived"
CUSTOMER_IS_ARCHIVED = "The customer is archived"
CUSTOMER_ARCHIVED = "The machine's customer is archived"
WORK_ORDER_INVOICED = "The work order is already invoiced"
WAITS_FOR_INVOICE = "The work order waits for a supplier's invoice"
WAITS_FOR_PARTS = "The work order waits for parts on order"
NOT_APPROVED = "The work order must be approved before it is invoiced"
ALREADY_APPROVED = "The work order is already approved"
UNPRICED_ROWS = "Every row needs a price before the work order is invoiced"
NO_CUSTOMER = "The work order needs a customer before it is invoiced"
APPROVAL_OUTDATED = "The work order has changed since it was approved. Approve it again."
TOTAL_CHANGED = "The amount has changed since you opened the work order. Check it and approve again."
ORDER_NEEDS_CONTENT = "Give a machine, a customer or a description"
CLOCK_FAR_TOO_LONG = "A clock ran for more than 24 hours. Correct the work session, or the billed hours, first."
CONFIRM_FIRST = "Confirm that the warnings are checked before you approve"
NOT_INVOICED = "Only an invoiced work order can be corrected"
NO_BASIS = "The invoice was made before invoice bases were kept, and cannot be corrected here"
PART_NOT_ON_ORDER = "The part is not on the work order"
# A press of Påbörja, Pausa or Klar saved on a phone while offline may be
# sent this long afterwards.
MAX_ACTION_AGE = timedelta(days=30)
ACTION_TOO_OLD = "The time is more than 30 days old"
# A longer session is a clock somebody forgot, or a wrong date.
MAX_SESSION = timedelta(hours=24)
NOT_YOUR_SESSION = "The work session is someone else's"
SESSION_WITHOUT_TIMES = "The time before work sessions has no start and stop"
SESSION_STILL_RUNS = "The clock still runs. Pause it before you change when it stopped."
SESSION_NEEDS_STOP = "Give when the work session stopped"
SESSION_STOPS_BEFORE_START = "The work session must stop after it starts"
SESSION_IN_FUTURE = "The work session cannot be in the future"
SESSION_TOO_LONG = "A work session is at most 24 hours"

_ASSIGNABLE = {role.value for role in ASSIGNABLE_ROLES}


def billable_hours(seconds: int) -> Decimal:
    """Hours to bill: every started quarter counts. A clock that never ran
    has started none; the office is told that the order has no time."""
    quarters = math.ceil(seconds / SECONDS_PER_QUARTER)
    return Decimal(quarters) / Decimal(4)


def elapsed_seconds(work_order: WorkOrderDB, at: datetime | None = None) -> int:
    """Finished sessions plus the running one, if the clock runs."""
    seconds = work_order.worked_seconds
    started = work_order.timer_started_at
    if started is not None:
        seconds += max(0, int(((at or now()) - started).total_seconds()))
    return seconds


def action_time(at: datetime | None) -> datetime:
    """When a button was pressed: `at` from a phone that was offline, else
    now. A phone clock ahead of the server's counts as now."""
    current = now()
    if at is None or at > current:
        return current
    if at < current - MAX_ACTION_AGE:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=ACTION_TOO_OLD)
    return at


def _end_session(session: WorkSessionDB, at: datetime) -> None:
    # Never before it started, so a late press cannot give negative time.
    session.ended_at = max(at, session.started_at)
    session.seconds = int((session.ended_at - session.started_at).total_seconds())


def _set_times(session: WorkSessionDB, started: datetime, ended: datetime | None, user_id: uuid.UUID,
               reason: str) -> dict:
    """Correct a session's times, keeping the clock's own; returns the
    change for the audit log."""
    before = {"started_at": session.started_at, "ended_at": session.ended_at}
    if session.original_started_at is None:
        session.original_started_at = session.started_at
        session.original_ended_at = session.ended_at
    elif session.original_ended_at is None:
        # Corrected while the clock ran; it has stopped since.
        session.original_ended_at = session.ended_at
    session.adjusted_at = now()
    session.adjusted_by = user_id
    session.adjust_reason = reason
    session.started_at = started
    if ended is not None:
        _end_session(session, ended)
    after = {"started_at": session.started_at, "ended_at": session.ended_at}
    return {
        "of_user_id": str(session.user_id),
        "from": {key: value.isoformat() if value else None for key, value in before.items()},
        "to": {key: value.isoformat() if value else None for key, value in after.items()},
        "reason": reason,
    }


def _overlapping(db: Session, session: WorkSessionDB, started: datetime, ended: datetime | None,
                 lock: bool = False) -> list[WorkSessionDB]:
    """The same person's other sessions that share time with started–ended
    (no end: still running)."""
    query = select(WorkSessionDB).where(
        WorkSessionDB.tenant_id == session.tenant_id,
        WorkSessionDB.user_id == session.user_id,
        WorkSessionDB.id != session.id,
        WorkSessionDB.started_at.is_not(None),
        func.coalesce(WorkSessionDB.ended_at, now()) > started,
        # One without length takes no time from anyone.
        WorkSessionDB.started_at < func.coalesce(WorkSessionDB.ended_at, now()),
    ).order_by(WorkSessionDB.started_at, WorkSessionDB.id)
    if ended is not None:
        query = query.where(WorkSessionDB.started_at < ended)
    return list(db.scalars(query.with_for_update().execution_options(populate_existing=True) if lock else query))


def _make_room(other: WorkSessionDB, order_number: str, started: datetime, ended: datetime | None,
               move: bool) -> tuple[datetime, datetime | None]:
    """The times `other` gets when it gives way to started–ended. Refused
    when nothing or two pieces would be left of it, or without `move`."""
    zone = ZoneInfo(settings.WORKSHOP_TIMEZONE)
    span = " to ".join(
        value.astimezone(zone).strftime("%Y-%m-%d %H:%M") if value else "now"
        for value in (other.started_at, other.ended_at)
    )
    starts_first = other.started_at < started
    stops_last = ended is not None and (other.ended_at is None or other.ended_at > ended)
    if starts_first == stops_last:
        raise conflict(f"The time runs over all of the work on order {order_number}, {span}" if not starts_first
                       else f"The time lies inside the work on order {order_number}, {span}")
    if starts_first and other.ended_at is None:
        raise conflict(f"The time lies inside the work on order {order_number}, {span}")
    if not move:
        raise conflict(f"The time runs into the work on order {order_number}, {span}")
    return (other.started_at, started) if starts_first else (ended, other.ended_at)


def _hours_follow(db: Session, work_order: WorkOrderDB, seconds_before: int, user_id: uuid.UUID) -> None:
    """After a corrected time on a finished order: the hours to bill follow
    the clock, unless the office has set them. A support call goes to or
    from invoicing as if it had ended with these times."""
    if work_order.status not in ("completed", "no_charge"):
        return
    db.flush()
    db.refresh(work_order)
    last_end = _last_end(db, work_order.tenant_id, work_order_id=work_order.id)
    if last_end is not None and work_order.completed_at is not None:
        work_order.completed_at = max(work_order.completed_at, last_end)
    if work_order.status == "completed" and work_order.billed_hours != billable_hours(seconds_before):
        return
    if _nothing_to_charge(db, work_order):
        if work_order.status == "completed":
            _audit(db, work_order, AuditAction.WORK_ORDER_NOT_CHARGED, user_id,
                   {"minutes": math.ceil(work_order.worked_seconds / 60)})
        work_order.billed_hours = Decimal("0")
        work_order.status = "no_charge"
        work_order.approved_at = work_order.approved_by = work_order.approved_basis = None
    else:
        work_order.billed_hours = billable_hours(work_order.worked_seconds)
        work_order.status = "completed"


def _last_end(db: Session, tenant_id: uuid.UUID, **where) -> datetime | None:
    query = select(func.max(WorkSessionDB.ended_at)).where(WorkSessionDB.tenant_id == tenant_id)
    for column, value in where.items():
        query = query.where(getattr(WorkSessionDB, column) == value)
    return db.scalar(query)


def _write_text(db: Session, work_order: WorkOrderDB, text: str | None, based_on: str | None,
                written_at: datetime, user_id: uuid.UUID) -> None:
    """Set the work text, unless a later concurrent text is already saved.

    Writing on from the job's current text is the normal case. When the
    writer started from another text, and the job's text has changed since
    (another person, or a phone that was offline), the two are concurrent:
    the one written last wins, and the other is kept as a text version, so
    no text is lost.
    """
    current = work_order.work_text
    if text == current:
        return
    if current and (based_on or "") != current:
        current_at = work_order.work_text_edited_at
        if current_at is not None and current_at > written_at:
            if text:
                db.add(WorkOrderTextVersionDB(
                    tenant_id=work_order.tenant_id, work_order_id=work_order.id, text=text,
                    reason="older_edit", written_by=user_id, written_at=written_at,
                ))
            return
        db.add(WorkOrderTextVersionDB(
            tenant_id=work_order.tenant_id, work_order_id=work_order.id, text=current,
            reason="replaced", written_by=work_order.work_text_edited_by, written_at=current_at,
        ))
    # The text the customer reads: the office's change after completion is
    # part of the invoicing and logged.
    if work_order.status == "completed":
        _audit(db, work_order, AuditAction.WORK_ORDER_TEXT_ADJUSTED, user_id, {"from": current, "to": text})
    work_order.work_text = text
    work_order.work_text_edited_at = written_at
    work_order.work_text_edited_by = user_id


def _text_versions(db: Session, work_order: WorkOrderDB) -> list[WorkOrderTextVersionDB]:
    return list(db.scalars(
        select(WorkOrderTextVersionDB)
        .where(
            WorkOrderTextVersionDB.tenant_id == work_order.tenant_id,
            WorkOrderTextVersionDB.work_order_id == work_order.id,
        )
        .order_by(WorkOrderTextVersionDB.saved_at.desc(), WorkOrderTextVersionDB.id)
    ))


def _stop_clock(db: Session, work_order: WorkOrderDB, at: datetime) -> None:
    """End the work order's running session at `at`, whoever runs it."""
    running = db.scalar(
        select(WorkSessionDB).where(
            WorkSessionDB.tenant_id == work_order.tenant_id,
            WorkSessionDB.work_order_id == work_order.id,
            WorkSessionDB.started_at.is_not(None),
            WorkSessionDB.ended_at.is_(None),
        ).with_for_update()
    )
    if running is not None:
        _end_session(running, at)
        db.flush()


def _email(db: Session, user_id: uuid.UUID) -> str | None:
    """Who, for the log's reader."""
    return db.scalar(select(UserDB.email).where(UserDB.id == user_id))


def _stop_clock_of_others(db: Session, work_order: WorkOrderDB, actor_id: uuid.UUID) -> None:
    """The order was given to someone else: a clock running for a person who
    may no longer work on it stops now, since they cannot stop it
    themselves. Their time so far stays theirs. The office's own people may
    work on any job, so their clock goes on."""
    running = work_order.running_session
    if running is None or running.user_id is None or running.user_id == work_order.assigned_to:
        return
    role = db.scalar(select(UserDB.role).where(UserDB.id == running.user_id, UserDB.is_active.is_(True)))
    if role is not None and is_office(role):
        return
    owner, stopped = running.user_id, now()
    _stop_clock(db, work_order, stopped)
    if work_order.status == "in_progress":
        work_order.status = "paused"
    _audit(db, work_order, AuditAction.WORK_ORDER_CLOCK_STOPPED, actor_id,
           {"of_user_id": str(owner), "of_email": _email(db, owner), "at": stopped.isoformat()})


def release_person(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, actor_id: uuid.UUID | None) -> int:
    """A person who can no longer be given jobs: their clock stops and their
    unfinished jobs become free, so that nothing waits for someone who does
    not come. Finished jobs keep who did them. In the caller's transaction;
    returns how many jobs were released."""
    WorkOrderService.stop_running(db, tenant_id, user_id, now())
    orders = db.scalars(
        select(WorkOrderDB).where(
            WorkOrderDB.tenant_id == tenant_id, WorkOrderDB.assigned_to == user_id,
            WorkOrderDB.status.not_in(CLOSED_STATUSES),
        ).order_by(WorkOrderDB.id).with_for_update()
    ).all()
    for order in orders:
        order.assigned_to = None
        record(db, AuditAction.WORK_ORDER_RELEASED, tenant_id=tenant_id, actor_id=actor_id,
               entity_type="work_order", entity_id=order.id,
               details={"order_number": order.order_number, "of_user_id": str(user_id),
                        "of_email": _email(db, user_id)})
    return len(orders)


def _shorten_own_time(db: Session, work_order: WorkOrderDB, user_id: uuid.UUID, pressed: datetime) -> bool:
    """Pausa pressed on a phone without coverage before the office gave the
    job to someone else, which stopped the clock later than the press: the
    person's own last session ends at the press."""
    if work_order.status in CLOSED_STATUSES:
        return False
    last = db.scalar(
        select(WorkSessionDB).where(
            WorkSessionDB.tenant_id == work_order.tenant_id, WorkSessionDB.work_order_id == work_order.id,
            WorkSessionDB.user_id == user_id, WorkSessionDB.ended_at.is_not(None),
            WorkSessionDB.adjusted_at.is_(None),
        ).order_by(WorkSessionDB.started_at.desc()).limit(1).with_for_update()
    )
    if last is None or not last.started_at <= pressed < last.ended_at:
        return False
    _end_session(last, pressed)
    return True


def _check_customer(db: Session, tenant_id: uuid.UUID, customer_id: uuid.UUID | None) -> None:
    if customer_id is None:
        return
    customer = db.scalar(select(CustomerDB).where(CustomerDB.id == customer_id, CustomerDB.tenant_id == tenant_id))
    if customer is None:
        raise not_found("Customer")
    if customer.archived_at is not None:
        raise conflict(CUSTOMER_IS_ARCHIVED)


def _nothing_to_charge(db: Session, work_order: WorkOrderDB) -> bool:
    """A support call within the company's free minutes, with neither
    material, travel nor anything to wait for on it."""
    if work_order.kind != "phone_support":
        return False
    limit = billing.company_prices(db, work_order.tenant_id).free_support_minutes
    if work_order.worked_seconds > limit * 60 or work_order.open_holds or work_order.open_backorders:
        return False
    used = net_quantities(db, work_order.tenant_id, work_order.id)
    return not any(quantity > 0 for quantity in used.values()) and not charges_of(
        db, work_order.tenant_id, work_order.id)


def _check_machine(db: Session, tenant_id: uuid.UUID, machine_id: uuid.UUID | None) -> None:
    """A new job is for a machine of the tenant that is not archived, nor
    its customer."""
    if machine_id is None:
        return
    machine = db.scalar(
        select(MachineDB).where(MachineDB.id == machine_id, MachineDB.tenant_id == tenant_id)
    )
    if machine is None:
        raise not_found("Machine")
    if machine.archived_at is not None:
        raise conflict(MACHINE_ARCHIVED)
    if db.scalar(
        select(CustomerDB.archived_at).where(
            CustomerDB.id == machine.customer_id, CustomerDB.tenant_id == tenant_id,
        )
    ) is not None:
        raise conflict(CUSTOMER_ARCHIVED)


def _money_text(value: Decimal | None) -> str | None:
    return None if value is None else f"{Decimal(value):.2f}"


def _check_assignee(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    """The assignee must be an active technician or admin of the tenant."""
    if user_id is None:
        return
    user = db.scalar(
        select(UserDB).where(UserDB.id == user_id, UserDB.tenant_id == tenant_id)
    )
    if not user or not user.is_active or user.role not in _ASSIGNABLE:
        raise HTTPException(
            status_code=422,
            detail="The assignee must be an active technician in your company",
        )


def _next_order_number(db: Session, tenant_id: uuid.UUID) -> str:
    numbers = db.scalars(
        select(WorkOrderDB.order_number).where(WorkOrderDB.tenant_id == tenant_id)
    ).all()
    highest = max((int(n) for n in numbers if n.isdigit()), default=FIRST_ORDER_NUMBER - 1)
    return str(highest + 1)


def _hours(value: Decimal | None) -> str | None:
    return None if value is None else f"{Decimal(value):.2f}"


def _audit(db: Session, work_order: WorkOrderDB, action: AuditAction,
           user_id: uuid.UUID, details: dict) -> None:
    record(db, action, tenant_id=work_order.tenant_id, actor_id=user_id,
           entity_type="work_order", entity_id=work_order.id,
           details={"order_number": work_order.order_number, **details})


def _audit_campaign(db: Session, work_order: WorkOrderDB, user_id: uuid.UUID | None,
                    before: CampaignDB | None, after: CampaignDB | None) -> None:
    details = {"from": before.name if before else None, "to": after.name if after else None}
    for key, campaign in (("from_percent", before), ("to_percent", after)):
        if campaign is not None:
            details[key] = f"{campaign.percent:.2f}"
    _audit(db, work_order, AuditAction.WORK_ORDER_CAMPAIGN_CHANGED, user_id, details)


# What changes the price of an order, for its history.
PRICE_ACTIONS = tuple(action.value for action in (
    AuditAction.WORK_ORDER_CAMPAIGN_CHANGED, AuditAction.WORK_ORDER_RATE_ADJUSTED,
    AuditAction.WORK_ORDER_PRICE_ADJUSTED, AuditAction.WORK_ORDER_CHARGE_ADJUSTED,
    AuditAction.WORK_ORDER_CHARGE_REMOVED, AuditAction.WORK_ORDER_HOURS_ADJUSTED,
))


def price_history(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID) -> list[dict]:
    """Who changed the order's discount, prices and hours, and from what,
    newest first. Read from the audit log, for whoever invoices."""
    get_work_order(db, tenant_id, work_order_id)
    return [
        {"id": entry.id, "created_at": entry.created_at, "actor_id": entry.actor_id, "actor_email": email,
         "action": entry.action, "details": entry.details}
        for entry, email in list_entries(db, tenant_id=tenant_id, all_tenants=False, limit=100,
                                         actions=list(PRICE_ACTIONS), entity_type="work_order",
                                         entity_id=work_order_id)
    ]


def _review(db: Session, work_order: WorkOrderDB, kind: str, user_id: uuid.UUID, comment: str | None = None) -> None:
    db.add(WorkOrderReviewDB(tenant_id=work_order.tenant_id, work_order_id=work_order.id, kind=kind,
                             comment=comment, user_id=user_id))


def _time_changed(db: Session, work_order: WorkOrderDB, user_id: uuid.UUID) -> None:
    """The recorded time changed although the hours to bill did not: still
    not what the office approved."""
    if work_order.status == "completed" and work_order.approved_at is not None:
        approval.withdraw(db, work_order, user_id, "Ändrat: arbetstiden.")


def _reviews(db: Session, work_order: WorkOrderDB) -> list[WorkOrderReviewDB]:
    return list(db.scalars(
        select(WorkOrderReviewDB)
        .where(WorkOrderReviewDB.tenant_id == work_order.tenant_id,
               WorkOrderReviewDB.work_order_id == work_order.id)
        .order_by(WorkOrderReviewDB.created_at.desc(), WorkOrderReviewDB.id)
    ))


def _open_again(work_order: WorkOrderDB) -> None:
    work_order.status = "paused"
    work_order.billed_hours = None
    work_order.completed_at = work_order.completed_by = None
    work_order.approved_at = work_order.approved_by = work_order.approved_basis = None


def _save(db: Session, work_order: WorkOrderDB) -> WorkOrderDB:
    commit(db)
    db.refresh(work_order)
    return work_order


class WorkOrderService:

    @staticmethod
    def get_work_orders(db: Session, tenant_id: uuid.UUID):
        return db.scalars(
            select(WorkOrderDB)
            .where(WorkOrderDB.tenant_id == tenant_id)
            .order_by(WorkOrderDB.created_at.desc())
        ).all()

    @staticmethod
    def create_work_order(db: Session, tenant_id: uuid.UUID, data, user_id: uuid.UUID | None = None) -> WorkOrderDB:
        """A new order for a machine, or for a customer without one (loose
        parts). An order that says nothing at all is refused."""
        description = (data.description or "").strip() or None
        if data.machine_id is None and data.customer_id is None and description is None:
            raise HTTPException(status_code=422, detail=ORDER_NEEDS_CONTENT)
        _check_machine(db, tenant_id, data.machine_id)
        _check_customer(db, tenant_id, data.customer_id)
        _check_assignee(db, tenant_id, data.assigned_to)

        order_number = (data.order_number or "").strip() or _next_order_number(db, tenant_id)
        if db.scalar(
            select(WorkOrderDB.id).where(
                WorkOrderDB.tenant_id == tenant_id,
                WorkOrderDB.order_number == order_number,
            )
        ):
            raise conflict(WORK_ORDER_EXISTS)

        work_order = WorkOrderDB(
            tenant_id=tenant_id,
            order_number=order_number,
            description=description,
            machine_id=data.machine_id,
            # A machine's owner is the order's customer.
            customer_id=data.customer_id if data.machine_id is None else None,
            assigned_to=data.assigned_to,
            priority=data.priority,
            planned_date=data.planned_date,
            customer_reference=_reference(data.customer_reference),
        )
        if data.campaign_id is not None:
            campaign = campaign_for(db, tenant_id, data.campaign_id, work_order)
            work_order.campaign_id = campaign.id
            # The log names the order by its id.
            work_order.id = uuid.uuid4()
            _audit_campaign(db, work_order, user_id, None, campaign)
        db.add(work_order)
        if data.template_id is not None:
            templates_service.apply(db, work_order, templates_service.usable(db, tenant_id, data.template_id), user_id)
        # The pre-check above gives a friendly error in the common case;
        # the unique constraint is the real guard against concurrent inserts.
        commit(
            db,
            unique_constraint="uq_work_orders_tenant_order_number",
            duplicate_detail=WORK_ORDER_EXISTS,
        )
        db.refresh(work_order)
        return work_order

    @staticmethod
    def update_work_order(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID,
                          user_id: uuid.UUID, role: str, data) -> WorkOrderDB:
        try:
            work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
            fields = data.model_fields_set
            office_fields = OFFICE_FIELDS & fields
            if work_order.kind == "phone_support":
                # Whoever took the call finds out who called.
                office_fields = office_fields - {"customer_id"}

            if not (is_office(role) or has_permission(role, Permission.WORK_ON_JOBS)):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You cannot change work orders",
                )
            if office_fields and not is_office(role):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Only the office can change " + ", ".join(sorted(office_fields)),
                )
            check_may_work_on(work_order, user_id, role)

            if OFFICE_FIELDS & fields and work_order.status == "invoiced":
                raise conflict(WORK_ORDER_INVOICED)
            if "work_text" in fields:
                if work_order.status == "invoiced":
                    raise conflict(WORK_ORDER_INVOICED)
                based_on = data.work_text_based_on if "work_text_based_on" in fields else work_order.work_text
                written_at = action_time(data.work_text_edited_at)
                _write_text(db, work_order, data.work_text, based_on, written_at, user_id)
            if "description" in fields:
                work_order.description = data.description
            if "priority" in fields:
                if data.priority is None:
                    raise HTTPException(status_code=422, detail="priority must be one of low, normal, high, urgent")
                work_order.priority = data.priority
            if "planned_date" in fields:
                work_order.planned_date = data.planned_date
            if "customer_reference" in fields:
                work_order.customer_reference = _reference(data.customer_reference)
            if "machine_id" in fields and data.machine_id != work_order.machine_id:
                if work_order.status in CLOSED_STATUSES:
                    raise conflict(WORK_ORDER_CLOSED)
                _check_machine(db, tenant_id, data.machine_id)
                work_order.machine_id = data.machine_id
            if "customer_id" in fields and data.customer_id != work_order.customer_id:
                _check_customer(db, tenant_id, data.customer_id)
                work_order.customer_id = data.customer_id
            if "campaign_id" in fields and data.campaign_id != work_order.campaign_id:
                before = billing.order_campaign(db, tenant_id, work_order)
                after = (campaign_for(db, tenant_id, data.campaign_id, work_order)
                         if data.campaign_id is not None else None)
                _audit_campaign(db, work_order, user_id, before, after)
                work_order.campaign_id = data.campaign_id
            if "hourly_rate" in fields and data.hourly_rate != work_order.hourly_rate:
                _audit(db, work_order, AuditAction.WORK_ORDER_RATE_ADJUSTED, user_id,
                       {"from": _money_text(work_order.hourly_rate), "to": _money_text(data.hourly_rate)})
                work_order.hourly_rate = data.hourly_rate
            if "assigned_to" in fields:
                _check_assignee(db, tenant_id, data.assigned_to)
                if data.assigned_to != work_order.assigned_to:
                    work_order.assigned_to = data.assigned_to
                    _stop_clock_of_others(db, work_order, user_id)
            if "billed_hours" in fields:
                if work_order.status != "completed":
                    raise conflict("Hours can be adjusted when the job is completed and not yet invoiced")
                if data.billed_hours is None:
                    raise HTTPException(status_code=422, detail="billed_hours must be a number")
                if data.billed_hours != work_order.billed_hours:
                    _audit(db, work_order, AuditAction.WORK_ORDER_HOURS_ADJUSTED, user_id,
                           {"from": _hours(work_order.billed_hours), "to": _hours(data.billed_hours)})
                work_order.billed_hours = data.billed_hours

            approval.recheck(db, work_order, user_id)
            return _save(db, work_order)
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def start(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID,
              user_id: uuid.UUID, role: str, at: datetime | None = None) -> WorkOrderDB:
        """Start or resume the clock: a new work session of the caller. An
        unassigned job becomes the caller's. A clock the caller has running
        on another job is paused first, since one person works on one job
        at a time.

        `at` is when Påbörja was pressed on a phone that was offline. The
        session never starts before the caller's previous one ended, so a
        person's sessions never overlap."""
        try:
            pressed = action_time(at)
            # Whoever starts a job is no longer on a break.
            end_break(db, tenant_id, user_id, pressed)
            elsewhere = db.scalar(
                select(WorkSessionDB.work_order_id).where(
                    WorkSessionDB.tenant_id == tenant_id,
                    WorkSessionDB.user_id == user_id,
                    WorkSessionDB.started_at.is_not(None),
                    WorkSessionDB.ended_at.is_(None),
                    WorkSessionDB.work_order_id != work_order_id,
                )
            )
            # Both jobs are locked in id order, so two starts never wait
            # on each other.
            locked = {
                order_id: get_work_order(db, tenant_id, order_id, lock=True)
                for order_id in sorted({work_order_id, elsewhere} - {None})
            }
            work_order = locked[work_order_id]
            check_may_work_on(work_order, user_id, role)
            if work_order.status in CLOSED_STATUSES:
                raise conflict(WORK_ORDER_CLOSED)

            running = work_order.running_session
            if running is not None and running.user_id != user_id:
                raise conflict(CLOCK_RUNS_FOR_SOMEONE_ELSE)
            if elsewhere is not None:
                other = locked[elsewhere]
                _stop_clock(db, other, pressed)
                if other.status == "in_progress":
                    other.status = "paused"

            if work_order.assigned_to is None:
                work_order.assigned_to = user_id
            if running is None:
                previous = _last_end(db, tenant_id, user_id=user_id)
                db.add(WorkSessionDB(
                    tenant_id=tenant_id, work_order_id=work_order.id,
                    user_id=user_id, started_at=max(pressed, previous) if previous else pressed,
                ))
            work_order.status = "in_progress"

            commit(db, unique_constraint="uq_work_sessions_running_user",
                   duplicate_detail="Your clock was started on another job at the same time. Try again.")
            db.refresh(work_order)
            return work_order
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def stop_running(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, at: datetime) -> uuid.UUID | None:
        """Pause the job whose clock the user has running, if any, in the
        caller's transaction. Returns the job."""
        order_id = db.scalar(select(WorkSessionDB.work_order_id).where(
            WorkSessionDB.tenant_id == tenant_id, WorkSessionDB.user_id == user_id,
            WorkSessionDB.started_at.is_not(None), WorkSessionDB.ended_at.is_(None),
        ))
        if order_id is None:
            return None
        order = get_work_order(db, tenant_id, order_id, lock=True)
        running = order.running_session
        if running is None or running.user_id != user_id:
            return None
        _stop_clock(db, order, at)
        if order.status == "in_progress":
            order.status = "paused"
        return order_id

    @staticmethod
    def start_phone_call(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, role: str, data) -> WorkOrderDB:
        """A customer calls: a support order of the caller's own with its
        clock running, all in one transaction. The clock the caller had on
        another job is paused by the start, and the job is remembered so
        that it can go on after the call."""
        try:
            _check_customer(db, tenant_id, data.customer_id)
            phone = (data.phone or "").strip()
            description = (data.description or "").strip() or (
                f"Telefonsupport, {phone}" if phone else "Telefonsupport"
            )
            order = WorkOrderDB(
                tenant_id=tenant_id, order_number=_next_order_number(db, tenant_id), description=description,
                kind="phone_support", customer_id=data.customer_id, assigned_to=user_id,
                planned_date=billing.local_day(now()),
                interrupted_order_id=db.scalar(select(WorkSessionDB.work_order_id).where(
                    WorkSessionDB.tenant_id == tenant_id, WorkSessionDB.user_id == user_id,
                    WorkSessionDB.started_at.is_not(None), WorkSessionDB.ended_at.is_(None),
                )),
            )
            db.add(order)
            try:
                db.flush()
            except IntegrityError as error:
                # Someone took the same number at the same moment.
                raise conflict(CONCURRENT_CHANGE) from error
            return WorkOrderService.start(db, tenant_id, order.id, user_id, role)
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def pause(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID,
              user_id: uuid.UUID, role: str, at: datetime | None = None) -> WorkOrderDB:
        """Stop the clock; `at` as for start."""
        try:
            pressed = action_time(at)
            work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
            if at is not None and work_order.assigned_to not in (None, user_id) and not is_office(role):
                if _shorten_own_time(db, work_order, user_id, pressed):
                    return _save(db, work_order)
            check_may_work_on(work_order, user_id, role)
            if work_order.status in CLOSED_STATUSES:
                raise conflict(WORK_ORDER_CLOSED)

            _stop_clock(db, work_order, pressed)
            work_order.status = "paused"

            return _save(db, work_order)
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def complete(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID,
                 user_id: uuid.UUID, role: str, data) -> WorkOrderDB:
        """Stop the clock and hand the job over for invoicing; a short
        support call is closed without an invoice instead. `data.at` is
        when Klar was pressed on a phone that was offline."""
        try:
            pressed = action_time(data.at)
            work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
            check_may_work_on(work_order, user_id, role)
            if work_order.order_number in INTERNAL_ORDER_NUMBERS:
                raise conflict(INTERNAL_ORDER_NOT_COMPLETED)
            if work_order.status in CLOSED_STATUSES:
                raise conflict("The work order is already completed")

            _stop_clock(db, work_order, pressed)
            if data.work_text is not None:
                _write_text(db, work_order, data.work_text, work_order.work_text, pressed, user_id)
            if _nothing_to_charge(db, work_order):
                work_order.billed_hours = Decimal("0")
                work_order.status = "no_charge"
                _audit(db, work_order, AuditAction.WORK_ORDER_NOT_CHARGED, user_id,
                       {"minutes": math.ceil(work_order.worked_seconds / 60)})
            else:
                work_order.billed_hours = billable_hours(work_order.worked_seconds)
                work_order.status = "completed"
            last_end = _last_end(db, tenant_id, work_order_id=work_order.id)
            work_order.completed_at = max(pressed, last_end) if last_end else pressed
            work_order.completed_by = user_id
            work_order.returned_at = work_order.returned_by = work_order.return_comment = None
            if work_order.status == "completed":
                _review(db, work_order, "submitted", user_id)

            return _save(db, work_order)
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def adjust_session(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID, session_id: uuid.UUID,
                       user_id: uuid.UUID, role: str, data) -> WorkOrderDB:
        """Correct when a session started and stopped. Allowed until the
        order is invoiced, also after Klar; the clock's own times are kept
        and the change is logged. With data.move_others the person's
        sessions it runs into give way, on whichever order they are."""
        try:
            session = db.scalar(select(WorkSessionDB).where(
                WorkSessionDB.id == session_id, WorkSessionDB.tenant_id == tenant_id,
                WorkSessionDB.work_order_id == work_order_id,
            ))
            if session is None:
                raise not_found("Work session")
            started, ended = data.started_at, data.ended_at
            # Every order is locked in id order, as in start, and what was
            # read before the locks is read again.
            order_ids = {work_order_id}
            if data.move_others and session.user_id is not None:
                order_ids |= {other.work_order_id for other in _overlapping(db, session, started, ended)}
            locked = {
                order_id: get_work_order(db, tenant_id, order_id, lock=True) for order_id in sorted(order_ids)
            }
            work_order = locked[work_order_id]
            db.refresh(session, with_for_update=True)
            if session.user_id is None:
                raise conflict(SESSION_WITHOUT_TIMES)
            if session.user_id != user_id and not is_office(role):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_YOUR_SESSION)
            if work_order.status == "invoiced":
                raise conflict(WORK_ORDER_INVOICED)
            if session.running and ended is not None:
                raise conflict(SESSION_STILL_RUNS)
            if not session.running and ended is None:
                raise conflict(SESSION_NEEDS_STOP)
            current = now()
            if ended is not None and ended <= started:
                raise conflict(SESSION_STOPS_BEFORE_START)
            if (ended or started) > current:
                raise conflict(SESSION_IN_FUTURE)
            if (ended or current) - started > MAX_SESSION:
                raise conflict(SESSION_TOO_LONG)
            if (started, ended) == (session.started_at, session.ended_at):
                db.rollback()
                return get_work_order(db, tenant_id, work_order_id)

            seconds_before = {order_id: order.worked_seconds for order_id, order in locked.items()}
            for other in _overlapping(db, session, started, ended, lock=True):
                order = locked.get(other.work_order_id) or get_work_order(db, tenant_id, other.work_order_id)
                times = _make_room(other, order.order_number, started, ended, data.move_others)
                if other.work_order_id not in locked:
                    raise conflict(CONCURRENT_CHANGE)
                if order.status == "invoiced":
                    raise conflict(f"Order {order.order_number} is invoiced and its time cannot be moved")
                _audit(db, order, AuditAction.WORK_ORDER_SESSION_ADJUSTED, user_id,
                       _set_times(other, *times, user_id, data.reason))
            _audit(db, work_order, AuditAction.WORK_ORDER_SESSION_ADJUSTED, user_id,
                   _set_times(session, started, ended, user_id, data.reason))
            for order_id, order in locked.items():
                _hours_follow(db, order, seconds_before[order_id], user_id)
                if order.worked_seconds != seconds_before[order_id]:
                    approval.recheck(db, order, user_id) or _time_changed(db, order, user_id)
            return _save(db, work_order)
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def reopen(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID,
               user_id: uuid.UUID) -> WorkOrderDB:
        try:
            work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
            if work_order.status not in ("completed", "no_charge"):
                raise conflict("Only a completed, not yet invoiced work order can be reopened")
            _audit(db, work_order, AuditAction.WORK_ORDER_REOPENED, user_id,
                   {"billed_hours": _hours(work_order.billed_hours)})
            _review(db, work_order, "reopened", user_id)
            _open_again(work_order)
            return _save(db, work_order)
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def return_to_technician(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID,
                             user_id: uuid.UUID, comment: str) -> WorkOrderDB:
        """Begär komplettering: the order goes back to the technician with
        what is missing, and stays marked until it is completed again."""
        try:
            work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
            if work_order.status != "completed":
                raise conflict("Only a completed, not yet invoiced work order can be sent back")
            _audit(db, work_order, AuditAction.WORK_ORDER_RETURNED, user_id,
                   {"comment": comment, "billed_hours": _hours(work_order.billed_hours)})
            _review(db, work_order, "returned", user_id, comment)
            _open_again(work_order)
            work_order.returned_at, work_order.returned_by = now(), user_id
            work_order.return_comment = comment
            return _save(db, work_order)
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def approve(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID, user_id: uuid.UUID,
                confirmed: bool = False, expected_total: Decimal | None = None) -> WorkOrderDB:
        """The office has checked the order: it may be invoiced when nothing
        else holds it, at the prices it has now. Hours that cannot be right
        are corrected first; warnings that need it are confirmed, and what
        was confirmed is kept in the history."""
        try:
            work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
            if work_order.status != "completed":
                raise conflict("Only a completed work order can be approved")
            if work_order.approved_at is not None:
                raise conflict(ALREADY_APPROVED)
            basis = _priced_order(db, tenant_id, work_order)["basis"]
            if expected_total is not None and expected_total != basis["total_amount"]:
                raise conflict(TOTAL_CHANGED)
            warnings = billing_check(db, tenant_id, work_order_id)
            if any(each["level"] == "stop" for each in warnings):
                raise conflict(CLOCK_FAR_TOO_LONG)
            to_confirm = [each["text"] for each in warnings if each["level"] == "confirm"]
            if to_confirm and not confirmed:
                raise conflict(CONFIRM_FIRST)
            approval.approve(db, work_order, basis)
            work_order.approved_at, work_order.approved_by = now(), user_id
            comment = "Kontrollerat: " + " ".join(to_confirm) if to_confirm else None
            _review(db, work_order, "approved", user_id, comment)
            _audit(db, work_order, AuditAction.WORK_ORDER_APPROVED, user_id,
                   {"billed_hours": _hours(work_order.billed_hours),
                    "total_amount": _money_text(basis["total_amount"]), "confirmed": to_confirm})
            return _save(db, work_order)
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def mark_invoiced(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID,
                      user_id: uuid.UUID) -> WorkOrderDB:
        try:
            work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
            if work_order.status != "completed":
                raise conflict("Only a completed work order can be invoiced")
            if work_order.approved_at is None:
                raise conflict(NOT_APPROVED)
            if work_order.open_holds:
                raise conflict(WAITS_FOR_INVOICE)
            if work_order.open_backorders:
                raise conflict(WAITS_FOR_PARTS)
            if approval.recheck(db, work_order, user_id):
                # Kept, so that the order is back among those to review.
                db.commit()
                raise conflict(APPROVAL_OUTDATED)
            priced = _priced_order(db, tenant_id, work_order)
            basis = priced["basis"]
            if priced["customer"] is None:
                raise conflict(NO_CUSTOMER)
            if basis["unpriced"]:
                raise conflict(UNPRICED_ROWS)
            billing.freeze(db, tenant_id, work_order, user_id, basis, priced["machine"], priced["customer"])
            work_order.status = "invoiced"
            work_order.invoiced_at = now()
            work_order.invoiced_by = user_id
            _audit(db, work_order, AuditAction.WORK_ORDER_INVOICED, user_id, {
                "billed_hours": _hours(work_order.billed_hours),
                "net_amount": _money_text(basis["net_amount"]),
                "vat_amount": _money_text(basis["vat_amount"]),
                "total_amount": _money_text(basis["total_amount"]),
            })
            return _save(db, work_order)
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def withdraw_approval(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID,
                          user_id: uuid.UUID) -> WorkOrderDB:
        """The office takes its approval back, e.g. to get today's prices."""
        try:
            work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
            if work_order.status != "completed" or work_order.approved_at is None:
                raise conflict("The work order is not approved")
            approval.withdraw(db, work_order, user_id, "Kontoret tog tillbaka godkännandet.")
            return _save(db, work_order)
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def correct_invoice(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID, user_id: uuid.UUID,
                        reason: str, already_sent: bool) -> WorkOrderDB:
        """An invoiced order was wrong. Its invoice basis stays as it is; a
        row that negates it is added, and the order is open for the office
        again: corrected, approved and invoiced as a new version.

        A basis that never left the company is voided. One that was sent,
        booked or exported is credited, and the credit goes to the ERP the
        same way as the invoice did."""
        try:
            work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
            if work_order.status != "invoiced":
                raise conflict(NOT_INVOICED)
            basis = billing.basis_of(db, tenant_id, work_order.id)
            if basis is None:
                raise conflict(NO_BASIS)
            kind = "credit" if already_sent or _exported(db, tenant_id, basis.id) else "void"
            billing.take_back(db, basis, kind, reason, user_id)
            work_order.status = "completed"
            work_order.invoiced_at = work_order.invoiced_by = None
            work_order.approved_at = work_order.approved_by = work_order.approved_basis = None
            _review(db, work_order, "invoice_corrected", user_id, reason)
            _audit(db, work_order, AuditAction.WORK_ORDER_INVOICE_CORRECTED, user_id, {
                "kind": kind, "reason": reason, "version": basis.version,
                "net_amount": _money_text(basis.net_amount), "total_amount": _money_text(basis.total_amount),
            })
            return _save(db, work_order)
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def set_part_price(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID,
                       part_id: uuid.UUID, user_id: uuid.UUID, unit_price: Decimal | None) -> dict:
        """The office's price of a part on this order; None goes back to the
        part's sales price. Logged with the price before and after."""
        try:
            work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
            if work_order.status == "invoiced":
                raise conflict(WORK_ORDER_INVOICED)
            if net_quantities(db, tenant_id, work_order.id).get(part_id, Decimal("0")) <= 0:
                raise conflict(PART_NOT_ON_ORDER)
            part = db.scalar(select(PartDB).where(PartDB.id == part_id, PartDB.tenant_id == tenant_id))
            current = db.scalar(
                select(WorkOrderPartPriceDB).where(
                    WorkOrderPartPriceDB.tenant_id == tenant_id,
                    WorkOrderPartPriceDB.work_order_id == work_order.id,
                    WorkOrderPartPriceDB.part_id == part_id,
                ).with_for_update()
            )
            before = current.unit_price if current is not None else part.unit_price
            if unit_price is None:
                if current is not None:
                    db.delete(current)
            elif current is None:
                db.add(WorkOrderPartPriceDB(
                    tenant_id=tenant_id, work_order_id=work_order.id, part_id=part_id,
                    unit_price=unit_price, set_by=user_id,
                ))
            else:
                current.unit_price = unit_price
                current.set_by = user_id
                current.set_at = now()
            after = unit_price if unit_price is not None else part.unit_price
            if (current is None) != (unit_price is None) or before != after:
                _audit(db, work_order, AuditAction.WORK_ORDER_PRICE_ADJUSTED, user_id, {
                    "article_number": part.article_number,
                    "from": _money_text(before), "to": _money_text(after),
                    "own_price": unit_price is not None,
                })
            approval.recheck(db, work_order, user_id)
            commit(db, unique_constraint="uq_work_order_part_prices_part",
                   duplicate_detail="The change conflicted with a concurrent change. Try again.")
            return WorkOrderService.detail(db, tenant_id, work_order.id)
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def detail(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID) -> dict:
        """Customer, machine card with history, material, sessions, travel,
        photos and the invoice basis."""
        work_order = get_work_order(db, tenant_id, work_order_id)
        priced = _priced_order(db, tenant_id, work_order)
        machine, customer, basis = priced["machine"], priced["customer"], priced["basis"]
        history = machine_history(db, tenant_id, machine.id, exclude=work_order.id) if machine else []

        at = now()
        sessions = [
            {
                "id": session.id,
                "user_id": session.user_id,
                "started_at": session.started_at,
                "ended_at": session.ended_at,
                "seconds": (
                    max(0, int((at - session.started_at).total_seconds())) if session.running
                    else session.seconds
                ),
                "original_started_at": session.original_started_at,
                "original_ended_at": session.original_ended_at,
                "adjusted_at": session.adjusted_at,
                "adjusted_by": session.adjusted_by,
                "adjust_reason": session.adjust_reason,
            }
            for session in work_order.sessions
        ]
        photos = photos_of(db, tenant_id, [work_order.id]).get(work_order.id, [])

        def total(kinds) -> Decimal:
            return sum(
                (line["amount"] for line in basis["lines"] if line["kind"] in kinds and line["amount"] is not None),
                Decimal("0"),
            )

        labor = next(line for line in basis["lines"] if line["kind"] == "labor")
        return {
            "work_order": work_order,
            "customer": customer,
            "machine": machine,
            "machine_history": history,
            "lines": priced["lines"],
            "material_events": material_events(db, tenant_id, work_order.id),
            "sessions": sessions,
            "charges": priced["charges"],
            "photos": photos,
            "text_versions": _text_versions(db, work_order),
            "hourly_rate": basis["hourly_rate"],
            "hours": labor["quantity"],
            "labor_amount": labor["amount"],
            "parts_amount": total({"part"}),
            "charges_amount": total({"travel_time", "callout", "mileage", "external"}),
            "unpriced_charges": basis["unpriced"],
            "total_amount": basis["net_amount"],
            "basis": basis,
            "invoice_facts": billing.work_facts(db, tenant_id, work_order),
            "invoices": _invoices(db, tenant_id, work_order.id),
            "campaign": priced["campaign"],
            "invoice_holds": work_order.invoice_holds,
            "backorders": backorders.listed(db, tenant_id, work_order),
            **templates_service.of_order(db, work_order),
            "reviews": _reviews(db, work_order),
        }


def _exported(db: Session, tenant_id: uuid.UUID, basis_id: uuid.UUID) -> bool:
    return db.scalar(select(IntegrationRunOrderDB.run_id).where(
        IntegrationRunOrderDB.tenant_id == tenant_id, IntegrationRunOrderDB.basis_id == basis_id).limit(1)) is not None


def _invoices(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID) -> list[dict]:
    """Every invoice of the order and what took one back, oldest first."""
    return [
        {
            "id": basis.id, "version": basis.version, "kind": basis.kind, "corrects_id": basis.corrects_id,
            "reason": basis.reason, "created_at": basis.created_at, "created_by": basis.created_by,
            "total_amount": basis.total_amount, "exported": _exported(db, tenant_id, basis.id),
        }
        for basis in billing.bases_of(db, tenant_id, work_order_id)
    ]


def _part_lines(db: Session, tenant_id: uuid.UUID, work_order: WorkOrderDB) -> list[dict]:
    """The parts on the order (withdrawn minus returned), with their lots
    and the price they are billed at."""
    net = net_quantities(db, tenant_id, work_order.id)
    parts = {
        p.id: p
        for p in db.scalars(
            select(PartDB).where(PartDB.tenant_id == tenant_id, PartDB.id.in_(list(net)))
        )
    } if net else {}
    own_prices = billing.part_prices(db, tenant_id, work_order.id)
    lot_net = {key: quantity for key, quantity in net_lot_quantities(db, tenant_id, work_order.id).items()
               if quantity > 0}
    lots_by_id = {
        lot.id: lot
        for lot in db.scalars(
            select(StockLotDB).where(
                StockLotDB.tenant_id == tenant_id,
                StockLotDB.id.in_([lot_id for _, lot_id in lot_net]),
            )
        )
    } if lot_net else {}
    lines = []
    for part_id, quantity in net.items():
        part = parts.get(part_id)
        if part is None or quantity <= 0:
            continue
        price = own_prices.get(part.id, part.unit_price)
        lines.append({
            "part_id": part.id,
            "article_number": part.article_number,
            "name": part.name,
            "location": part.location,
            "unit": part.unit,
            "quantity": quantity,
            "unit_price": price,
            "list_price": part.unit_price,
            "price_adjusted": part.id in own_prices,
            # Litres and metres have three decimals; amounts are
            # rounded to whole öre, halves up, as on an invoice.
            "amount": billing.money(price * quantity),
            "lots": sorted(
                (
                    {
                        "lot_id": lot_id,
                        "number": lots_by_id[lot_id].number,
                        "best_before": lots_by_id[lot_id].best_before,
                        "quantity": lot_quantity,
                    }
                    for (line_part, lot_id), lot_quantity in lot_net.items()
                    if line_part == part.id
                ),
                key=lambda lot: lot["number"],
            ),
        })
    lines.sort(key=lambda line: line["name"].lower())
    return lines


def _priced_order(db: Session, tenant_id: uuid.UUID, work_order: WorkOrderDB) -> dict:
    """The order's machine, customer, parts, travel rows and invoice basis:
    frozen once invoiced, as approved while the approval holds, else
    computed from today's prices."""
    machine, customer = billing.machine_and_customer(db, tenant_id, work_order)
    prices = billing.company_prices(db, tenant_id)
    campaign = billing.order_campaign(db, tenant_id, work_order)
    rate, source = billing.order_rate(work_order, customer, prices)
    lines = _part_lines(db, tenant_id, work_order)
    charges = billing.charge_rows(charges_of(db, tenant_id, work_order.id), prices, rate)
    frozen = billing.basis_of(db, tenant_id, work_order.id)
    basis = billing.frozen_basis(frozen) if frozen is not None else approval.approved_basis(db, work_order)
    if basis is not None:
        # The parts and rows at the prices they were invoiced or approved at.
        settled = {line["ref_id"]: line["unit_price"] for line in basis["lines"] if line["ref_id"] is not None}
        for line in lines:
            if line["part_id"] in settled:
                line["unit_price"] = settled[line["part_id"]]
                line["amount"] = billing.money(line["unit_price"] * line["quantity"])
        for row in charges:
            if settled.get(row["id"]) is not None:
                row["unit_price"] = settled[row["id"]]
                row["amount"] = billing.money(row["unit_price"] * row["quantity"])
    else:
        hours = (
            Decimal(work_order.billed_hours)
            if work_order.billed_hours is not None
            else billable_hours(elapsed_seconds(work_order))
        )
        basis = billing.compute_basis(
            prices=prices, hours=hours, hourly_rate=rate, rate_source=source, customer=customer,
            charges=charges, lines=lines, campaign=campaign,
        )
    return {"machine": machine, "customer": customer, "lines": lines, "charges": charges,
            "basis": billing.with_discounts(basis, campaign), "campaign": campaign}


work_order_service = WorkOrderService()


def priced_basis(db: Session, tenant_id: uuid.UUID, work_order: WorkOrderDB) -> dict:
    """The order's invoice basis as the office sees it: frozen once
    invoiced, else at today's prices. Read-only."""
    return _priced_order(db, tenant_id, work_order)["basis"]


# -------------------------
# Billing check: suspected leakage before invoicing
# -------------------------

# Parts sold for less than purchase price × this are flagged.
LOW_MARGIN = Decimal("1.15")
# A clock that ran longer without a pause, or a person's day on one order
# with more hours, was probably forgotten. Beyond MAX_SESSION it is certain.
LONG_SESSION = timedelta(hours=12)
LONG_DAY = timedelta(hours=16)


def _comma(value: Decimal, decimals: int | None = None) -> str:
    """A number as Swedish text: 2,5."""
    text = f"{Decimal(value).normalize():f}" if decimals is None else f"{value:.{decimals}f}"
    return text.replace(".", ",")


def _long_times(db: Session, work_order: WorkOrderDB) -> list[dict]:
    """Clocks that were probably forgotten, while the hours to bill still
    follow them. Hours the office has lowered are already dealt with."""
    worked = work_order.worked_seconds
    if work_order.billed_hours is None or not worked or work_order.billed_hours < billable_hours(worked):
        return []
    sessions = [each for each in work_order.sessions if each.user_id and each.started_at and each.ended_at]
    emails = dict(db.execute(
        select(UserDB.id, UserDB.email).where(UserDB.id.in_({each.user_id for each in sessions}))
    ).all()) if sessions else {}
    zone = ZoneInfo(settings.WORKSHOP_TIMEZONE)

    def who(user_id: uuid.UUID) -> str:
        return billing.person_name(emails[user_id]) if user_id in emails else "Okänd användare"

    found, days = [], {}
    for each in sessions:
        length = timedelta(seconds=each.seconds)
        if length > LONG_SESSION:
            start, end = (moment.astimezone(zone).strftime("%Y-%m-%d %H:%M") for moment in (each.started_at, each.ended_at))
            too_long = length > MAX_SESSION
            found.append({
                "code": "long_session", "level": "stop" if too_long else "confirm",
                "text": f"{who(each.user_id)}: klockan gick {_comma(Decimal(each.seconds) / 3600, 1)} h i sträck, "
                        f"{start} till {end}. "
                        + ("Rätta arbetspasset eller de debiterade timmarna innan ordern kan godkännas." if too_long
                           else "Stämmer det, eller glömdes klockan på?"),
            })
        else:
            key = (each.user_id, billing.local_day(each.started_at))
            days[key] = days.get(key, 0) + each.seconds
    for (user_id, day), seconds in days.items():
        if timedelta(seconds=seconds) > LONG_DAY:
            found.append({"code": "long_day", "level": "confirm",
                          "text": f"{who(user_id)} har {_comma(Decimal(seconds) / 3600, 1)} h på ordern "
                                  f"{day.isoformat()}. Stämmer det?"})
    return found


def _material_gaps(db: Session, work_order: WorkOrderDB) -> list[dict]:
    """Material that seems to be missing, and notes that say another
    amount than what is booked, unless somebody has decided about it."""
    known = records.of_order(db, work_order.tenant_id, work_order.id)
    found = []
    for each in materials.missing(db, work_order.tenant_id, [work_order])[work_order.id]:
        row = known.get(each.key)
        if not records.is_settled(row, each):
            found.append({"code": each.kind, "level": "confirm" if materials.needs_confirming(each) else "info",
                          "text": each.description, "deviation_id": row.id if row else None})
    return found


def billing_check(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID) -> list[dict]:
    """What may make the invoice wrong, for the office before it approves:
    times that cannot be right, an order without time or customer, many
    hours without material, rows at 0 kr, parts with low margin, and billed
    hours far from the clock. Internal: shows purchase prices.

    level: "info" is only shown, "confirm" must be confirmed by whoever
    approves, "stop" has to be corrected first."""
    work_order = get_work_order(db, tenant_id, work_order_id)
    priced = _priced_order(db, tenant_id, work_order)
    lines = priced["basis"]["lines"]
    warnings: list[dict] = _long_times(db, work_order)

    def warn(code: str, text: str, level: str = "info") -> None:
        warnings.append({"code": code, "level": level, "text": text})

    labor = next(line for line in lines if line["kind"] == "labor")
    parts = [line for line in lines if line["kind"] == "part"]
    hours = Decimal(labor["quantity"])
    clock = Decimal(work_order.worked_seconds) / Decimal(3600)
    if priced["customer"] is None:
        warn("no_customer", "Ordern har ingen kund. Välj kund innan den faktureras.")
    if work_order.billed_hours is not None and not work_order.worked_seconds:
        if hours == 0:
            warn("no_time", "Ingen arbetstid är registrerad, så inget arbete debiteras. Har teknikern glömt klockan?",
                 "info" if len(lines) > 1 else "confirm")
    differ = materials.hours_differ(hours, clock) if work_order.billed_hours is not None else None
    if differ == "above":
        warn("hours_above_clock", f"Debiterade timmar ({_comma(hours)}) är betydligt fler än klockan visade "
                                  f"({_comma(clock, 1)} h).", "confirm")
    gaps = _material_gaps(db, work_order) if work_order.status != "invoiced" else []
    warnings += gaps
    if hours >= materials.MANY_HOURS and not parts and not gaps:
        warn("hours_without_parts",
             f"{_comma(hours)} h arbete men inget material. Har delar tagits utan att registreras?")
    template = templates_service.of_order(db, work_order)["template"]
    included = {row.part_id for row in template.parts} if template and template.billing != "normal" else set()
    for line in lines:
        if line["ref_id"] in included and line["kind"] == "part":
            # Material of an agreed price is to be at 0 kr, and nothing else.
            if line["amount"]:
                warn("included_charged", f"{line['description']} {materials.BILLING_TEXT[template.billing]} enligt mallen "
                                         f"{template.name} men debiteras. Sätt 0 kr på raden om det inte ska med.", "confirm")
        elif line["unit_price"] is not None and Decimal(line["unit_price"]) == 0:
            warn("zero_price", f"{line['description']} står på 0 kr.")
    if parts:
        purchase = dict(db.execute(
            select(PartDB.id, PartDB.purchase_price).where(
                PartDB.tenant_id == tenant_id, PartDB.id.in_([line["ref_id"] for line in parts]))
        ).all())
        for line in parts:
            cost = purchase.get(line["ref_id"])
            if cost is None or line["unit_price"] is None or Decimal(line["unit_price"]) == 0:
                continue
            sold = Decimal(line["unit_price"]) * (1 - Decimal(line["discount_percent"]) / 100)
            if sold < Decimal(cost) * LOW_MARGIN:
                warn("low_margin", f"Låg marginal på {line['description']}: säljs för {_comma(sold, 2)} "
                                   f"kr/{line['unit']}, inköp {_comma(Decimal(cost), 2)} kr.")
    if differ == "below":
        warn("hours_below_clock", f"Debiterade timmar ({_comma(hours)}) är betydligt färre än klockan visade "
                                  f"({_comma(clock, 1)} h).")
    return warnings
