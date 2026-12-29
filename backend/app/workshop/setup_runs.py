"""The history of "Import och integrationer": every list read in, what it
changed, the stock before and after, and how to undo it.

An undo goes by the values the import set: a field is put back only while
it still has that value, and what the import created is removed only while
it is as the import made it and nothing refers to it. The rest is kept and
listed, so that no later work is lost. The stock ledger is only added to:
an opening balance is taken back by a row of its own (opening_reversal),
and its article stays, without stock.
"""

import hashlib
import uuid

from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, undefer

from app.audit.service import AuditAction, record
from app.security.models import UserDB
from app.workshop import duplicates, ledger
from app.workshop.common import (
    CONCURRENCY_SQLSTATES,
    CONCURRENT_CHANGE,
    claim_all_codes,
    conflict,
    lock_stock_counts,
    not_found,
    now,
    sqlstate,
)
from app.workshop.models import (
    CustomerDB,
    LocationPartLevelDB,
    MachineDB,
    PartBarcodeDB,
    PartDB,
    PartNumberDB,
    SetupImportChangeDB,
    SetupImportRunDB,
    StockBalanceDB,
    StockLocationDB,
    StockMovementDB,
    SupplierDB,
)
from app.workshop.open_counts import location_in_open_count
from app.workshop.tables import CSV_MEDIA_TYPE, XLSX_MEDIA_TYPE, Column, Table, to_csv, to_xlsx


ALREADY_UNDONE = "The import has already been undone"
CHUNK = 1000
MAX_SHOWN = 100

_MODELS: dict[str, Any] = {"part": PartDB, "customer": CustomerDB, "machine": MachineDB,
                           "supplier": SupplierDB, "location": StockLocationDB}


# -------------------------
# Values
# -------------------------

def plain_value(value):
    """A value as the run keeps it (JSON) and compares it: numbers as text
    without trailing zeros."""
    if isinstance(value, Decimal):
        return format(value.normalize(), "f") if value else "0"
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _real_value(model, name: str, value):
    """A kept value as the column takes it."""
    if value is None:
        return None
    kind = model.__table__.c[name].type.python_type
    if kind is Decimal:
        return Decimal(value)
    return uuid.UUID(value) if kind is uuid.UUID else value


