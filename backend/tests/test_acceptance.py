"""Whole working days, end to end: the acceptance cases that cross several
parts of the workshop and are not covered by the tests of each part."""

import uuid

from decimal import Decimal

import pytest

from test_assistant import ask, rules_mode, shops  # noqa: F401  (fixtures)
from test_availability import plan, row
from test_billing import ok, set_prices
from test_jobs import make_machine, make_part, shift_clock
from test_locations import balance, default_location, new_shop, transfer, van
from test_purchasing import order as purchase_order, receive, supplier
from test_workshop_wishes import day, detail, job, stock_of, visit


@pytest.fixture
def shop(client):
    return new_shop(client)


def seconds_of(as_, order):
    return sum(session["seconds"] for session in detail(as_, order)["sessions"])


def test_a_phone_call_in_the_middle_of_a_job_is_not_counted_twice(shop):
    """Start A, take a call, log it, go on with A: one hour, 10 minutes and
    half an hour are 100 minutes, no more."""
    _, users, as_ = shop
    order = job(as_, users)
    tech = as_("tech")
    ok(tech.post(f"/workshop/work-orders/{order['id']}/start"))
    shift_clock(order["id"], 3600)
    call = ok(tech.post("/workshop/phone-calls", json={"phone": "070-174 06 11"}), 201)
    assert detail(as_, order)["work_order"]["status"] == "paused"
    shift_clock(call["id"], 600)
    ok(as_("tech").post(f"/workshop/work-orders/{call['id']}/complete", json={"work_text": "Återställt larm."}))
    ok(as_("tech").post(f"/workshop/work-orders/{order['id']}/start"))
    shift_clock(order["id"], 1800)
    ok(as_("tech").post(f"/workshop/work-orders/{order['id']}/complete", json={}))
    assert seconds_of(as_, order) == pytest.approx(5400, abs=5)
    assert seconds_of(as_, call) == pytest.approx(600, abs=5)


def test_a_part_from_the_supplier_to_the_job_and_back(shop):
    """Order 10, receive 6 and 4, reserve 5, take 5, return 2, count: every
    balance on the way."""
    _, users, as_ = shop
    item, order = make_part(as_, stock=0), job(as_, users)
    bought = purchase_order(as_, supplier(as_)["id"], [{"part_id": item["id"], "quantity": 10}])
    ok(as_("lager").post(f"/workshop/purchase-orders/{bought['id']}/order"))
    line = bought["lines"][0]["id"]

    ok(receive(as_, item, 6, line), 201)
    assert (stock_of(as_, item), row(as_, item)["on_order"]) == (6, 4)
    assert ok(as_("lager").get(f"/workshop/purchase-orders/{bought['id']}"))["status"] == "ordered"
    ok(receive(as_, item, 4, line), 201)
    assert ok(as_("lager").get(f"/workshop/purchase-orders/{bought['id']}"))["status"] == "received"
    assert receive(as_, item, 1, line).status_code == 409

    plan(as_, order, item, 5)
    assert (stock_of(as_, item), row(as_, item)["reserved"]) == (10, 5)
    take = {"part_id": item["id"], "work_order_id": order["id"]}
    ok(as_("tech").post("/workshop/withdrawals", json={**take, "quantity": 5}), 201)
    assert stock_of(as_, item) == 5
    assert (row(as_, item) or {"reserved": 0})["reserved"] == 0
    ok(as_("tech").post("/workshop/returns", json={**take, "quantity": 2}), 201)
    assert stock_of(as_, item) == 7
    assert as_("tech").post("/workshop/returns", json={**take, "quantity": 4}).status_code in (409, 422)

    count = ok(as_("lager").post("/workshop/reconciliations",
                                 json={"part_id": item["id"], "actual_quantity": 6}), 201)
    assert stock_of(as_, item) == 7  # nothing changes before the approval
    ok(as_("admin").post(f"/workshop/reconciliations/{count['id']}/review", json={"decision": "approved"}))
    assert stock_of(as_, item) == 6
    # The history adds up to the balance.
    history = ok(as_("admin").get("/workshop/stock-movements", params={"part_id": item["id"]}))
    assert sum(Decimal(str(each["quantity"])) for each in history) == 6


