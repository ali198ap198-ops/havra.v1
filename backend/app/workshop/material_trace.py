"""Where the material on a work order really came from.

An article has an ordinary shelf, but a technician mostly takes from the
van. What happened is in the ledger: one entry here per withdrawal and per
return, with the place, the person, the time and the batches as they were
booked. Nothing is derived from the article's shelf.
"""

import uuid

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.workshop.models import PartReturnDB, PartWithdrawalDB, StockLocationDB, StockLotDB, StockMovementDB


def material_events(db: Session, tenant_id: uuid.UUID, work_order_id: uuid.UUID) -> list[dict]:
    """Every withdrawal to and return from the order, oldest first."""
    documents = [
        (kind, row)
        for kind, table in (("withdrawal", PartWithdrawalDB), ("return", PartReturnDB))
        for row in db.scalars(
            select(table).where(table.tenant_id == tenant_id, table.work_order_id == work_order_id)
        )
    ]
    if not documents:
        return []
    ids = [row.id for _, row in documents]
    lots: dict[uuid.UUID, list[dict]] = {}
    for column in (StockMovementDB.withdrawal_id, StockMovementDB.return_id):
        for document_id, quantity, lot_id, number, best_before in db.execute(
            select(column, StockMovementDB.quantity, StockLotDB.id, StockLotDB.number, StockLotDB.best_before)
            .join(StockLotDB, StockLotDB.id == StockMovementDB.lot_id)
            .where(StockMovementDB.tenant_id == tenant_id, StockLotDB.tenant_id == tenant_id, column.in_(ids))
            .order_by(StockLotDB.number)
        ):
            lots.setdefault(document_id, []).append(
                {"lot_id": lot_id, "number": number, "best_before": best_before, "quantity": abs(quantity)})
    places = {
        place.id: place
        for place in db.scalars(select(StockLocationDB).where(
            StockLocationDB.tenant_id == tenant_id,
            StockLocationDB.id.in_({row.location_id for _, row in documents if row.location_id is not None}),
        ))
    }
    events = []
    for kind, row in documents:
        place = places.get(row.location_id)
        events.append({
            "id": row.id,
            "kind": kind,
            "part_id": row.part_id,
            "quantity": row.quantity,
            # None for material booked before places were recorded.
            "location_id": row.location_id,
            "location_code": place.code if place else None,
            "location_name": place.name if place else None,
            "is_vehicle": place is not None and place.kind == "vehicle",
            "user_id": row.user_id,
            "created_at": row.created_at,
            "lots": lots.get(row.id, []),
            # Taken although the place showed less.
            "shortfall": getattr(row, "shortfall", None) or Decimal("0"),
        })
    events.sort(key=lambda event: (event["created_at"], event["kind"] == "return"))
    return events
