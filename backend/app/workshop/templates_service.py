"""Service templates (servicemallar): what a kind of job normally takes.

A template gives a job its planned material and check points when the
office chooses it, and is compared with what was booked when the job is
done (deviations/materials.py). It charges nothing: `billing` says that the
material is part of an agreed price, so that it is not asked about as
missing on the invoice; the price itself is set by the office.
"""

import uuid

from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import AuditAction, record
from app.workshop.common import (
    CLOSED_STATUSES,
    INTERNAL_ORDER_NUMBERS,
    WORK_ORDER_CLOSED,
    check_may_work_on,
    check_quantity,
    commit,
    conflict,
    constraint_name,
    get_open_work_order,
    get_work_order,
    not_found,
    now,
)
from app.workshop.field_service import _interval
from app.workshop.models import (
    MachineDB,
    PartDB,
    ServiceTemplateDB,
    ServiceTemplatePartDB,
    WorkOrderCheckDB,
    WorkOrderDB,
    WorkOrderPlannedPartDB,
)


NAME_TAKEN = "There is already a service template with that name"
ARCHIVED = "The service template is archived"
PART_TWICE = "A part can only be in a service template once"
MAX_SUGGESTED = 3


def _get(db: Session, tenant_id: uuid.UUID, template_id: uuid.UUID, lock: bool = False) -> ServiceTemplateDB:
    query = select(ServiceTemplateDB).where(ServiceTemplateDB.id == template_id, ServiceTemplateDB.tenant_id == tenant_id)
    template = db.scalar(query.with_for_update() if lock else query)
    if template is None:
        raise not_found("Service template")
    return template


def _shown(db: Session, tenant_id: uuid.UUID, templates: list[ServiceTemplateDB]) -> list[dict]:
    """With the parts' names, and each alternative under the part it may
    replace."""
    ids = {row.part_id for template in templates for row in template.parts}
    parts = {part.id: part for part in db.scalars(
        select(PartDB).where(PartDB.tenant_id == tenant_id, PartDB.id.in_(ids)))} if ids else {}

    def line(row: ServiceTemplatePartDB) -> dict:
        part = parts[row.part_id]
        return {"part_id": part.id, "article_number": part.article_number, "name": part.name, "unit": part.unit,
                "quantity": row.quantity}

    return [{
        **{field: getattr(template, field) for field in (
            "id", "name", "description", "interval_hours", "keywords", "machines", "expected_hours", "billing",
            "checkpoints", "archived_at")},
        "parts": [
            {**line(row), "alternatives": [line(other) for other in template.parts if other.replaces_id == row.id]}
            for row in template.parts if row.replaces_id is None
        ],
    } for template in templates]


def listed(db: Session, tenant_id: uuid.UUID, archived: bool = False) -> list[dict]:
    query = select(ServiceTemplateDB).where(ServiceTemplateDB.tenant_id == tenant_id)
    if not archived:
        query = query.where(ServiceTemplateDB.archived_at.is_(None))
    return _shown(db, tenant_id, list(db.scalars(query.order_by(func.lower(ServiceTemplateDB.name)))))


def _logged(shown: dict) -> dict:
    """What decides the material and the price of the jobs, for the log."""
    return {
        "name": shown["name"], "billing": shown["billing"],
        **{field: None if shown[field] is None else f"{Decimal(shown[field]).normalize():f}" for field in ("interval_hours", "expected_hours")},
        "material": ", ".join(f"{line['article_number']} {line['quantity'].normalize():f} {line['unit']}" for line in shown["parts"]) or None,
    }


