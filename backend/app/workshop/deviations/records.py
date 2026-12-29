"""Deviations as they are kept: one row per thing, however often it is
found. Written only when something has changed.

A row that is found again is the same one (its key). One that somebody has
settled stays settled until it looks different (its signature) or has been
gone and come back. One whose ground is gone closes by itself, and says so.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.workshop.common import now
from app.workshop.deviations.kinds import BILLING_KINDS, KINDS, Finding, score
from app.workshop.models import DeviationDB, DeviationEventDB


ACTIVE = ("open", "investigating")
_FIELDS = ("kind", "description", "part_id", "work_order_id", "machine_id", "location_id", "quantity", "amount",
           "amount_basis", "confidence", "sources")
# Keys asked for at a time.
_CHUNK = 5000


def lock(db: Session, tenant_id: uuid.UUID) -> None:
    """Hold the company's deviations until the transaction ends. Taken
    before any row lock, so it cannot be part of a lock cycle."""
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(f"deviations:{tenant_id}", 0))))


def event(db: Session, deviation: DeviationDB, kind: str, user_id: uuid.UUID | None = None, comment: str | None = None,
          **details) -> None:
    db.add(DeviationEventDB(tenant_id=deviation.tenant_id, deviation_id=deviation.id, kind=kind, user_id=user_id,
                            comment=comment, details=details, created_at=now()))


def _describe(deviation: DeviationDB, found: Finding, at) -> None:
    kind = KINDS[found.kind]
    values = {name: getattr(found, name) for name in _FIELDS}
    values["title"] = found.title or kind.title
    values["causes"] = list(kind.causes)
    values["action"] = found.action or kind.action
    values["severity"], values["reasons"] = score(found, deviation.detected_at, deviation.occurrences, at)
    for name, value in values.items():
        if getattr(deviation, name) != value:
            setattr(deviation, name, value)


def store(db: Session, tenant_id: uuid.UUID, findings: list[Finding], work_order_id: uuid.UUID | None = None) -> None:
    """Bring the rows up to date with what is found now: everything, or
    with `work_order_id` only what an invoice of that order is about. The
    caller holds the lock and commits."""
    at = now()
    query = select(DeviationDB).where(DeviationDB.tenant_id == tenant_id, DeviationDB.created_by.is_(None))
    here = query.where(DeviationDB.cleared_at.is_(None))
    if work_order_id is not None:
        here = here.where(DeviationDB.work_order_id == work_order_id, DeviationDB.kind.in_(BILLING_KINDS))
    known = {row.key: row for row in db.scalars(here)}
    gone = set(known)
    missing = [found.key for found in findings if found.key not in known]
    for start in range(0, len(missing), _CHUNK):
        known.update({row.key: row for row in db.scalars(query.where(DeviationDB.key.in_(missing[start:start + _CHUNK])))})
    fresh = []
    for found in findings:
        row = known.get(found.key)
        if row is None:
            row = DeviationDB(id=uuid.uuid4(), tenant_id=tenant_id, key=found.key, signature=found.signature, status="open",
                              detected_at=at, occurrences=1)
            _describe(row, found, at)
            fresh.append(row)
            continue
        gone.discard(found.key)
        returned, changed = row.cleared_at is not None, row.signature != found.signature
        if returned:
            row.cleared_at = None
            row.occurrences += 1
        if returned or changed:
            event(db, row, "returned" if returned else "changed", before=row.description)
            row.signature = found.signature
            if row.status not in ACTIVE:
                row.status, row.decision, row.decided_at, row.decided_by = "open", None, None, None
        _describe(row, found, at)
    db.add_all(fresh)
    # The events name the rows.
    db.flush()
    for row in fresh:
        event(db, row, "found")
    for key in gone:
        row = known[key]
        row.cleared_at = at
        if row.status in ACTIVE:
            row.status, row.decided_at = "resolved", at
            event(db, row, "cleared")


def of_order(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID) -> dict[str, DeviationDB]:
    """Key -> what is known about the order's invoice."""
    return {row.key: row for row in db.scalars(select(DeviationDB).where(
        DeviationDB.tenant_id == tenant_id, DeviationDB.work_order_id == work_order_id,
        DeviationDB.kind.in_(BILLING_KINDS)))}


def is_settled(row: DeviationDB | None, found: Finding) -> bool:
    """Somebody has already decided about this, as it is now."""
    return row is not None and row.status not in ACTIVE and row.cleared_at is None and row.signature == found.signature