def test_oil_by_the_litre_from_the_drum_to_the_job(shop):
    """Buy 200 l, tap 20 l into the van, use 3 l on a job and 2 l in the
    workshop's own service."""
    _, users, as_ = shop
    oil = ok(as_("admin").post("/workshop/parts", json={
        "article_number": "OLJA-10W40", "name": "Motorolja 10W-40", "unit": "l", "whole_units": False,
        "purchase_price": "40", "unit_price": "89"}), 201)
    drum, car = default_location(as_), van(as_, users)
    ok(as_("lager").post("/workshop/receipts", json={"part_id": oil["id"], "quantity": 200},
                         headers={"Idempotency-Key": str(uuid.uuid4())}), 201)
    ok(transfer(as_, oil, drum, car, 20), 201)
    assert (balance(as_, oil, drum), balance(as_, oil, car), stock_of(as_, oil)) == (180, 20, 200)

    order = job(as_, users)
    ok(as_("tech").post("/workshop/withdrawals", json={
        "part_id": oil["id"], "work_order_id": order["id"], "quantity": 3}), 201)
    ok(as_("tech").post("/workshop/withdrawals", json={
        "part_id": oil["id"], "quantity": 2, "purpose": "internal"}), 201)
    assert (balance(as_, oil, drum), balance(as_, oil, car), stock_of(as_, oil)) == (180, 15, 195)

    billed = [line for line in detail(as_, order)["basis"]["lines"] if line["kind"] == "part"]
    assert [(Decimal(line["quantity"]), line["unit"], Decimal(line["amount"])) for line in billed] == [(3, "l", 267)]
    used = ok(as_("lager").get("/workshop/reports/shrinkage", params={"from": day(-1), "to": day(0)}))["rows"][0]
    assert (used["on_jobs"], used["internal"], used["stock"]) == (3, 2, 195)


def test_two_visits_the_same_day_and_a_return_visit(shop):
    """One fee for the day within the radius, a new one another day, and
    kilometres beyond it."""
    _, users, as_ = shop
    ok(set_prices(as_("office"), callout_fee="495", mileage_rate="6.50"))
    near, far = make_machine(as_)[1], make_machine(as_, "MK-2001")[1]
    first, second, away = job(as_, users, near), job(as_, users, near), job(as_, users, far)
    ok(visit(as_, first, quantity="12"), 201)
    assert ok(visit(as_, second), 201)["included"] is True
    assert ok(visit(as_, second, trip_date=day(-1)), 201)["included"] is False
    ok(visit(as_, away, quantity="70"), 201)
    fees = [sum(Decimal(row["amount"]) for row in detail(as_, order)["charges"]) for order in (first, second, away)]
    assert fees == [495, 495, Decimal("910")]


def test_the_assistant_says_when_it_has_nothing_to_go_on(shops):  # noqa: F811
    as_, seed = shops["a"]
    # Nothing in the company's data or manuals: no answer is made up.
    reply = ask(as_, "tech", "Vilket åtdragningsmoment har svänghjulet enligt manualen?")
    assert reply["sources"] == []
    assert "Inget i de uppladdade manualerna matchar frågan." in reply["answer"]
    # Another company's machine is not known here.
    reply = ask(as_, "office", "Visa historiken för MK-2002")
    assert reply["sources"] == []
    assert "Ingen maskin eller kund i frågan hittades." in reply["answer"]
    # An old order is found and linked.
    reply = ask(as_, "office", "Vad gjordes på MK-1001 senast?")
    assert seed["done"]["id"] in {source["id"] for source in reply["sources"]}
