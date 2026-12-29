"""Attendance: when people come, take breaks and leave.

Apart from the clock on work orders, which decides what is billed: nothing
here changes an invoice basis. A break and Stämpla ut pause the job whose
clock the person has running, by the same rules as Pausa, and coming back
from the break starts it again.

The report sets attendance beside the time on jobs. It is off until the
company turns it on, and everyone sees their own row in it.
"""

import uuid

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.audit.service import AuditAction, record
from app.core.config import settings
from app.security.models import UserDB
from app.security.permissions import Permission, UserRole, has_permission
from app.workshop.billing import local_day, person_name, settings_row
from app.workshop.common import (
    CONCURRENT_CHANGE,
    INTERNAL_ORDER_NUMBERS,
    commit,
    conflict,
    is_office,
    not_found,
    now,
)
from app.workshop.dependencies import WorkshopActor
from app.workshop.models import WorkBreakDB, WorkDayDB, WorkOrderDB, WorkSessionDB, WorkshopSettingsDB
from app.workshop.reports import tenant_name
from app.workshop.tables import CSV_MEDIA_TYPE, XLSX_MEDIA_TYPE, Column, Table, to_csv, to_xlsx
from app.workshop.work_breaks import claim_person, end_break
from app.workshop.work_order_service import WorkOrderService, action_time


NOT_CLOCKED_IN = "You are not clocked in"
NOT_YOUR_DAY = "Only the office can change someone else's time"
DAY_STOPS_BEFORE_START = "The day must end after it starts"
DAY_IN_FUTURE = "The time cannot be in the future"
DAY_TOO_LONG = "A day at work is at most 24 hours"
DAY_OVERLAPS = "The time overlaps another day of the same person"
DAY_NEEDS_STOP = "Give when the day ended"
BREAKS_DO_NOT_FIT = "Breaks must be within the day and not overlap"
PERIOD_TOO_LONG = "The period is at most 92 days"
PERIOD_BACKWARDS = "The period ends before it starts"

MAX_DAY = timedelta(hours=24)
MAX_PERIOD_DAYS = 92
# A day still open after this long is one nobody clocked out from: its
# length is unknown, so it is not counted until somebody corrects it.
FORGOTTEN_AFTER = timedelta(hours=16)
LONG_DAY = timedelta(hours=12)
BREAK_EXPECTED_AFTER = timedelta(hours=5)

# The report suggests a talk when at least a day of attendance has less
# than half of it on jobs. It says nothing about why.
FOLLOW_UP_HOURS = 8
FOLLOW_UP_SHARE = 0.5

Interval = tuple[datetime, datetime]


# -------------------------
# Time arithmetic
# -------------------------

def _forgotten(day: WorkDayDB, at: datetime) -> bool:
    return day.ended_at is None and at - day.started_at > FORGOTTEN_AFTER


def _worked(day: WorkDayDB, at: datetime) -> list[Interval]:
    """The parts of the day between the breaks; none for a forgotten day."""
    if _forgotten(day, at):
        return []
    end = day.ended_at or max(at, day.started_at)
    parts, start = [], day.started_at
    for each in day.breaks:
        if each.started_at > start:
            parts.append((start, min(each.started_at, end)))
        start = max(start, each.ended_at or end)
    if end > start:
        parts.append((start, end))
    return parts


def _seconds(parts: list[Interval]) -> int:
    return int(sum((end - start).total_seconds() for start, end in parts))


def _shared(a: list[Interval], b: list[Interval]) -> int:
    """Seconds covered by both; neither list overlaps itself."""
    return int(sum(
        max(0.0, (min(end, other_end) - max(start, other_start)).total_seconds())
        for start, end in a for other_start, other_end in b
    ))


def _day_start(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=ZoneInfo(settings.WORKSHOP_TIMEZONE))


def _check_period(date_from: date, date_to: date) -> None:
    detail = PERIOD_BACKWARDS if date_to < date_from else (
        PERIOD_TOO_LONG if (date_to - date_from).days >= MAX_PERIOD_DAYS else None)
    if detail:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


# -------------------------
# Reading
# -------------------------

def _days(db: Session, tenant_id: uuid.UUID, date_from: date, date_to: date, user_id: uuid.UUID | None):
    query = select(WorkDayDB).where(
        WorkDayDB.tenant_id == tenant_id,
        WorkDayDB.started_at >= _day_start(date_from),
        WorkDayDB.started_at < _day_start(date_to + timedelta(days=1)),
    )
    if user_id is not None:
        query = query.where(WorkDayDB.user_id == user_id)
    return list(db.scalars(query.order_by(WorkDayDB.started_at, WorkDayDB.id)))