def save(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, data, template_id: uuid.UUID | None = None) -> dict:
    """Make a template, or give an existing one new content. Jobs that
    already have it keep their planned material and check points."""
    try:
        if template_id is None:
            template = ServiceTemplateDB(id=uuid.uuid4(), tenant_id=tenant_id, created_by=user_id)
        else:
            template = _get(db, tenant_id, template_id, lock=True)
            if template.archived_at is not None:
                raise conflict(ARCHIVED)
        before = _logged(_shown(db, tenant_id, [template])[0]) if template_id is not None else None
        for field, value in data.model_dump(exclude={"parts"}).items():
            setattr(template, field, value)
        template.updated_at = now()
        db.add(template)
        db.flush()
        db.execute(delete(ServiceTemplatePartDB).where(
            ServiceTemplatePartDB.template_id == template.id, ServiceTemplatePartDB.tenant_id == tenant_id))
        wanted = [part_id for line in data.parts for part_id in (line.part_id, *(other.part_id for other in line.alternatives))]
        if len(set(wanted)) != len(wanted):
            raise conflict(PART_TWICE)
        parts = {part.id: part for part in db.scalars(
            select(PartDB).where(PartDB.tenant_id == tenant_id, PartDB.id.in_(wanted)))} if wanted else {}
        position = 0

        def add(line, replaces_id: uuid.UUID | None) -> uuid.UUID:
            nonlocal position
            if line.part_id not in parts:
                raise not_found("Part")
            check_quantity(parts[line.part_id], line.quantity)
            row = ServiceTemplatePartDB(id=uuid.uuid4(), tenant_id=tenant_id, template_id=template.id, position=position,
                                        part_id=line.part_id, quantity=line.quantity, replaces_id=replaces_id)
            position += 1
            db.add(row)
            # The alternatives point at it.
            db.flush()
            return row.id

        for line in data.parts:
            row_id = add(line, None)
            for other in line.alternatives:
                add(other, row_id)
        db.expire(template)
        after = _logged(_shown(db, tenant_id, [template])[0])
        changes = {field: {"from": before[field], "to": after[field]} for field in after if before and before[field] != after[field]}
        if before is None or changes:
            record(db, AuditAction.SERVICE_TEMPLATE_CREATED if before is None else AuditAction.SERVICE_TEMPLATE_CHANGED,
                   tenant_id=tenant_id, actor_id=user_id, entity_type="service_template", entity_id=template.id,
                   details=after if before is None else {"name": template.name, "changes": changes})
        commit(db)
        db.expire_all()
        return _shown(db, tenant_id, [_get(db, tenant_id, template.id)])[0]
    except IntegrityError as error:
        db.rollback()
        if constraint_name(error) == "uq_service_templates_active_name":
            raise conflict(NAME_TAKEN) from error
        raise
    except Exception:
        db.rollback()
        raise


def archive(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, template_id: uuid.UUID) -> None:
    """Not offered any more; the jobs that have it keep it."""
    template = _get(db, tenant_id, template_id, lock=True)
    if template.archived_at is None:
        template.archived_at = now()
        record(db, AuditAction.SERVICE_TEMPLATE_ARCHIVED, tenant_id=tenant_id, actor_id=user_id,
               entity_type="service_template", entity_id=template.id, details={"name": template.name})
    commit(db)


# -------------------------
# On a job
# -------------------------

def suggested(db: Session, tenant_id: uuid.UUID, text: str | None, machine_id: uuid.UUID | None) -> list[dict]:
    """The templates that fit what the order says and its machine: the
    interval it names first, then their own words, then their names."""
    machine = db.scalar(select(MachineDB).where(MachineDB.id == machine_id, MachineDB.tenant_id == tenant_id)) \
        if machine_id else None
    said, interval, model = (text or "").lower(), _interval(text), machine.model.lower() if machine else ""
    fitting = []
    for template in db.scalars(select(ServiceTemplateDB).where(
            ServiceTemplateDB.tenant_id == tenant_id, ServiceTemplateDB.archived_at.is_(None))):
        if template.machines and not any(word.lower() in model for word in template.machines):
            continue
        points = 0
        if interval is not None and template.interval_hours == interval:
            points += 4
        elif interval is not None and template.interval_hours is not None:
            # A service at another interval.
            continue
        if any(word.lower() in said for word in template.keywords):
            points += 2
        if template.name.lower() in said:
            points += 2
        if points:
            fitting.append((points + (1 if template.machines else 0), template))
    fitting.sort(key=lambda each: (-each[0], each[1].name.lower()))
    return _shown(db, tenant_id, [template for _, template in fitting[:MAX_SUGGESTED]])


