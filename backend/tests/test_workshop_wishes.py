"""What a workshop does around its jobs: campaign discounts, the service
van's fee, waiting for suppliers' invoices and for parts on order, support
calls, the service kit and shrinkage."""

import uuid

from datetime import timedelta
from decimal import Decimal

import pytest

from alembic import command

from conftest import alembic_config, test_engine
from test_billing import audit, detail, ok, set_prices
from test_jobs import make_customer, make_machine, make_order, make_part, shift_clock
from test_locations import new_shop
from test_lots import part as tracked_part
from test_purchasing import order as purchase_order, receive, supplier

from app.workshop.billing import local_day
from app.workshop.common import now
from app.workshop.field_service import _interval


@pytest.fixture
def shop(client):
    return new_shop(client)


def today():
    return local_day(now())


def day(offset):
    return (today() + timedelta(days=offset)).isoformat()


def campaign(as_, **fields):
    body = {"name": "Vinterkampanj", "percent": "10", "starts_on": day(-10), "ends_on": day(10), **fields}
    return as_("office").post("/workshop/campaigns", json=body)


def patch(as_, order, who="office", **fields):
    return as_(who).patch(f"/workshop/work-orders/{order['id']}", json=fields)


def job(as_, users, machine=None, **fields):
    return make_order(as_, machine_id=machine["id"] if machine else None, assigned_to=users["tech"], **fields)


def finish(as_, order, seconds=3600, who="tech"):
    ok(as_(who).post(f"/workshop/work-orders/{order['id']}/start"))
    shift_clock(order["id"], seconds)
    return ok(as_(who).post(f"/workshop/work-orders/{order['id']}/complete", json={}))


def withdraw(as_, order, item, quantity=1):
    return ok(as_("tech").post("/workshop/withdrawals", json={
        "part_id": item["id"], "work_order_id": order["id"], "quantity": quantity}), 201)


def lines(as_, order, kind):
    return [line for line in detail(as_, order)["basis"]["lines"] if line["kind"] == kind]


# -------------------------
# Campaigns
# -------------------------

def test_one_change_gives_the_campaign_on_both_hours_and_parts(shop):
    _, users, as_ = shop
    winter = ok(campaign(as_), 201)
    order, item = job(as_, users, customer_id=make_customer(as_)["id"]), make_part(as_, price="1000.00")
    withdraw(as_, order, item, 2)
    finish(as_, order)

    ok(patch(as_, order, campaign_id=winter["id"]))
    seen = detail(as_, order)
    rate = Decimal(seen["hourly_rate"])
    assert seen["campaign"]["name"] == "Vinterkampanj"
    assert [Decimal(line["discount_percent"]) for line in seen["basis"]["lines"]] == [10, 10]
    assert Decimal(seen["labor_amount"]) == rate * Decimal("0.9")
    assert Decimal(seen["parts_amount"]) == Decimal("1800")
    assert audit(as_, "work_order.campaign_changed")[0]["details"]["to"] == "Vinterkampanj"

    # The invoice keeps it, also when the campaign is ended.
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/approve"))
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/invoiced"))
    ok(as_("office").post(f"/workshop/campaigns/{winter['id']}/archive"))
    frozen = detail(as_, order)["basis"]
    assert frozen["frozen"] and Decimal(frozen["labor_discount_percent"]) == 10
    assert patch(as_, order, campaign_id=None).status_code == 409


def test_the_customers_own_larger_discount_is_kept_and_never_added(shop):
    _, users, as_ = shop
    customer, machine = make_machine(as_)
    ok(as_("office").patch(f"/workshop/customers/{customer['id']}", json={"parts_discount_percent": "15"}))
    order = job(as_, users, machine, campaign_id=ok(campaign(as_), 201)["id"])
    withdraw(as_, order, make_part(as_))
    assert Decimal(lines(as_, order, "part")[0]["discount_percent"]) == 15
    assert Decimal(lines(as_, order, "labor")[0]["discount_percent"]) == 10


def test_a_campaign_is_for_orders_booked_in_its_period(shop):
    _, users, as_ = shop
    order = job(as_, users)
    over = ok(campaign(as_, starts_on=day(-30), ends_on=day(-1)), 201)
    last_day = ok(campaign(as_, starts_on=day(-30), ends_on=day(0)), 201)
    assert patch(as_, order, campaign_id=over["id"]).status_code == 409
    ok(patch(as_, order, campaign_id=last_day["id"]))
    ok(as_("office").post(f"/workshop/campaigns/{last_day['id']}/archive"))
    assert patch(as_, job(as_, users), campaign_id=last_day["id"]).status_code == 409
    # Ended for new orders; the one that has it keeps it.
    assert detail(as_, order)["campaign"]["id"] == last_day["id"]