class Changes:
    """Collects what an import does, in the order it does it."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def add(self, kind: str, object_id: uuid.UUID, label: str, created: bool, fields: dict[str, tuple]) -> None:
        self.rows.append({
            "object_type": kind, "object_id": object_id, "label": label[:400], "created": created,
            "fields": {name: {"from": plain_value(old), "to": plain_value(new)}
                       for name, (old, new) in fields.items()},
        })


# -------------------------
# Saving a run
# -------------------------

def one_at_a_time(db: Session, tenant_id: uuid.UUID) -> None:
    """One import or undo per company at a time, so that the same file
    cannot be saved twice at once."""
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(f"setup-import:{tenant_id}", 0))))


def _emails(db: Session, ids: set[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    ids.discard(None)
    return dict(db.execute(select(UserDB.id, UserDB.email).where(UserDB.id.in_(ids))).all()) if ids else {}


def earlier_import(db: Session, tenant_id: uuid.UUID, entity: str, content: bytes) -> dict | None:
    """The latest import of exactly this file as the same list that has
    not been undone."""
    run = db.scalar(
        select(SetupImportRunDB).where(
            SetupImportRunDB.tenant_id == tenant_id, SetupImportRunDB.entity == entity,
            SetupImportRunDB.file_sha256 == hashlib.sha256(content).hexdigest(), SetupImportRunDB.status == "done",
        ).order_by(SetupImportRunDB.created_at.desc()).limit(1)
    )
    if run is None:
        return None
    return {"run_id": str(run.id), "created_at": run.created_at.isoformat(), "file_name": run.file_name,
            "created_by": _emails(db, {run.created_by}).get(run.created_by)}


def balances(db: Session, tenant_id: uuid.UUID, part_ids: list[uuid.UUID]) -> dict[uuid.UUID, Decimal]:
    if not part_ids:
        return {}
    return dict(db.execute(
        select(StockBalanceDB.part_id, func.sum(StockBalanceDB.quantity))
        .where(StockBalanceDB.tenant_id == tenant_id, StockBalanceDB.part_id.in_(part_ids))
        .group_by(StockBalanceDB.part_id)).all())


def _count(db: Session, model, tenant_id: uuid.UUID) -> int:
    return db.scalar(select(func.count()).select_from(model).where(model.tenant_id == tenant_id)) or 0


def totals(db: Session, tenant_id: uuid.UUID, entity: str) -> dict:
    """What the import's list amounts to now, read from the database: the
    articles with their units and purchase value, or the customers and
    machines."""
    if entity not in ("parts", "prices"):
        counts = {"customers": _count(db, CustomerDB, tenant_id)}
        return counts | {"machines": _count(db, MachineDB, tenant_id)} if entity == "machines" else counts
    held = (select(StockBalanceDB.part_id, func.sum(StockBalanceDB.quantity).label("quantity"))
            .where(StockBalanceDB.tenant_id == tenant_id).group_by(StockBalanceDB.part_id).subquery())
    quantity, value = db.execute(
        select(func.coalesce(func.sum(held.c.quantity), 0),
               func.coalesce(func.sum(func.round(held.c.quantity * func.coalesce(PartDB.purchase_price, 0), 2)), 0))
        .select_from(held).join(PartDB, PartDB.id == held.c.part_id)).one()
    return {"parts": _count(db, PartDB, tenant_id), "quantity": Decimal(quantity), "value": Decimal(value)}


def control(before: dict, expected: dict, after: dict) -> dict:
    """The stock before, after and what it should be. Differences the
    import cannot explain are listed: then it is not wholly successful."""
    differences = {name: plain_value(after[name] - expected[name]) for name in after if after[name] != expected[name]}

    def shown(values: dict) -> dict:
        return {name: plain_value(value) for name, value in values.items()}

    return {"before": shown(before), "after": shown(after), "unexplained": differences}


def save(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, *, entity: str, system: str, supplier_name: str | None,
         file_name: str | None, content: bytes, mapping: dict, counts: dict, control: dict, changes: Changes,
         skipped: dict | None) -> uuid.UUID:
    run = SetupImportRunDB(
        id=uuid.uuid4(), tenant_id=tenant_id, entity=entity, system=system, supplier_name=supplier_name,
        file_name=(file_name or "fil")[:255],
        file_size=len(content), file_sha256=hashlib.sha256(content).hexdigest(), mapping=mapping, counts=counts,
        control=control, skipped=skipped, status="done", created_by=user_id, created_at=now(),
    )
    db.add(run)
    db.flush()
    for start in range(0, len(changes.rows), CHUNK):
        db.execute(insert(SetupImportChangeDB), [
            {"id": uuid.uuid4(), "tenant_id": tenant_id, "run_id": run.id, "position": start + index, **row}
            for index, row in enumerate(changes.rows[start:start + CHUNK])
        ])
    return run.id


def taken_back(db: Session, tenant_id: uuid.UUID, part_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """The articles whose only stock history is an opening balance that was
    taken back with its import: a new import may give them one again."""
    if not part_ids:
        return set()
    return set(db.scalars(
        select(StockMovementDB.part_id)
        .where(StockMovementDB.tenant_id == tenant_id, StockMovementDB.part_id.in_(part_ids))
        .group_by(StockMovementDB.part_id)
        .having(func.sum(StockMovementDB.quantity) == 0,
                func.bool_and(StockMovementDB.kind.in_(("opening_balance", "opening_reversal"))))
    ))


# -------------------------
# The history
# -------------------------

def _shown(run: SetupImportRunDB, emails: dict[uuid.UUID, str], has_skipped: bool) -> dict:
    return {
        "id": run.id, "entity": run.entity, "system": run.system, "supplier_name": run.supplier_name,
        "file_name": run.file_name,
        "file_size": run.file_size, "mapping": run.mapping, "counts": run.counts, "control": run.control,
        "status": run.status, "created_at": run.created_at, "created_by": emails.get(run.created_by),
        "undone_at": run.undone_at, "undone_by": emails.get(run.undone_by) if run.undone_by else None,
        "has_skipped": has_skipped,
    }


def list_runs(db: Session, tenant_id: uuid.UUID, entities: list[str], limit: int, offset: int) -> list[dict]:
    rows = db.execute(
        select(SetupImportRunDB, func.coalesce(func.jsonb_typeof(SetupImportRunDB.skipped), "null") == "object")
        .where(SetupImportRunDB.tenant_id == tenant_id, SetupImportRunDB.entity.in_(entities))
        .order_by(SetupImportRunDB.created_at.desc(), SetupImportRunDB.id).limit(limit).offset(offset)
    ).all()
    emails = _emails(db, {user for run, _ in rows for user in (run.created_by, run.undone_by)})
    return [_shown(run, emails, skipped) for run, skipped in rows]


def _run(db: Session, tenant_id: uuid.UUID, run_id: uuid.UUID, entities: list[str], *options,
         lock: bool = False) -> SetupImportRunDB:
    query = select(SetupImportRunDB).where(
        SetupImportRunDB.id == run_id, SetupImportRunDB.tenant_id == tenant_id,
        SetupImportRunDB.entity.in_(entities)).options(*options)
    run = db.scalar(query.with_for_update() if lock else query)
    if run is None:
        raise not_found("Run")
    return run


def get_run(db: Session, tenant_id: uuid.UUID, run_id: uuid.UUID, entities: list[str], *,
            outcome: str | None = None) -> dict:
    """One import with the first of its changes; `outcome="kept"`: those an
    undo left as they were."""
    run = _run(db, tenant_id, run_id, entities, undefer(SetupImportRunDB.skipped))
    where = [SetupImportChangeDB.run_id == run.id, SetupImportChangeDB.tenant_id == tenant_id]
    outcomes = dict(db.execute(
        select(func.coalesce(SetupImportChangeDB.outcome, "none"), func.count()).where(*where)
        .group_by(SetupImportChangeDB.outcome)).all())
    if outcome:
        where.append(SetupImportChangeDB.outcome == outcome)
    changes = db.scalars(select(SetupImportChangeDB).where(*where).order_by(SetupImportChangeDB.position)
                         .limit(MAX_SHOWN)).all()
    return _shown(run, _emails(db, {run.created_by, run.undone_by}), bool(run.skipped)) | {
        "outcomes": outcomes,
        "changes": [{"object_type": each.object_type, "label": each.label, "created": each.created,
                     "fields": each.fields, "outcome": each.outcome, "reason": each.reason} for each in changes],
    }


def skipped_file(db: Session, tenant_id: uuid.UUID, run_id: uuid.UUID, entities: list[str]) -> tuple[bytes, str]:
    """The rows left out of the import, with the file's own columns: to
    correct and read in later."""
    run = _run(db, tenant_id, run_id, entities, undefer(SetupImportRunDB.skipped))
    if not run.skipped:
        raise not_found("File")
    table = Table("Rader", [Column("Rad i filen")] + [Column(title) for title in run.skipped["headers"]],
                  run.skipped["rows"])
    return to_csv(table), f"overhoppade-rader-{run.file_name.rsplit('.', 1)[0]}.csv"


# -------------------------
# Undoing an import
# -------------------------

def _all_or_halves(db: Session, items: list, action: Callable[[list], None]) -> list:
    """Do the action with all items; where the database refuses (something
    refers to one of them, a number is taken), with fewer at a time.
    Returns the items it could not be done with."""
    if not items:
        return []
    try:
        with db.begin_nested():
            action(items)
            db.flush()
        return []
    except IntegrityError:
        if len(items) == 1:
            return items
        middle = len(items) // 2
        return _all_or_halves(db, items[:middle], action) + _all_or_halves(db, items[middle:], action)


def _load(db: Session, kind: str, tenant_id: uuid.UUID, ids: list[uuid.UUID]) -> dict[uuid.UUID, Any]:
    model, found = _MODELS[kind], {}
    for start in range(0, len(ids), CHUNK):
        for thing in db.scalars(select(model).where(model.tenant_id == tenant_id,
                                                    model.id.in_(ids[start:start + CHUNK]))
                                .order_by(model.id).with_for_update()):
            found[thing.id] = thing
    return found


class _Undo:
    def __init__(self, db: Session, run: SetupImportRunDB, user_id: uuid.UUID) -> None:
        self.db, self.run, self.user_id, self.tenant_id = db, run, user_id, run.tenant_id
        self.outcomes: dict[uuid.UUID, tuple[str, str | None]] = {}
        self.changes = list(db.scalars(
            select(SetupImportChangeDB).where(SetupImportChangeDB.run_id == run.id,
                                              SetupImportChangeDB.tenant_id == run.tenant_id)
            .order_by(SetupImportChangeDB.position)))

    def _set(self, change: SetupImportChangeDB, outcome: str, reason: str | None = None) -> None:
        self.outcomes[change.id] = (outcome, reason)

    def _of(self, kind: str, created: bool) -> list[SetupImportChangeDB]:
        return [change for change in self.changes if change.object_type == kind and change.created is created]

    def everything(self) -> None:
        if self.run.entity in ("parts", "prices"):
            claim_all_codes(self.db, self.tenant_id)
            lock_stock_counts(self.db, self.tenant_id)
        else:
            duplicates.claim_registry(self.db, self.tenant_id)
        self._remove_created("machine")
        for kind in ("part", "customer", "machine"):
            self._put_back(kind)
        self._remove_parts()
        self._remove_codes()
        self._archive_locations()
        self._remove_created("supplier")
        self._remove_created("customer")

    def _put_back(self, kind: str) -> None:
        """The changed fields that still have the import's value."""
        changes = self._of(kind, False)
        things = _load(self.db, kind, self.tenant_id, [change.object_id for change in changes])
        opened = self._opening(changes)
        model = _MODELS[kind]
        partly = set()

        def restore(some: list) -> None:
            for change in some:
                thing = things[change.object_id]
                for name, value in change.fields.items():
                    if name == "opening_balance":
                        continue
                    current = plain_value(getattr(thing, name))
                    if current == value["to"]:
                        self._price(kind, thing, name, value)
                        setattr(thing, name, _real_value(model, name, value["from"]))
                    elif current != value["from"]:
                        partly.add(change.id)

        here = [change for change in changes if change.object_id in things]
        refused = {change.id for change in _all_or_halves(self.db, here, restore)}
        for change in changes:
            if change.object_id not in things:
                self._set(change, "undone")
            elif change.id in refused:
                self._set(change, "kept", "in_use")
            elif change.id in partly:
                self._set(change, "kept", "changed_since")
            elif "opening_balance" in change.fields and change.object_id not in opened:
                self._set(change, "kept", "stock_moved")
            else:
                self._set(change, "undone")
        self._reverse([change for change in here if change.object_id in opened
                       and self.outcomes[change.id][0] == "undone"])

    def _price(self, kind: str, thing, name: str, value: dict) -> None:
        if kind == "part" and name in ("unit_price", "purchase_price"):
            record(self.db, AuditAction.PART_PRICE_CHANGED, tenant_id=self.tenant_id, actor_id=self.user_id,
                   entity_type="part", entity_id=thing.id,
                   details={"article_number": thing.article_number,
                            "price": "sales" if name == "unit_price" else "purchase",
                            "from": value["to"], "to": value["from"], "setup_import_undone": True})

    def _opening(self, changes: list[SetupImportChangeDB]) -> set[uuid.UUID]:
        """The articles whose stock is still just the import's opening
        balance: it is the last row of their ledger."""
        wanted = {change.object_id: change.fields["opening_balance"] for change in changes
                  if "opening_balance" in change.fields}
        ids, still = list(wanted), set()
        for start in range(0, len(ids), CHUNK):
            last = (select(func.max(StockMovementDB.sequence))
                    .where(StockMovementDB.tenant_id == self.tenant_id,
                           StockMovementDB.part_id.in_(ids[start:start + CHUNK]))
                    .group_by(StockMovementDB.part_id))
            for row in self.db.execute(
                select(StockMovementDB.part_id, StockMovementDB.kind, StockMovementDB.location_id,
                       StockMovementDB.quantity)
                .where(StockMovementDB.tenant_id == self.tenant_id, StockMovementDB.sequence.in_(last))
            ):
                given = wanted[row.part_id]
                if (row.kind == "opening_balance" and str(row.location_id) == given["from"]
                        and plain_value(row.quantity) == given["to"]):
                    still.add(row.part_id)
        return still

    def _reverse(self, changes: list[SetupImportChangeDB]) -> None:
        places: dict[str, dict[uuid.UUID, Decimal]] = defaultdict(dict)
        for change in changes:
            given = change.fields["opening_balance"]
            places[given["from"]][change.object_id] = -Decimal(given["to"])
        self.db.flush()
        for location_id, quantities in places.items():
            ledger.post_opening_balances(self.db, tenant_id=self.tenant_id, location_id=uuid.UUID(location_id),
                                         quantities=quantities, user_id=self.user_id, kind="opening_reversal")

    def _untouched(self, change: SetupImportChangeDB, thing) -> bool:
        return all(plain_value(getattr(thing, name)) == value["to"] for name, value in change.fields.items()
                   if name != "opening_balance")

    def _remove_created(self, kind: str) -> None:
        changes = self._of(kind, True)
        things = _load(self.db, kind, self.tenant_id, [change.object_id for change in changes])
        ready = []
        for change in changes:
            thing = things.get(change.object_id)
            if thing is None:
                self._set(change, "undone")
            elif not self._untouched(change, thing):
                self._set(change, "kept", "changed_since")
            else:
                ready.append(change)
        model = _MODELS[kind]
        self._delete(ready, lambda ids: self.db.execute(
            delete(model).where(model.id.in_(ids)).execution_options(synchronize_session=False)))

    def _delete(self, ready: list[SetupImportChangeDB], action: Callable[[list[uuid.UUID]], Any]) -> None:
        self.db.flush()
        for start in range(0, len(ready), CHUNK):
            part = ready[start:start + CHUNK]
            refused = {change.id for change in _all_or_halves(
                self.db, part, lambda some: action([change.object_id for change in some]))}
            for change in part:
                self._set(change, "kept" if change.id in refused else "undone",
                          "in_use" if change.id in refused else None)

    def _remove_parts(self) -> None:
        changes = self._of("part", True)
        ids = [change.object_id for change in changes]
        things = _load(self.db, "part", self.tenant_id, ids)
        opened = self._opening(changes)
        codes = {change.object_id for kind in ("barcode", "alias") for change in self._of(kind, True)}
        own = {change.object_id: things[change.object_id].article_number for change in changes
               if change.object_id in things}
        used = set(self.db.scalars(select(LocationPartLevelDB.part_id)
                                   .where(LocationPartLevelDB.tenant_id == self.tenant_id)))
        # Numbers and barcodes given to the articles after the import.
        for table, number in ((PartNumberDB, PartNumberDB.number), (PartBarcodeDB, PartBarcodeDB.code)):
            for start in range(0, len(ids), CHUNK):
                for row in self.db.execute(select(table.id, table.part_id, number.label("number")).where(
                        table.tenant_id == self.tenant_id, table.part_id.in_(ids[start:start + CHUNK]))):
                    if row.id not in codes and row.number != own.get(row.part_id):
                        used.add(row.part_id)
        ready, zeroed = [], []
        for change in changes:
            thing = things.get(change.object_id)
            if thing is None:
                self._set(change, "undone")
            elif not self._untouched(change, thing) or change.object_id in used:
                self._set(change, "kept", "changed_since")
            elif "opening_balance" not in change.fields:
                ready.append(change)
            elif change.object_id in opened:
                zeroed.append(change)
                self._set(change, "zeroed")
            else:
                self._set(change, "kept", "stock_moved")
        self._reverse(zeroed)

        def remove(part_ids: list[uuid.UUID]) -> None:
            for model, column in ((PartBarcodeDB, PartBarcodeDB.part_id), (PartNumberDB, PartNumberDB.part_id),
                                  (PartDB, PartDB.id)):
                self.db.execute(delete(model).where(model.tenant_id == self.tenant_id, column.in_(part_ids))
                                .execution_options(synchronize_session=False))

        self._delete(ready, remove)

    def _remove_codes(self) -> None:
        """Barcodes and earlier numbers the import added. Those of an
        article it created and that is kept stay with it."""
        kept = {change.object_id for change in self._of("part", True)
                if self.outcomes[change.id][0] == "kept"}
        gone: dict[str, list[uuid.UUID]] = defaultdict(list)
        for kind in ("barcode", "alias"):
            for change in self._of(kind, True):
                if uuid.UUID(change.fields["part_id"]["to"]) in kept:
                    self._set(change, "kept", "in_use")
                else:
                    self._set(change, "undone")
                    gone[kind].append(change.object_id)
        for start in range(0, len(gone["barcode"]), CHUNK):
            self.db.execute(delete(PartBarcodeDB).where(PartBarcodeDB.id.in_(gone["barcode"][start:start + CHUNK]))
                            .execution_options(synchronize_session=False))
        for start in range(0, len(gone["alias"]), CHUNK):
            # An article number is retired, never removed, while its
            # article is there.
            self.db.execute(update(PartNumberDB).where(PartNumberDB.id.in_(gone["alias"][start:start + CHUNK]),
                                                       PartNumberDB.retired_at.is_(None))
                            .values(retired_at=now(), retired_by=self.user_id)
                            .execution_options(synchronize_session=False))

    def _archive_locations(self) -> None:
        self.db.flush()
        changes = self._of("location", True)
        things = _load(self.db, "location", self.tenant_id, [change.object_id for change in changes])
        ids = list(things)
        used: set[uuid.UUID] = set()
        if ids:
            used |= set(self.db.scalars(select(StockBalanceDB.location_id).where(
                StockBalanceDB.location_id.in_(ids),
                (StockBalanceDB.quantity != 0) | StockBalanceDB.needs_count.is_(True))))
            used |= set(self.db.scalars(select(StockLocationDB.parent_id).where(
                StockLocationDB.parent_id.in_(ids), StockLocationDB.archived_at.is_(None))))
            zeroed = {change.object_id for change in self._of("part", True)
                      if self.outcomes[change.id][0] == "zeroed"}
            for part_id, location_id in self.db.execute(select(PartDB.id, PartDB.default_location_id).where(
                    PartDB.tenant_id == self.tenant_id, PartDB.default_location_id.in_(ids))):
                if part_id not in zeroed:
                    used.add(location_id)
        for change in changes:
            thing = things.get(change.object_id)
            if thing is None or thing.archived_at is not None:
                self._set(change, "undone")
            elif thing.id in used or location_in_open_count(self.db, self.tenant_id, thing.id):
                self._set(change, "kept", "in_use")
            else:
                thing.archived_at, thing.archived_by = now(), self.user_id
                self._set(change, "undone")
        gone = {change.object_id for change in changes if self.outcomes[change.id][0] == "undone"}
        if gone:
            # The articles left without stock go back to the main store.
            self.db.execute(update(PartDB).where(PartDB.tenant_id == self.tenant_id,
                                                 PartDB.default_location_id.in_(gone))
                            .values(default_location_id=None).execution_options(synchronize_session=False))
        self.db.flush()