def of_order(db: Session, work_order: WorkOrderDB) -> dict:
    """The job's template and its check points."""
    template = _get(db, work_order.tenant_id, work_order.template_id) if work_order.template_id else None
    checks = db.scalars(select(WorkOrderCheckDB).where(
        WorkOrderCheckDB.tenant_id == work_order.tenant_id, WorkOrderCheckDB.work_order_id == work_order.id,
    ).order_by(WorkOrderCheckDB.position))
    return {"template": template, "checks": list(checks)}


def apply(db: Session, work_order: WorkOrderDB, template: ServiceTemplateDB | None, user_id: uuid.UUID) -> None:
    """Give the job the template's material and check points, in the
    caller's transaction. What was planned already is kept, and so are the
    check points somebody has ticked off."""
    work_order.template_id = template.id if template else None
    db.flush()
    db.execute(delete(WorkOrderCheckDB).where(
        WorkOrderCheckDB.tenant_id == work_order.tenant_id, WorkOrderCheckDB.work_order_id == work_order.id,
        WorkOrderCheckDB.done_at.is_(None)))
    if template is None:
        return
    done = {check.text for check in of_order(db, work_order)["checks"]}
    for position, text in enumerate(template.checkpoints):
        if text not in done:
            db.add(WorkOrderCheckDB(tenant_id=work_order.tenant_id, work_order_id=work_order.id, position=position, text=text))
    planned = set(db.scalars(select(WorkOrderPlannedPartDB.part_id).where(
        WorkOrderPlannedPartDB.tenant_id == work_order.tenant_id, WorkOrderPlannedPartDB.work_order_id == work_order.id)))
    for row in template.parts:
        if row.replaces_id is None and row.part_id not in planned:
            db.add(WorkOrderPlannedPartDB(tenant_id=work_order.tenant_id, work_order_id=work_order.id, part_id=row.part_id,
                                          quantity=row.quantity, created_by=user_id, created_at=now()))


def usable(db: Session, tenant_id: uuid.UUID, template_id: uuid.UUID) -> ServiceTemplateDB:
    template = _get(db, tenant_id, template_id)
    if template.archived_at is not None:
        raise conflict(ARCHIVED)
    return template


def choose(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, work_order_id: uuid.UUID,
           template_id: uuid.UUID | None) -> dict:
    try:
        work_order = get_open_work_order(db, tenant_id, work_order_id, lock=True)
        if work_order.order_number in INTERNAL_ORDER_NUMBERS:
            raise conflict(WORK_ORDER_CLOSED)
        apply(db, work_order, usable(db, tenant_id, template_id) if template_id else None, user_id)
        commit(db)
        return of_order(db, get_work_order(db, tenant_id, work_order_id))
    except Exception:
        db.rollback()
        raise


def tick(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, role: str, work_order_id: uuid.UUID,
         check_id: uuid.UUID, done: bool) -> dict:
    """Whoever does the job ticks a check point off, or back."""
    try:
        work_order = get_work_order(db, tenant_id, work_order_id, lock=True)
        check_may_work_on(work_order, user_id, role)
        if work_order.status in CLOSED_STATUSES:
            raise conflict(WORK_ORDER_CLOSED)
        check = db.scalar(select(WorkOrderCheckDB).where(
            WorkOrderCheckDB.id == check_id, WorkOrderCheckDB.work_order_id == work_order.id,
            WorkOrderCheckDB.tenant_id == tenant_id))
        if check is None:
            raise not_found("Check point")
        # Who did it first stays when it is pressed again.
        if done and check.done_at is None:
            check.done_at, check.done_by = now(), user_id
        elif not done:
            check.done_at = check.done_by = None
        commit(db)
        return of_order(db, get_work_order(db, tenant_id, work_order_id))
    except Exception:
        db.rollback()
        raise
