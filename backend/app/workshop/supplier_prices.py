"""A supplier's price file: what it changes on the company's articles.

Read, checked, kept and undone like the other lists (setup_import.py,
setup_runs.py). The file is matched on the supplier's own article number,
and on the company's number for an article without a supplier number. It
never adds articles: a wholesaler's file has everything it sells, so those
the company does not have are only counted and shown.

What the file's columns say is taken as it stands: "new number" is the same
article with another number, "replaced by" is another article. The app never
concludes by itself that one fits instead of the other.
"""

import uuid

from collections import Counter, defaultdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import AuditAction, record
from app.workshop.common import now
from app.workshop.integration.files import Problem
from app.workshop.integration.service import _keys
from app.workshop.models import PartBarcodeDB, PartDB, PartNumberDB, SupplierDB
from app.workshop.setup_runs import plain_value


# A price that rises or falls by more than half is worth a second look.
PRICE_MOVE = Decimal("0.5")
MAX_SHOWN = 25

YES = {"ja", "j", "yes", "y", "x", "1", "true", "utgatt", "utgar", "utgangen", "utgaende", "discontinued", "obsolete"}
NO = {"nej", "n", "no", "0", "false", "aktiv", "active", "lagervara", "bestallningsvara", "ok"}

# What is set on the article itself.
_OWN = ("purchase_price", "unit_price", "lead_time_days", "min_order_quantity", "discontinued", "replacement_number")
_FIELDS = (*_OWN, "supplier_article_number", "supplier_id")


def _flag(text: str) -> bool | None:
    from app.workshop.setup_import import _plain

    word = _plain(text)
    return True if word in YES else False if word in NO else None


def _checked(row: int, values: dict, part: PartDB | None, problems: list[Problem]) -> dict:
    """The row's values as kept; problems for those that cannot be."""
    kept = {}
    for name, value in values.items():
        wrong = None
        if name == "discontinued":
            value, given = _flag(value), value
            if value is None:
                problems.append(Problem("invalid_flag", row=row, field=name, value=given))
                continue
        elif name == "lead_time_days":
            if value != value.to_integral_value() or not 0 <= value <= 365:
                wrong = "invalid_days"
            else:
                value = int(value)
        elif name == "min_order_quantity":
            if value == 0:
                continue
            if value < 0:
                wrong = "negative"
            elif part is not None and part.whole_units and value != value.to_integral_value():
                wrong = "not_whole"
        if wrong:
            problems.append(Problem(wrong, row=row, field=name, value=str(plain_value(value))))
        else:
            kept[name] = value
    return kept