def undo(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, run_id: uuid.UUID, entities: list[str],
         save: bool) -> dict:
    """What undoing the import does (and, with `save`, does it): everything
    that is still as the import left it goes back, the rest is kept."""
    try:
        one_at_a_time(db, tenant_id)
        run = _run(db, tenant_id, run_id, entities, lock=True)
        if run.status != "done":
            raise conflict(ALREADY_UNDONE)
        work = _Undo(db, run, user_id)
        before = totals(db, tenant_id, run.entity)
        work.everything()
        db.flush()
        counts = Counter(outcome for outcome, _ in work.outcomes.values())
        report = {
            "undone": counts["undone"], "zeroed": counts["zeroed"], "kept": counts["kept"],
            "examples": [{"object_type": change.object_type, "label": change.label,
                          "reason": work.outcomes[change.id][1]}
                         for change in work.changes if work.outcomes[change.id][0] == "kept"][:MAX_SHOWN],
            "before": {name: plain_value(value) for name, value in before.items()},
            "after": {name: plain_value(value) for name, value in totals(db, tenant_id, run.entity).items()},
            "saved": save,
        }
        if not save:
            db.rollback()
            return report
        rows = [{"id": change_id, "outcome": outcome, "reason": reason}
                for change_id, (outcome, reason) in work.outcomes.items()]
        for start in range(0, len(rows), CHUNK):
            db.execute(update(SetupImportChangeDB), rows[start:start + CHUNK])
        run.status = "partly_undone" if counts["kept"] else "undone"
        run.undone_at, run.undone_by = now(), user_id
        record(db, AuditAction.SETUP_IMPORT_UNDONE, tenant_id=tenant_id, actor_id=user_id,
               entity_type="setup_import", entity_id=run.id,
               details={"entity": run.entity, "file_name": run.file_name,
                        **{name: report[name] for name in ("undone", "zeroed", "kept")}})
        db.commit()
        return report
    except (IntegrityError, OperationalError) as error:
        db.rollback()
        if isinstance(error, OperationalError) and sqlstate(error) not in CONCURRENCY_SQLSTATES:
            raise
        raise conflict(CONCURRENT_CHANGE) from error
    except Exception:
        db.rollback()
        raise