@pytest.mark.parametrize("fields", [
    {"percent": "0"}, {"percent": "101"}, {"name": "  "}, {"on_labor": False, "on_parts": False},
    {"starts_on": "2026-03-01", "ends_on": "2026-02-28"},
])
def test_impossible_campaigns_are_refused(shop, fields):
    assert campaign(shop[2], **fields).status_code == 422


def test_campaigns_are_the_offices_and_the_companys(shop, client):
    _, users, as_ = shop
    winter = ok(campaign(as_), 201)
    assert as_("tech").post("/workshop/campaigns", json={}).status_code == 403
    assert patch(as_, job(as_, users), who="tech", campaign_id=winter["id"]).status_code == 403
    _, other_users, other = new_shop(client)
    assert ok(other("office").get("/workshop/campaigns")) == []
    assert patch(other, job(other, other_users), campaign_id=winter["id"]).status_code == 404
    assert other("office").post(f"/workshop/campaigns/{winter['id']}/archive").status_code == 404


# -------------------------
# The service van
# -------------------------

def visit(as_, order, **fields):
    return as_("tech").post(f"/workshop/work-orders/{order['id']}/charges", json={"kind": "service_trip", **fields})


def test_a_near_customer_pays_one_fee_a_day(shop):
    _, users, as_ = shop
    ok(set_prices(as_("office"), callout_fee="495", mileage_rate="6.50"))
    customer, machine = make_machine(as_)
    order, second = job(as_, users, machine), job(as_, users, machine)

    first = ok(visit(as_, order, quantity="50"), 201)
    # The technician sees that it was recorded, not what it costs.
    assert (first["kind"], first["included"], first["amount"]) == ("callout", False, None)
    assert Decimal(detail(as_, order)["charges"][0]["amount"]) == 495
    # The distance is now known, and the day's fee is paid, also for the
    # customer's other order.
    assert Decimal(ok(as_("office").get("/workshop/customers"))[0]["distance_km"]) == 50
    for again in (order, second):
        assert ok(visit(as_, again), 201)["included"] is True
    assert len(detail(as_, order)["charges"]) == 1 and detail(as_, second)["charges"] == []

    yesterday = ok(visit(as_, second, trip_date=day(-1)), 201)
    assert (yesterday["kind"], yesterday["included"]) == ("callout", False)


def test_a_far_customer_pays_the_kilometres_there_and_back(shop):
    _, users, as_ = shop
    ok(set_prices(as_("office"), callout_fee="495", mileage_rate="6.50"))
    order = job(as_, users, make_machine(as_)[1])
    row = ok(visit(as_, order, quantity="50.1"), 201)
    assert (row["kind"], Decimal(row["quantity"])) == ("mileage", Decimal("100.2"))
    assert Decimal(detail(as_, order)["charges"][0]["amount"]) == Decimal("651.30")
    assert ok(visit(as_, order), 201)["included"] is False


def test_the_radius_is_the_companys_and_the_distance_must_be_known(shop):
    _, users, as_ = shop
    ok(set_prices(as_("office"), callout_fee="495", mileage_rate="6.50", callout_radius_km="20"))
    order = job(as_, users)
    assert visit(as_, order).status_code == 422
    assert ok(visit(as_, order, quantity="30"), 201)["kind"] == "mileage"
    assert visit(as_, order, quantity="10", trip_date=day(3)).status_code == 422
    # Prices saved by a caller that does not know the rules leave them alone.
    ok(set_prices(as_("office"), callout_fee="500"))
    assert Decimal(ok(as_("tech").get("/workshop/prices"))["callout_radius_km"]) == 20


# -------------------------
# Waiting for a supplier's invoice
# -------------------------