def plan(db: Session, tenant_id: uuid.UUID, rows: list[tuple[int, dict]], problems: list[Problem],
         warnings: list[Problem], supplier: SupplierDB, lock: bool) -> tuple[list[dict], dict]:
    """What each row does to which article, and what the file says beside
    that: articles the company does not have, and articles of the
    supplier's that the file does not have."""
    query = select(PartDB).where(PartDB.tenant_id == tenant_id).order_by(PartDB.id)
    parts = {part.id: part for part in db.scalars(query.with_for_update() if lock else query)}
    keys = _keys(db, [values[name] for _, values in rows
                      for name in ("supplier_article_number", "new_number") if name in values]
                 + [part.supplier_article_number for part in parts.values() if part.supplier_article_number])
    of_supplier: dict[str, list[PartDB]] = defaultdict(list)
    for part in parts.values():
        if part.supplier_id == supplier.id and part.supplier_article_number:
            of_supplier[keys[part.supplier_article_number]].append(part)
    own = dict(db.execute(select(PartNumberDB.normalized_number, PartNumberDB.part_id)
                          .where(PartNumberDB.tenant_id == tenant_id, PartNumberDB.retired_at.is_(None))).all())
    printed = set(db.scalars(select(PartBarcodeDB.normalized_code).where(PartBarcodeDB.tenant_id == tenant_id)))
    changes, not_ours, seen, matched, aliases = [], [], set(), set(), set()

    def warn(code: str, row: int, field: str, value) -> None:
        warnings.append(Problem(code, row=row, field=field, value=str(value)))

    for row, values in rows:
        number = values.pop("supplier_article_number", None)
        name = values.pop("name", None)
        if number is None:
            problems.append(Problem("required", row=row, field="supplier_article_number"))
            continue
        key = keys[number]
        if key in seen:
            problems.append(Problem("duplicate_key", row=row, field="supplier_article_number", value=number))
            continue
        seen.add(key)
        found = of_supplier.get(key, [])
        by_own_number = False
        if not found and key in own:
            part = parts[own[key]]
            if part.supplier_id not in (None, supplier.id) or (part.supplier_article_number
                                                               and keys[part.supplier_article_number] != key):
                warn("other_supplier", row, "supplier_article_number", number)
                continue
            found, by_own_number = [part], True
        if not found:
            _checked(row, {each: value for each, value in values.items() if each != "new_number"}, None, problems)
            not_ours.append({"row": row, "number": number, "name": name,
                             "purchase_price": plain_value(values.get("purchase_price"))})
            continue
        for part in found:
            matched.add(part.id)
            kept = _checked(row, {each: value for each, value in values.items() if each != "new_number"}, part,
                            problems if part is found[0] else [])
            fields = {each: {"from": plain_value(getattr(part, each)), "to": plain_value(value)}
                      for each, value in kept.items() if getattr(part, each) != value}
            to_set = {each: kept[each] for each in fields}
            change = {"row": row, "action": "updated", "key": part.article_number, "name": part.name,
                      "fields": fields, "_part": part, "_values": to_set}
            if by_own_number and (part.supplier_id is None or not part.supplier_article_number):
                to_set["supplier_id"] = supplier.id
                to_set["supplier_article_number"] = number
                fields["supplier_article_number"] = {"from": part.supplier_article_number, "to": number}
                warn("own_number", row, "supplier_article_number", number)
            new = values.get("new_number")
            if new is not None and keys[new] != key:
                fields["supplier_article_number"] = {"from": part.supplier_article_number, "to": new}
                to_set["supplier_article_number"] = new
                change["_renumbered"] = True
                # The number people have on old boxes still finds the article.
                if key not in own and key not in printed and key not in aliases:
                    aliases.add(key)
                    change["_alias"] = number
            if not fields:
                change["action"] = "unchanged"
            changes.append(change)
            cost = to_set.get("purchase_price", part.purchase_price)
            price = to_set.get("unit_price", part.unit_price)
            if "purchase_price" in to_set or "unit_price" in to_set:
                if cost and price and cost > price:
                    warn("cost_over_price", row, "purchase_price", f"{plain_value(cost)} / {plain_value(price)}")
                old, new_cost = part.purchase_price, to_set.get("purchase_price")
                if old and new_cost and abs(new_cost - old) > old * PRICE_MOVE:
                    warn("price_moved", row, "purchase_price", f"{plain_value(old)} / {plain_value(new_cost)}")
            if to_set.get("discontinued") and part.stock_quantity <= 0:
                warn("discontinued_empty", row, "discontinued", part.article_number)

    gone = sorted((part for part in parts.values()
                   if part.supplier_id == supplier.id and part.supplier_article_number and part.id not in matched),
                  key=lambda part: part.article_number)
    moves = [(change["_part"].purchase_price, change["_values"]["purchase_price"]) for change in changes
             if "purchase_price" in change["_values"] and change["_part"].purchase_price]
    counts = Counter("raised" if new > old else "lowered" for old, new in moves)
    return changes, {
        "supplier": supplier.name,
        "not_ours": len(not_ours),
        "not_ours_examples": not_ours[:MAX_SHOWN],
        "not_in_file": len(gone),
        "not_in_file_examples": [{"article_number": part.article_number, "name": part.name,
                                  "number": part.supplier_article_number} for part in gone[:MAX_SHOWN]],
        "raised": counts["raised"],
        "lowered": counts["lowered"],
        "average_percent": plain_value((sum(((new - old) / old for old, new in moves), Decimal("0"))
                                        / len(moves) * 100).quantize(Decimal("0.1"))) if moves else None,
        "discontinued": sum(1 for change in changes if change["_values"].get("discontinued")),
        "new_numbers": sum(1 for change in changes if "_renumbered" in change),
    }


def apply(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, changes: list[dict], supplier: SupplierDB,
          record_change) -> None:
    aliases = []
    for change in changes:
        if change["action"] == "unchanged":
            continue
        part = change["_part"]
        old = {name: getattr(part, name) for name in _FIELDS}
        for name, value in change["_values"].items():
            if name in ("purchase_price", "unit_price"):
                record(db, AuditAction.PART_PRICE_CHANGED, tenant_id=tenant_id, actor_id=user_id,
                       entity_type="part", entity_id=part.id,
                       details={"article_number": part.article_number,
                                "price": "sales" if name == "unit_price" else "purchase",
                                "from": plain_value(old[name]), "to": plain_value(value),
                                "price_file": supplier.name})
            setattr(part, name, value)
        label = f"{part.article_number} {part.name}"
        record_change("part", part.id, label, False, {name: (old[name], getattr(part, name)) for name in _FIELDS
                                                      if old[name] != getattr(part, name)})
        if "_alias" in change:
            aliases.append((label, PartNumberDB(
                id=uuid.uuid4(), tenant_id=tenant_id, part_id=part.id, number=change["_alias"], kind="alias",
                note=f"Tidigare nummer hos {supplier.name}", created_by=user_id, created_at=now())))
    db.add_all([alias for _, alias in aliases])
    db.flush()
    for label, alias in aliases:
        record_change("alias", alias.id, f"{alias.number} ({label})", True, {"part_id": (None, alias.part_id)})