# -------------------------
# Taking the lists out
# -------------------------

EXPORT_NAMES = {"parts": "artiklar", "customers": "kunder", "machines": "maskiner"}


def _part_table(db: Session, tenant_id: uuid.UUID) -> Table:
    held = (select(StockBalanceDB.part_id, func.sum(StockBalanceDB.quantity).label("quantity"))
            .where(StockBalanceDB.tenant_id == tenant_id).group_by(StockBalanceDB.part_id).subquery())
    barcode = (select(PartBarcodeDB.part_id, func.min(PartBarcodeDB.code).label("code"))
               .where(PartBarcodeDB.tenant_id == tenant_id).group_by(PartBarcodeDB.part_id).subquery())
    rows = db.execute(
        select(PartDB, held.c.quantity, StockLocationDB.code, SupplierDB.name, barcode.c.code)
        .outerjoin(held, held.c.part_id == PartDB.id)
        .outerjoin(StockLocationDB, StockLocationDB.id == PartDB.default_location_id)
        .outerjoin(SupplierDB, SupplierDB.id == PartDB.supplier_id)
        .outerjoin(barcode, barcode.c.part_id == PartDB.id)
        .where(PartDB.tenant_id == tenant_id).order_by(PartDB.article_number)).all()
    return Table("Artiklar", [
        Column("Artikelnummer", width=18), Column("Benämning", width=32), Column("Beskrivning", width=32),
        Column("Enhet", width=8), Column("Pris", "money"), Column("Inpris", "money"),
        Column("Lagersaldo", "quantity"), Column("Beställningspunkt", "quantity"), Column("Maxlager", "quantity"),
        Column("Lagerplats"), Column("Leverantör", width=24), Column("Leverantörens artikelnummer", width=24),
        Column("Ledtid (dagar)", "quantity"), Column("Streckkod", width=18),
    ], [[part.article_number, part.name, part.description, part.unit, part.unit_price, part.purchase_price,
         quantity or Decimal("0"), part.min_level, part.max_level, location, supplier,
         part.supplier_article_number, part.lead_time_days, code]
        for part, quantity, location, supplier, code in rows])