def test_the_invoice_waits_for_the_suppliers(shop):
    _, users, as_ = shop
    order = job(as_, users, customer_id=make_customer(as_)["id"])
    base = f"/workshop/work-orders/{order['id']}"
    held = ok(as_("tech").post(f"{base}/invoice-holds", json={"supplier": "AC-firman", "note": "Tömning AC"}), 201)
    hold = held["invoice_holds"][0]
    finish(as_, order)
    ok(as_("office").post(f"{base}/approve"))
    refused = as_("office").post(f"{base}/invoiced")
    assert refused.status_code == 409 and "supplier" in refused.json()["detail"]
    waiting = next(row for row in ok(as_("office").get("/workshop/work-orders")) if row["id"] == order["id"])
    assert waiting["open_holds"] == 1

    assert as_("tech").post(f"{base}/invoice-holds/{hold['id']}/release", json={}).status_code == 403
    released = ok(as_("office").post(f"{base}/invoice-holds/{hold['id']}/release", json={"price": "2400"}))
    external = next(line for line in released["basis"]["lines"] if line["kind"] == "external")
    assert (external["description"], Decimal(external["amount"])) == ("Legoarbete, Tömning AC", 2400)
    assert as_("office").post(f"{base}/invoice-holds/{hold['id']}/release", json={}).status_code == 409
    # The external work is a new cost: the order is approved again.
    assert as_("office").post(f"{base}/invoiced").status_code == 409
    ok(as_("office").post(f"{base}/approve"))
    ok(as_("office").post(f"{base}/invoiced"))
    assert detail(as_, order)["basis"]["frozen"]
    assert as_("office").get(f"{base}/invoice-basis.pdf").status_code == 200
    assert as_("office").get(f"{base}/service-report.pdf").status_code == 200


# -------------------------
# Parts on order
# -------------------------

def wait_for(as_, order, item, quantity=1, who="tech"):
    return as_(who).post(f"/workshop/work-orders/{order['id']}/backorders",
                         json={"part_id": item["id"], "quantity": quantity})


def stock_of(as_, item):
    return next(row for row in ok(as_("lager").get("/workshop/parts")) if row["id"] == item["id"])["stock_quantity"]


def test_an_ordered_part_goes_into_stock_and_out_to_the_job(shop):
    _, users, as_ = shop
    ok(set_prices(as_("office"), parts_markup_percent="30"))
    item = make_part(as_, stock=0, price="0")
    order, later = job(as_, users, customer_id=make_customer(as_)["id"]), job(as_, users)
    ok(wait_for(as_, order, item, 2), 201)
    line = ok(wait_for(as_, order, item), 201)["backorders"][0]
    assert (line["status"], line["quantity"]) == ("to_order", 3)
    ok(wait_for(as_, later, item, 2), 201)

    suggestion = ok(as_("lager").get("/workshop/purchase-suggestions"))[0]
    assert (suggestion["for_orders"], suggestion["suggested_quantity"], suggestion["min_level"]) == (5, 5, None)

    # Four are ordered: enough for the first job, not for the second.
    bought = purchase_order(as_, supplier(as_)["id"], [{"part_id": item["id"], "quantity": 4, "unit_price": "200"}])
    ok(as_("lager").post(f"/workshop/purchase-orders/{bought['id']}/order"))
    assert detail(as_, order)["backorders"][0]["status"] == "ordered"
    assert detail(as_, order)["backorders"][0]["purchase_order_number"] == bought["number"]
    assert detail(as_, later)["backorders"][0]["status"] == "to_order"
    assert ok(as_("lager").get("/workshop/purchase-suggestions"))[0]["suggested_quantity"] == 1

    finish(as_, order)
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/approve"))
    assert as_("office").post(f"/workshop/work-orders/{order['id']}/invoiced").status_code == 409
    ok(receive(as_, item, 4, bought["lines"][0]["id"]), 201)

    seen = detail(as_, order)
    assert seen["backorders"][0]["status"] == "received" and seen["work_order"]["open_backorders"] == 0
    # 200 kr and 30 % markup.
    assert (seen["lines"][0]["quantity"], Decimal(seen["lines"][0]["unit_price"])) == (3, 260)
    assert detail(as_, later)["lines"][0]["quantity"] == 1
    assert stock_of(as_, item) == 0
    # The part came after the approval.
    assert detail(as_, order)["work_order"]["approved_at"] is None
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/approve"))
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/invoiced"))


def test_what_nobody_waits_for_stays_in_stock(shop):
    _, users, as_ = shop
    item, order, cancelled = make_part(as_, stock=0), job(as_, users), job(as_, users)
    ok(wait_for(as_, order, item, 2), 201)
    line = ok(wait_for(as_, cancelled, item, 2), 201)["backorders"][0]
    base = f"/workshop/work-orders/{cancelled['id']}/backorders/{line['id']}"
    assert ok(as_("tech").delete(base))["backorders"][0]["status"] == "cancelled"
    assert as_("tech").delete(base).status_code == 409
    ok(receive(as_, item, 5, None), 201)
    assert stock_of(as_, item) == 3
    assert detail(as_, cancelled)["lines"] == []


