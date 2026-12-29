"""Verksamhetsinsikter and Värdet av Havra: the figures are the records',
and money that may come, is added, invoiced and paid is never mixed."""

import uuid

from datetime import timedelta
from decimal import Decimal

import pytest

from conftest import TestingSessionLocal

from app.workshop import insights
from app.workshop.common import now
from app.workshop.models import EconomyInvoiceDB, InvoiceBasisDB

from test_billing import ok
from test_deviations import act, count, decide, found, listed, oil_change
from test_jobs import make_part
from test_locations import new_shop
from test_workshop_wishes import job, withdraw


@pytest.fixture
def shop(client):
    return new_shop(client)


def figures(as_, who="admin"):
    return ok(as_(who).get("/workshop/reports/insights"))


def value(as_, who="office", months=12):
    return ok(as_(who).get("/workshop/reports/value", params={"months": months}))


def kronor(report, *names):
    return tuple(None if report[name] is None else Decimal(str(report[name])) for name in names)


def test_the_key_figures_are_counted_from_the_records(shop):
    _, users, as_ = shop
    part = ok(as_("admin").post("/workshop/parts", json={
        "article_number": f"ART-{uuid.uuid4().hex[:6]}", "name": "Remskiva", "initial_stock": 10,
        "unit_price": "100.00", "purchase_price": "60.00"}), 201)
    empty = figures(as_)
    assert Decimal(str(empty["stock_value"])) == 600 and empty["accuracy_percent"] is None
    assert empty["approval_hours"] is None and empty["open_deviations"] == 0

    assert count(as_, part, 10).status_code == 201
    count_id = ok(as_("admin").get("/workshop/reconciliations"))[0]["id"]
    as_("admin").post(f"/workshop/reconciliations/{count_id}/approve")
    late = job(as_, users)
    yesterday = (now() - timedelta(days=2)).date().isoformat()
    ok(as_("office").patch(f"/workshop/work-orders/{late['id']}", json={"planned_date": yesterday}))
    short = make_part(as_, stock=1)
    withdraw(as_, job(as_, users), short, 3)

    after = figures(as_)
    assert after["late_risks"] == 1 and after["open_jobs"] == 2
    assert after["open_deviations"] == len(listed(as_)["items"]) > 0
    # The part has no purchase price: its value is not guessed.
    assert Decimal(str(after["deviation_value"])) == 0


def test_a_part_is_unused_only_when_it_has_had_the_time(shop, monkeypatch):
    tenant_id, users, as_ = shop
    ok(as_("admin").post("/workshop/parts", json={
        "article_number": f"ART-{uuid.uuid4().hex[:6]}", "name": "Kolv", "initial_stock": 2,
        "unit_price": "100.00", "purchase_price": "40.00"}), 201)
    used = make_part(as_, stock=5)
    assert [each["parts"] for each in figures(as_)["unused"]] == [0, 0, 0]
    with TestingSessionLocal() as db:
        later = now() + timedelta(days=400)
        monkeypatch.setattr(insights, "now", lambda: later)
        rows = insights._unused(db, uuid.UUID(str(tenant_id)))
    assert [(each["months"], each["parts"], each["stock_value"], each["without_price"]) for each in rows] == [
        (6, 2, Decimal("80.00"), 1), (12, 2, Decimal("80.00"), 1), (24, 0, Decimal("0.00"), 0)]
    assert used


def test_only_whoever_invoices_sees_what_may_be_missing_on_invoices(shop):
    _, users, as_ = shop
    oil_change(as_, users)
    assert Decimal(str(figures(as_, "office")["billing"]["possible_amount"])) == 1140
    assert figures(as_, "lager")["billing"] is None
    for who in ("lager", "viewer", "tech"):
        assert as_(who).get("/workshop/reports/value").status_code == 403
    assert as_("tech").get("/workshop/reports/insights").status_code == 403


def test_the_value_report_keeps_possible_confirmed_invoiced_and_paid_apart(shop):
    tenant_id, users, as_ = shop
    names = ("potential_amount", "confirmed_amount", "invoiced_amount", "paid_amount")
    oil, _, order = oil_change(as_, users)
    first = value(as_)
    assert kronor(first, *names) == (1140, 0, 0, None)
    assert first["material_warnings"] == 1 and first["material_added"] == 0 and first["fixed"] == 0

    one = found(as_, "missing_material", work_order_id=order["id"])[0]
    act(as_, one, "material", part_id=oil["id"], quantity=12)
    assert kronor(value(as_), *names) == (0, 1140, 0, None)

    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/approve", json={"confirmed": True}))
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/invoiced"))
    assert kronor(value(as_), *names) == (0, 1140, 1140, None)

    # Paid only when the economy system says so.
    with TestingSessionLocal() as db:
        basis = db.query(InvoiceBasisDB).filter_by(work_order_id=uuid.UUID(order["id"])).one()
        sent = EconomyInvoiceDB(tenant_id=basis.tenant_id, system="fortnox", basis_id=basis.id,
                                order_number=order["order_number"], state="booked", number="7", created_by=basis.created_by)
        db.add(sent)
        db.commit()
        assert kronor(value(as_), *names) == (0, 1140, 1140, 0)
        sent.state = "paid"
        db.commit()
    done = value(as_)
    assert kronor(done, *names) == (0, 1140, 1140, 1140)
    assert done["fixed"] == 1 and done["material_added"] == 1
    assert "saving" not in str(sorted(done))


def test_a_false_alarm_and_what_went_away_are_not_confirmed_faults(shop):
    _, users, as_ = shop
    part = make_part(as_, stock=1)
    withdraw(as_, job(as_, users), part, 3)
    first = listed(as_)["items"]
    assert value(as_)["identified"] == value(as_)["open"] == len(first)
    for each in first:
        decide(as_, each, "dismissed", comment="Leveransen är på väg.")
    report = value(as_)
    assert (report["dismissed"], report["confirmed"], report["fixed"]) == (len(first), 0, 0)

    oil_change(as_, users)
    one = found(as_, "missing_material")[0]
    decide(as_, one, "resolved", decision="not_used")
    report = value(as_)
    assert report["dismissed"] == len(first) + 1 and report["fixed"] == 0
    assert sum(group["identified"] for group in report["groups"]) == report["identified"]