def _customer_table(db: Session, tenant_id: uuid.UUID) -> Table:
    customers = db.scalars(select(CustomerDB).where(CustomerDB.tenant_id == tenant_id,
                                                    CustomerDB.archived_at.is_(None)).order_by(CustomerDB.name))
    return Table("Kunder", [
        Column("Kundnummer"), Column("Namn", width=32), Column("Organisationsnummer", width=20),
        Column("Adress", width=36), Column("Telefon", width=18), Column("E-post", width=28),
        Column("Timpris", "money"), Column("Rabatt", "percent"), Column("Betalningsvillkor", width=24),
    ], [[each.customer_number, each.name, each.org_number, each.address, each.phone, each.email, each.hourly_rate,
         each.parts_discount_percent, each.terms] for each in customers])


def _machine_table(db: Session, tenant_id: uuid.UUID) -> Table:
    rows = db.execute(
        select(MachineDB, CustomerDB).join(CustomerDB, CustomerDB.id == MachineDB.customer_id)
        .where(MachineDB.tenant_id == tenant_id, MachineDB.archived_at.is_(None)).order_by(MachineDB.machine_number))
    return Table("Maskiner", [
        Column("MK-nr"), Column("Modell", width=28), Column("Regnr"), Column("Årsmodell"),
        Column("Anteckning", width=36), Column("Kundnr"), Column("Kund", width=32),
    ], [[machine.machine_number, machine.model, machine.registration_number,
         str(machine.year) if machine.year else None, machine.notes, customer.customer_number, customer.name]
        for machine, customer in rows])


def export(db: Session, tenant_id: uuid.UUID, entity: str, file_format: str) -> tuple[bytes, str, str]:
    """The company's own list, with the column titles the import knows:
    the file can be read in again or taken to another system."""
    if entity not in EXPORT_NAMES:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown list")
    table = {"parts": _part_table, "customers": _customer_table, "machines": _machine_table}[entity](db, tenant_id)
    if file_format == "xlsx":
        return to_xlsx([table]), XLSX_MEDIA_TYPE, f"{EXPORT_NAMES[entity]}.xlsx"
    return to_csv(table), CSV_MEDIA_TYPE, f"{EXPORT_NAMES[entity]}.csv"