def test_goods_received_to_a_job_fill_that_jobs_line(shop):
    _, users, as_ = shop
    item, first, named = make_part(as_, stock=0), job(as_, users), job(as_, users)
    ok(wait_for(as_, first, item), 201)
    ok(wait_for(as_, named, item), 201)
    ok(receive(as_, item, 1, None, work_order_id=named["id"]), 201)
    assert detail(as_, named)["work_order"]["open_backorders"] == 0
    assert detail(as_, first)["work_order"]["open_backorders"] == 1


def test_batches_follow_the_part_to_each_job(shop):
    _, users, as_ = shop
    item = tracked_part(as_)
    first, second = job(as_, users), job(as_, users)
    ok(wait_for(as_, first, item, 3), 201)
    ok(wait_for(as_, second, item, 3), 201)
    ok(receive(as_, item, 5, None, lots=[{"number": "A", "quantity": 2}, {"number": "B", "quantity": 3}]), 201)
    lots = [[(lot["number"], lot["quantity"]) for lot in detail(as_, order)["lines"][0]["lots"]]
            for order in (first, second)]
    assert lots == [[("A", 2), ("B", 1)], [("B", 2)]]


def test_a_part_without_a_price_holds_the_invoice(shop):
    _, users, as_ = shop
    item, order = make_part(as_, stock=0, price="0"), job(as_, users)
    ok(wait_for(as_, order, item, 2), 201)
    bought = purchase_order(as_, supplier(as_, "Granit")["id"], [{"part_id": item["id"], "quantity": 2}])
    ok(as_("lager").post(f"/workshop/purchase-orders/{bought['id']}/order"))
    for _ in range(2):
        ok(receive(as_, item, 1, bought["lines"][0]["id"]), 201)
    holds = detail(as_, order)["invoice_holds"]
    assert [hold["supplier"] for hold in holds] == ["Granit"]
    assert item["article_number"] in holds[0]["note"]


def test_other_jobs_and_companies_are_out_of_reach(shop, client):
    _, users, as_ = shop
    item, order = make_part(as_), make_order(as_, assigned_to=users["tech2"]) if "tech2" in users else job(as_, users)
    _, other_users, other = new_shop(client)
    theirs = job(other, other_users)
    assert wait_for(as_, theirs, item).status_code == 404
    assert wait_for(other, theirs, item).status_code == 404
    assert as_("tech").post(f"/workshop/work-orders/{theirs['id']}/invoice-holds",
                            json={"supplier": "X"}).status_code == 404
    assert wait_for(as_, order, item, who="viewer").status_code == 403


# -------------------------
# Support calls
# -------------------------

def test_a_short_call_pauses_the_job_and_costs_nothing(shop):
    _, users, as_ = shop
    customer, machine = make_machine(as_)
    running = job(as_, users, machine)
    ok(as_("tech").post(f"/workshop/work-orders/{running['id']}/start"))

    call = ok(as_("tech").post("/workshop/phone-calls",
                               json={"customer_id": customer["id"], "phone": "070-174 06 11"}), 201)
    assert (call["kind"], call["status"], call["interrupted_order_id"]) == ("phone_support", "in_progress", running["id"])
    assert detail(as_, running)["work_order"]["status"] == "paused"
    assert detail(as_, call)["customer"]["id"] == customer["id"]

    shift_clock(call["id"], 5 * 60)
    ended = ok(as_("tech").post(f"/workshop/work-orders/{call['id']}/complete", json={"work_text": "Återställ larm."}))
    assert ended["status"] == "no_charge"
    assert as_("office").post(f"/workshop/work-orders/{call['id']}/invoiced").status_code == 409
    # The office can still decide to bill it.
    assert ok(as_("office").post(f"/workshop/work-orders/{call['id']}/reopen"))["status"] == "paused"


def test_a_long_call_or_one_with_material_is_invoiced(shop):
    _, users, as_ = shop
    call = ok(as_("tech").post("/workshop/phone-calls", json={}), 201)
    shift_clock(call["id"], 45 * 60)
    ended = ok(as_("tech").post(f"/workshop/work-orders/{call['id']}/complete", json={}))
    assert (ended["status"], Decimal(ended["billed_hours"])) == ("completed", Decimal("0.75"))
    short = ok(as_("tech").post("/workshop/phone-calls", json={}), 201)
    withdraw(as_, short, make_part(as_))
    assert ok(as_("tech").post(f"/workshop/work-orders/{short['id']}/complete", json={}))["status"] == "completed"