def _sessions(db: Session, tenant_id: uuid.UUID, date_from: date, date_to: date, user_id: uuid.UUID | None):
    """(user, order number, start, stop) of the work on jobs that touches
    the period or the day after it, where a night shift may end."""
    at = now()
    query = (
        select(WorkSessionDB.user_id, WorkOrderDB.order_number, WorkSessionDB.started_at,
               func.coalesce(WorkSessionDB.ended_at, at))
        .join(WorkOrderDB, (WorkOrderDB.id == WorkSessionDB.work_order_id)
              & (WorkOrderDB.tenant_id == WorkSessionDB.tenant_id))
        .where(
            WorkSessionDB.tenant_id == tenant_id,
            WorkSessionDB.started_at.is_not(None),
            WorkSessionDB.started_at < _day_start(date_to + timedelta(days=2)),
            or_(WorkSessionDB.ended_at.is_(None), WorkSessionDB.ended_at > _day_start(date_from)),
        )
    )
    if user_id is not None:
        query = query.where(WorkSessionDB.user_id == user_id)
    return [(who, number, start, max(start, end)) for who, number, start, end in db.execute(query)]


def _on_jobs(sessions) -> dict[uuid.UUID, list[Interval]]:
    """The time on customers' jobs per person, without the standing internal
    orders."""
    result = defaultdict(list)
    for who, number, start, end in sessions:
        if number not in INTERNAL_ORDER_NUMBERS:
            result[who].append((start, end))
    return result


def _day_out(day: WorkDayDB, jobs: list[Interval], at: datetime) -> dict:
    worked = _worked(day, at)
    present = _seconds(worked)
    forgotten = _forgotten(day, at)
    end = day.ended_at or at
    longest = max(((stop - start) for start, stop in worked), default=timedelta())
    flags = []
    if forgotten:
        flags.append("forgotten")
    elif end - day.started_at > LONG_DAY:
        flags.append("long")
    if not day.breaks and longest > BREAK_EXPECTED_AFTER:
        flags.append("no_break")
    return {
        "id": day.id, "user_id": day.user_id, "date": local_day(day.started_at),
        "started_at": day.started_at, "ended_at": day.ended_at,
        "breaks": [{"started_at": each.started_at, "ended_at": each.ended_at} for each in day.breaks],
        "break_seconds": 0 if forgotten else int((end - day.started_at).total_seconds()) - present,
        "present_seconds": present, "job_seconds": min(present, _shared(worked, jobs)), "flags": flags,
        "clocked": day.clocked, "adjusted_at": day.adjusted_at, "adjusted_by": day.adjusted_by,
        "added_by": day.added_by, "adjust_reason": day.adjust_reason,
    }