def test_the_technician_says_who_called(shop):
    _, users, as_ = shop
    customer, _ = make_machine(as_)
    call = ok(as_("tech").post("/workshop/phone-calls", json={"phone": "0171-12 34"}), 201)
    assert "0171-12 34" in call["description"]
    ok(patch(as_, call, who="tech", customer_id=customer["id"]))
    assert patch(as_, job(as_, users), who="tech", customer_id=customer["id"]).status_code == 403
    assert patch(as_, call, who="tech", customer_id=str(uuid.uuid4())).status_code == 404
    assert as_("viewer").post("/workshop/phone-calls", json={}).status_code == 403


# -------------------------
# The service kit
# -------------------------

@pytest.mark.parametrize("text, hours", [
    ("1000-timmars service", 1000), ("Service 1 000 h", 1000), ("500 tim", 500), ("2000timmarsservice", 2000),
    ("Byt slang 1000 mm", None), ("Bromsar", None), (None, None),
])
def test_the_interval_is_read_from_the_text(text, hours):
    assert _interval(text) == hours


def test_the_kit_comes_from_the_last_service_of_the_same_kind(shop):
    _, users, as_ = shop
    customer, machine = make_machine(as_)
    twin = ok(as_("admin").post("/workshop/machines", json={
        "machine_number": "MK-2", "model": machine["model"], "customer_id": customer["id"]}), 201)
    small, big = make_part(as_, number="OLJEFILTER"), make_part(as_, number="LUFTFILTER")
    for text, target, item in (("500-timmars service", machine, small), ("1000-timmars service", twin, big)):
        order = job(as_, users, target, description=text)
        withdraw(as_, order, item, 2)
        finish(as_, order)

    def kit(text, target=machine):
        return ok(as_("tech").get(f"/workshop/work-orders/{job(as_, users, target, description=text)['id']}/service-kit"))

    same = kit("Service 500 h")
    assert (same["same_machine"], same["parts"][0]["article_number"], same["parts"][0]["quantity"]) == (True, "OLJEFILTER", 2)
    model = kit("1000 timmars")
    assert (model["same_machine"], model["machine_number"], model["parts"][0]["article_number"]) == (False, "MK-2", "LUFTFILTER")
    assert kit("Service")["interval_hours"] is None and kit("Service")["parts"]
    assert kit("2000 timmars") is None and kit("Gnissel") is None


# -------------------------
# Shrinkage
# -------------------------

def test_the_report_shows_what_was_used_and_what_went_missing(shop):
    _, users, as_ = shop
    oil = ok(as_("admin").post("/workshop/parts", json={
        "article_number": "OLJA", "name": "Motorolja", "unit": "l", "whole_units": False,
        "initial_stock": 200, "purchase_price": "40"}), 201)
    order = job(as_, users)
    withdraw(as_, order, oil, 20)
    ok(as_("tech").post("/workshop/withdrawals", json={"part_id": oil["id"], "quantity": 5, "purpose": "internal"}), 201)

    def row():
        report = ok(as_("lager").get("/workshop/reports/shrinkage", params={"from": day(-7), "to": day(0)}))
        return report, report["rows"][0]

    _, before = row()
    assert (before["on_jobs"], before["internal"], before["stock"], before["count_due"]) == (20, 5, 175, True)

    count = ok(as_("lager").post("/workshop/reconciliations", json={"part_id": oil["id"], "actual_quantity": 170}), 201)
    ok(as_("admin").post(f"/workshop/reconciliations/{count['id']}/review", json={"decision": "approved"}))
    report, after = row()
    assert (after["difference"], Decimal(after["difference_value"]), after["count_due"]) == (-5, -200, False)
    assert Decimal(report["missing_value"]) == 200
    assert as_("lager").get("/workshop/reports/shrinkage",
                            params={"from": day(0), "to": day(-1)}).status_code == 422


# -------------------------
# The migration
# -------------------------

def test_the_downgrade_refuses_to_lose_what_the_old_schema_cannot_hold(shop):
    _, _, as_ = shop
    call = ok(as_("tech").post("/workshop/phone-calls", json={}), 201)
    ok(as_("tech").post(f"/workshop/work-orders/{call['id']}/complete", json={}))
    with test_engine.connect() as connection:
        with pytest.raises(RuntimeError, match="closed without an invoice"):
            command.downgrade(alembic_config(connection), "f1b7c3e9a2d4")
        connection.rollback()