def _open_day(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> WorkDayDB | None:
    return db.scalar(select(WorkDayDB).where(
        WorkDayDB.tenant_id == tenant_id, WorkDayDB.user_id == user_id, WorkDayDB.ended_at.is_(None),
    ).execution_options(populate_existing=True))


def report_enabled(db: Session, tenant_id: uuid.UUID) -> bool:
    row = db.get(WorkshopSettingsDB, tenant_id)
    return row is not None and row.staff_report_enabled


def mine(db: Session, actor: WorkshopActor) -> dict:
    """The person's clock: the open day, and whether the report is on."""
    day = _open_day(db, actor.tenant_id, actor.user_id)
    return {
        "day": _day_out(day, [], now()) if day is not None else None,
        "report_enabled": report_enabled(db, actor.tenant_id),
    }


def _whose(actor: WorkshopActor, permission: Permission) -> uuid.UUID | None:
    """None for everyone, for a role with `permission`; else the caller."""
    return None if has_permission(actor.role, permission) else actor.user_id


def _people(db: Session, tenant_id: uuid.UUID, only: uuid.UUID | None, seen: set[uuid.UUID]) -> list[dict]:
    """Everyone who may clock in, and whoever has time in the period
    although they have left."""
    query = select(UserDB.id, UserDB.email).where(UserDB.tenant_id == tenant_id)
    if only is not None:
        query = query.where(UserDB.id == only)
    else:
        query = query.where(or_(
            UserDB.is_active.is_(True) & (UserDB.role != UserRole.VIEWER.value), UserDB.id.in_(seen),
        ))
    return [{"id": who, "email": email} for who, email in db.execute(query.order_by(UserDB.email))]


def listed(db: Session, actor: WorkshopActor, date_from: date, date_to: date, own: bool = False) -> dict:
    """The days that start in the period: everyone's for the office, else
    the caller's own."""
    _check_period(date_from, date_to)
    only = actor.user_id if own else _whose(actor, Permission.MANAGE_WORK_ORDERS)
    at = now()
    days = _days(db, actor.tenant_id, date_from, date_to, only)
    jobs = _on_jobs(_sessions(db, actor.tenant_id, date_from, date_to, only))
    return {
        "people": _people(db, actor.tenant_id, only, {day.user_id for day in days}),
        "days": [_day_out(day, jobs[day.user_id], at) for day in days],
    }


# -------------------------
# The clock
# -------------------------

def press(db: Session, actor: WorkshopActor, action: str, at: datetime | None) -> dict:
    """Stämpla in ("in"), Rast ("break"), Tillbaka ("resume") or Stämpla ut
    ("out"). A press that is already true changes nothing. `at` is when it
    was made on a phone that was offline; times never go backwards."""
    try:
        pressed = action_time(at)
        tenant_id, user_id = actor.tenant_id, actor.user_id
        claim_person(db, tenant_id, user_id)
        day = _open_day(db, tenant_id, user_id)
        job = None
        if action == "in":
            if day is None:
                previous = db.scalar(select(func.max(WorkDayDB.ended_at)).where(
                    WorkDayDB.tenant_id == tenant_id, WorkDayDB.user_id == user_id))
                db.add(WorkDayDB(tenant_id=tenant_id, user_id=user_id,
                                 started_at=max(pressed, previous) if previous else pressed))
        elif day is None:
            raise conflict(NOT_CLOCKED_IN)
        else:
            # Never before the day's last press.
            pressed = max([pressed, day.started_at, *(each.ended_at or each.started_at for each in day.breaks)])
            if action == "resume":
                ended = end_break(db, tenant_id, user_id, pressed)
                job = ended.paused_order_id if ended is not None else None
            elif action == "break" and day.open_break is None:
                day.breaks.append(WorkBreakDB(
                    tenant_id=tenant_id, started_at=pressed,
                    paused_order_id=WorkOrderService.stop_running(db, tenant_id, user_id, pressed),
                ))
            elif action == "out":
                WorkOrderService.stop_running(db, tenant_id, user_id, pressed)
                end_break(db, tenant_id, user_id, pressed)
                day.ended_at = pressed
        db.flush()
        if job is not None and _goes_on(db, actor, job):
            # Commits the end of the break as well.
            WorkOrderService.start(db, tenant_id, job, user_id, actor.role, pressed)
        else:
            commit(db, unique_constraint="uq_work_days_open_user", duplicate_detail=CONCURRENT_CHANGE)
        return mine(db, actor)
    except Exception:
        db.rollback()
        raise


def close_day(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Clock out a person whose account is closed, in the caller's
    transaction."""
    claim_person(db, tenant_id, user_id)
    day = _open_day(db, tenant_id, user_id)
    if day is None:
        return
    end_break(db, tenant_id, user_id, now())
    day.ended_at = max([now(), day.started_at])


def _goes_on(db: Session, actor: WorkshopActor, order_id: uuid.UUID) -> bool:
    """Whether the job the break paused is still the person's to go on with."""
    order = db.scalar(select(WorkOrderDB).where(
        WorkOrderDB.id == order_id, WorkOrderDB.tenant_id == actor.tenant_id,
    ).with_for_update())
    return (order is not None and order.status == "paused" and order.running_session is None
            and order.assigned_to == actor.user_id)


# -------------------------
# Corrections
# -------------------------

def _check_times(data, current: datetime) -> None:
    end = data.ended_at or current
    if data.started_at > current or end > current:
        raise conflict(DAY_IN_FUTURE)
    if end <= data.started_at:
        raise conflict(DAY_STOPS_BEFORE_START)
    if data.ended_at is not None and end - data.started_at > MAX_DAY:
        raise conflict(DAY_TOO_LONG)
    previous = data.started_at
    for index, each in enumerate(data.breaks):
        open_ended = each.ended_at is None
        if open_ended and (data.ended_at is not None or index != len(data.breaks) - 1):
            raise conflict(BREAKS_DO_NOT_FIT)
        stop = each.ended_at or end
        if each.started_at < previous or stop < each.started_at or stop > end:
            raise conflict(BREAKS_DO_NOT_FIT)
        previous = stop


def _check_free(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, data, day_id: uuid.UUID | None) -> None:
    query = select(WorkDayDB.id).where(
        WorkDayDB.tenant_id == tenant_id, WorkDayDB.user_id == user_id,
        or_(WorkDayDB.ended_at.is_(None), WorkDayDB.ended_at > data.started_at),
    )
    if data.ended_at is not None:
        query = query.where(WorkDayDB.started_at < data.ended_at)
    if day_id is not None:
        query = query.where(WorkDayDB.id != day_id)
    if db.scalar(query.limit(1)) is not None:
        raise conflict(DAY_OVERLAPS)


def _times(started_at: datetime, ended_at: datetime | None, breaks) -> dict:
    def text(value):
        return value.isoformat() if value else None
    return {
        "started_at": text(started_at), "ended_at": text(ended_at),
        "breaks": [{"started_at": text(each.started_at), "ended_at": text(each.ended_at)} for each in breaks],
    }


def _log(db: Session, actor: WorkshopActor, action: AuditAction, user_id: uuid.UUID,
         day_id: uuid.UUID | None, details: dict) -> None:
    email = db.scalar(select(UserDB.email).where(UserDB.id == user_id, UserDB.tenant_id == actor.tenant_id))
    record(db, action, tenant_id=actor.tenant_id, actor_id=actor.user_id, entity_type="work_day",
           entity_id=day_id, details={"email": email, **details})


def _may_change(actor: WorkshopActor, user_id: uuid.UUID) -> None:
    if user_id != actor.user_id and not is_office(actor.role):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_YOUR_DAY)


def _find(db: Session, tenant_id: uuid.UUID, day_id: uuid.UUID) -> WorkDayDB:
    """The day, with its person's attendance held."""
    query = select(WorkDayDB).where(WorkDayDB.id == day_id, WorkDayDB.tenant_id == tenant_id)
    day = db.scalar(query)
    if day is None:
        raise not_found("Work day")
    claim_person(db, tenant_id, day.user_id)
    day = db.scalar(query.execution_options(populate_existing=True))
    if day is None:
        raise not_found("Work day")
    return day


def add_day(db: Session, actor: WorkshopActor, data) -> dict:
    """Write in a day nobody clocked."""
    try:
        user_id = data.user_id or actor.user_id
        _may_change(actor, user_id)
        if db.scalar(select(UserDB.id).where(UserDB.id == user_id, UserDB.tenant_id == actor.tenant_id)) is None:
            raise not_found("User")
        claim_person(db, actor.tenant_id, user_id)
        if data.ended_at is None:
            raise conflict(DAY_NEEDS_STOP)
        _check_times(data, now())
        _check_free(db, actor.tenant_id, user_id, data, None)
        day = WorkDayDB(
            id=uuid.uuid4(), tenant_id=actor.tenant_id, user_id=user_id, started_at=data.started_at,
            ended_at=data.ended_at, added_by=actor.user_id, adjust_reason=data.reason,
        )
        day.breaks = [WorkBreakDB(tenant_id=actor.tenant_id, started_at=each.started_at, ended_at=each.ended_at)
                      for each in data.breaks]
        db.add(day)
        _log(db, actor, AuditAction.WORK_DAY_ADDED, user_id, day.id,
             {"to": _times(data.started_at, data.ended_at, data.breaks)})
        commit(db)
        return _single(db, actor.tenant_id, day.id)
    except Exception:
        db.rollback()
        raise


def adjust_day(db: Session, actor: WorkshopActor, day_id: uuid.UUID, data) -> dict:
    """Correct a day, or end one somebody forgot to clock out from. What the
    clock said is kept, and the change is logged."""
    try:
        day = _find(db, actor.tenant_id, day_id)
        _may_change(actor, day.user_id)
        if day.ended_at is not None and data.ended_at is None:
            raise conflict(DAY_NEEDS_STOP)
        _check_times(data, now())
        _check_free(db, actor.tenant_id, day.user_id, data, day.id)
        before = _times(day.started_at, day.ended_at, day.breaks)
        after = _times(data.started_at, data.ended_at, data.breaks)
        if before != after:
            if day.clocked is None and day.added_by is None:
                day.clocked = before
            paused = day.open_break.paused_order_id if day.open_break is not None else None
            day.started_at, day.ended_at = data.started_at, data.ended_at
            day.adjusted_at, day.adjusted_by, day.adjust_reason = now(), actor.user_id, data.reason
            day.breaks.clear()
            # The old rows go before the new ones come: one open break a day.
            db.flush()
            day.breaks.extend(
                WorkBreakDB(tenant_id=actor.tenant_id, started_at=each.started_at, ended_at=each.ended_at,
                            paused_order_id=paused if each.ended_at is None else None)
                for each in data.breaks
            )
            _log(db, actor, AuditAction.WORK_DAY_ADJUSTED, day.user_id, day.id, {"from": before, "to": after, "reason": data.reason})
        commit(db)
        return _single(db, actor.tenant_id, day_id)
    except Exception:
        db.rollback()
        raise


def remove_day(db: Session, actor: WorkshopActor, day_id: uuid.UUID) -> None:
    """Take away a day clocked by mistake; its times stay in the log."""
    try:
        day = _find(db, actor.tenant_id, day_id)
        _log(db, actor, AuditAction.WORK_DAY_REMOVED, day.user_id, day.id,
             {"from": _times(day.started_at, day.ended_at, day.breaks)})
        db.delete(day)
        commit(db)
    except Exception:
        db.rollback()
        raise


def _single(db: Session, tenant_id: uuid.UUID, day_id: uuid.UUID) -> dict:
    day = db.scalar(select(WorkDayDB).where(WorkDayDB.id == day_id, WorkDayDB.tenant_id == tenant_id)
                    .execution_options(populate_existing=True))
    first = local_day(day.started_at)
    jobs = _on_jobs(_sessions(db, tenant_id, first, first, day.user_id))
    return _day_out(day, jobs[day.user_id], now())


# -------------------------
# The file for payroll
# -------------------------

FLAG_TEXT = {"forgotten": "Utstämpling saknas", "long": "Över 12 timmar", "no_break": "Ingen rast stämplad"}

DAY_COLUMNS = [
    Column("Namn", width=22), Column("E-post", width=28), Column("Datum", "date", 12),
    Column("In", "datetime", 18), Column("Ut", "datetime", 18), Column("Rast h", "quantity", 9, total=True),
    Column("Närvaro h", "quantity", 11, total=True), Column("På order h", "quantity", 11, total=True),
    Column("Övrig tid h", "quantity", 11, total=True), Column("Ändrad", "yes_no", 9), Column("Anmärkning", width=30),
]


def _hours(seconds: int) -> Decimal:
    return (Decimal(seconds) / Decimal(3600)).quantize(Decimal("0.01"))


def days_file(db: Session, actor: WorkshopActor, date_from: date, date_to: date,
              file_format: str) -> tuple[bytes, str, str]:
    """Every day of the period, a row each. Hours as clocked: overtime and
    unsocial hours follow each company's agreement and are not worked out."""
    data = listed(db, actor, date_from, date_to)
    email = {person["id"]: person["email"] for person in data["people"]}
    rows = []
    for day in sorted(data["days"], key=lambda each: (email[each["user_id"]], each["started_at"])):
        present, job = _hours(day["present_seconds"]), _hours(day["job_seconds"])
        rows.append([
            person_name(email[day["user_id"]]), email[day["user_id"]], day["date"], day["started_at"],
            day["ended_at"], _hours(day["break_seconds"]), present, job, present - job,
            day["adjusted_at"] is not None or day["added_by"] is not None,
            ", ".join(FLAG_TEXT[flag] for flag in day["flags"]) or None,
        ])
    table = Table("Tider", DAY_COLUMNS, rows)
    name = f"tider-{date_from.isoformat()}-{date_to.isoformat()}"
    if file_format == "csv":
        return to_csv(table), CSV_MEDIA_TYPE, f"{name}.csv"
    info = [("Företag", tenant_name(db, actor.tenant_id)), ("Från och med", date_from), ("Till och med", date_to)]
    return to_xlsx([table], info), XLSX_MEDIA_TYPE, f"{name}.xlsx"


# -------------------------
# The work report
# -------------------------

@dataclass
class _Person:
    present: int = 0
    job: int = 0
    # Work on jobs while not clocked in: the share would be wrong with it.
    unclocked: int = 0
    unfinished_days: int = 0
    jobs_done: int = 0
    done_seconds: float = 0
    billed_hours: Decimal = field(default_factory=lambda: Decimal(0))


def report(db: Session, actor: WorkshopActor, date_from: date, date_to: date, own: bool = False) -> dict:
    """Attendance beside work on jobs, per person: everyone for whoever
    leads the staff, else the caller's own row with the same figures."""
    _check_period(date_from, date_to)
    if not report_enabled(db, actor.tenant_id):
        return {"enabled": False, "people": []}
    only = actor.user_id if own else _whose(actor, Permission.VIEW_STAFF_REPORT)
    at = now()
    first, last = _day_start(date_from), _day_start(date_to + timedelta(days=1))
    figures: dict[uuid.UUID, _Person] = defaultdict(_Person)
    worked: dict[uuid.UUID, list[Interval]] = defaultdict(list)
    jobs = _on_jobs(_sessions(db, actor.tenant_id, date_from, date_to, only))
    # The night shift that began the day before belongs to that day, but
    # work on jobs during it was done while clocked in.
    for day in _days(db, actor.tenant_id, date_from - timedelta(days=1), date_to, only):
        parts = _worked(day, at)
        worked[day.user_id] += parts
        if day.started_at < first:
            continue
        person = figures[day.user_id]
        person.present += _seconds(parts)
        person.job += _shared(parts, jobs[day.user_id])
        person.unfinished_days += _forgotten(day, at)
    for who, spans in jobs.items():
        inside = [(max(start, first), min(end, last)) for start, end in spans if end > first and start < last]
        unclocked = _seconds(inside) - _shared(inside, worked[who])
        if unclocked > 0:
            figures[who].unclocked = unclocked
    _add_finished(db, actor.tenant_id, first, last, only, figures)
    return {"enabled": True, "people": [
        _report_row(person, figures[person["id"]])
        for person in _people(db, actor.tenant_id, only, set(figures))
    ]}


def _add_finished(db: Session, tenant_id: uuid.UUID, first: datetime, last: datetime, only: uuid.UUID | None,
                  figures: dict[uuid.UUID, _Person]) -> None:
    """The jobs finished in the period. Hours billed on a job that several
    worked on are shared by the time each put in."""
    finished = select(WorkOrderDB.id, WorkOrderDB.billed_hours).where(
        WorkOrderDB.tenant_id == tenant_id, WorkOrderDB.completed_at >= first, WorkOrderDB.completed_at < last,
        WorkOrderDB.status.in_(("completed", "invoiced", "no_charge")),
    )
    billed = dict(db.execute(finished).all())
    seconds: dict[uuid.UUID, dict[uuid.UUID, int]] = defaultdict(dict)
    for order_id, who, total in db.execute(
        select(WorkSessionDB.work_order_id, WorkSessionDB.user_id, func.sum(WorkSessionDB.seconds))
        .where(WorkSessionDB.tenant_id == tenant_id, WorkSessionDB.user_id.is_not(None),
               WorkSessionDB.work_order_id.in_(finished.with_only_columns(WorkOrderDB.id)))
        .group_by(WorkSessionDB.work_order_id, WorkSessionDB.user_id)
    ):
        seconds[order_id][who] = total
    for order_id, shares in seconds.items():
        total = sum(shares.values())
        for who, own in shares.items():
            if only is not None and who != only:
                continue
            person = figures[who]
            person.jobs_done += 1
            person.done_seconds += own
            if total:
                person.billed_hours += Decimal(billed[order_id] or 0) * own / total


def _report_row(person: dict, figures: _Person) -> dict:
    job = min(figures.job, figures.present)
    share = job / figures.present if figures.present else None
    return {
        "user_id": person["id"], "email": person["email"],
        "present_seconds": figures.present, "job_seconds": job, "other_seconds": figures.present - job,
        "unclocked_job_seconds": figures.unclocked, "unfinished_days": figures.unfinished_days,
        "job_share": share, "jobs_done": figures.jobs_done, "billed_hours": figures.billed_hours,
        "done_seconds": int(figures.done_seconds),
        "follow_up": share is not None and figures.present >= FOLLOW_UP_HOURS * 3600 and share < FOLLOW_UP_SHARE,
    }


def switch_report(db: Session, actor: WorkshopActor, enabled: bool) -> dict:
    try:
        row = settings_row(db, actor.tenant_id, actor.user_id)
        if row.staff_report_enabled != enabled:
            row.staff_report_enabled = enabled
            record(db, AuditAction.STAFF_REPORT_SWITCHED, tenant_id=actor.tenant_id, actor_id=actor.user_id,
                   entity_type="workshop_settings", entity_id=None, details={"enabled": enabled})
        commit(db)
        return {"enabled": enabled}
    except Exception:
        db.rollback()
        raise
