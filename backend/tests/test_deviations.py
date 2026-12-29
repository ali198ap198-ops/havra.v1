"""Avvikelser (app/workshop/deviations): one row per thing, the same
numbers everywhere, and nothing charged or corrected without a person."""

import uuid

from datetime import timedelta
from decimal import Decimal

import pytest

from conftest import TestingSessionLocal

from app.services import assistant_ops
from app.workshop.common import now
from app.workshop.dependencies import WorkshopActor
from app.workshop.models import DeviationDB, PartWithdrawalDB, StockMovementDB

from test_billing import audit, detail, ok
from test_jobs import make_machine, make_order, make_part, shift_clock
from test_locations import balance, default_location, flagged, new_shop, shelf, transfer, van
from test_workshop_wishes import finish, job, withdraw


@pytest.fixture
def shop(client):
    return new_shop(client)


def listed(as_, who="admin", **params):
    return ok(as_(who).get("/workshop/deviations", params=params))


def found(as_, kind, who="admin", **params):
    return [each for each in listed(as_, who, **params)["items"] if each["kind"] == kind]


def act(as_, deviation, what, who="office", code=200, **body):
    return ok(as_(who).post(f"/workshop/deviations/{deviation['id']}/{what}", json=body), code)


def decide(as_, deviation, status, who="office", **body):
    return act(as_, deviation, "status", who, status=status, **body)


def named_part(as_, name, stock=10, price="100.00", unit="st", **fields):
    return ok(as_("admin").post("/workshop/parts", json={
        "article_number": f"ART-{uuid.uuid4().hex[:6]}", "name": name, "initial_stock": stock, "unit_price": price,
        "unit": unit, "whole_units": unit == "st", **fields}), 201)


def hand_over(as_, order, text, seconds=3600):
    ok(as_("tech").post(f"/workshop/work-orders/{order['id']}/start"))
    shift_clock(order["id"], seconds)
    return ok(as_("tech").post(f"/workshop/work-orders/{order['id']}/complete", json={"work_text": text}))


def count(as_, part, quantity, who="lager"):
    return as_(who).post("/workshop/reconciliations", json={"part_id": part["id"], "actual_quantity": quantity})


# -------------------------
# The same thing once, and the same numbers
# -------------------------

def test_a_deviation_is_one_row_however_often_it_is_looked_for(shop):
    _, users, as_ = shop
    part = make_part(as_, stock=1)
    withdraw(as_, job(as_, users), part, 3)
    first = found(as_, "negative_stock")
    assert len(first) == 1 and first[0]["quantity"] == -2
    for _ in range(3):
        again = found(as_, "negative_stock")
    assert [each["id"] for each in again] == [first[0]["id"]]
    events = ok(as_("admin").get(f"/workshop/deviations/{first[0]['id']}"))["events"]
    assert [each["kind"] for each in events] == ["found"]


def test_the_assistant_and_the_page_have_the_same_numbers(shop):
    tenant_id, users, as_ = shop
    low = make_part(as_, stock=1)
    ok(as_("admin").patch(f"/workshop/parts/{low['id']}", json={"min_level": 5}))
    withdraw(as_, job(as_, users), make_part(as_, stock=0), 2)
    ok(count(as_, make_part(as_, stock=4), 3), 201)
    page = listed(as_)
    live = ok(as_("admin").get("/assistant/briefing"))["live"]["stock"]
    assert page["views"]["todo"] == live["total"] == sum(live["counts"].values())
    counts = {each["group"]: each["count"] for each in page["groups"]}
    assert counts == {"negative": 1, "count": 1, "low": 1, "shortage": 1}
    assert (live["counts"]["negative"], live["counts"]["count_diffs"], live["counts"]["below_min"],
            live["counts"]["order_shortages"]) == (1, 1, 1, 1)
    # Every number opens on exactly the rows it counts.
    for group, number in counts.items():
        assert listed(as_, group=group)["total"] == number


def test_a_settled_deviation_stays_settled_until_it_changes(shop):
    _, users, as_ = shop
    part, order = make_part(as_, stock=1), job(as_, users)
    withdraw(as_, order, part, 3)
    one = found(as_, "negative_stock")[0]
    decide(as_, one, "dismissed", comment="Leveransen är på väg.")
    assert found(as_, "negative_stock") == []
    assert found(as_, "negative_stock", view="done")[0]["status"] == "dismissed"
    withdraw(as_, order, part, 1)
    again = found(as_, "negative_stock")[0]
    assert again["id"] == one["id"] and again["quantity"] == -3 and again["decided_name"] is None
    events = ok(as_("admin").get(f"/workshop/deviations/{one['id']}"))["events"]
    assert [each["kind"] for each in events] == ["changed", "dismissed", "found"]


def test_a_deviation_that_is_gone_closes_and_says_when_it_returns(shop):
    _, users, as_ = shop
    part, order = make_part(as_, stock=1), job(as_, users)
    withdraw(as_, order, part, 3)
    one = found(as_, "negative_stock")[0]
    ok(as_("admin").post("/workshop/receipts", json={"part_id": part["id"], "quantity": 5, "reference": "FS-1"},
                         headers={"Idempotency-Key": str(uuid.uuid4())}), 201)
    assert found(as_, "negative_stock") == []
    done = found(as_, "negative_stock", view="done")[0]
    assert done["id"] == one["id"] and done["cleared_at"] and done["decided_by"] is None
    withdraw(as_, order, part, 4)
    back = found(as_, "negative_stock")[0]
    assert back["id"] == one["id"] and back["occurrences"] == 2 and back["cleared_at"] is None
    assert any("Har återkommit" in reason for reason in back["reasons"])


def test_two_companies_never_see_each_others_deviations(shop, client):
    _, users, as_ = shop
    withdraw(as_, job(as_, users), make_part(as_, stock=0), 2)
    one = found(as_, "negative_stock")[0]
    _, _, other = new_shop(client)
    assert listed(other)["total"] == 0
    assert other("admin").get(f"/workshop/deviations/{one['id']}").status_code == 404
    assert other("admin").post(f"/workshop/deviations/{one['id']}/status", json={"status": "dismissed"}).status_code == 404


# -------------------------
# What is found
# -------------------------

def test_a_count_shows_the_difference_it_was_registered_with(shop):
    _, users, as_ = shop
    part = make_part(as_, stock=10)
    ok(count(as_, part, 8), 201)
    one = found(as_, "count_difference")[0]
    assert one["quantity"] == -2 and one["confidence"] == "high" and "Saldot har ändrats" not in one["description"]
    withdraw(as_, job(as_, users), part, 1)
    one = found(as_, "count_difference")[0]
    assert one["quantity"] == -2 and one["confidence"] == "low" and "Saldot har ändrats" in one["description"]


def test_approved_counts_are_suspected_shrinkage_or_confirmed(shop):
    _, _, as_ = shop
    lost, extra = make_part(as_, stock=10), make_part(as_, stock=10)
    for part, quantity in ((lost, 7), (extra, 12)):
        row = ok(count(as_, part, quantity), 201)
        ok(as_("admin").post(f"/workshop/reconciliations/{row['id']}/review", json={"decision": "approved"}))
    assert [each["part_id"] for each in found(as_, "shrinkage")] == [lost["id"]]
    # Already approved by a person: known, nothing to deal with.
    confirmed = found(as_, "confirmed_difference", view="info")
    assert [each["part_id"] for each in confirmed] == [extra["id"]] and confirmed[0]["severity"] == "info"


def test_a_van_below_zero_with_stock_in_the_store_is_a_missed_transfer(shop):
    _, users, as_ = shop
    part = make_part(as_, stock=10)
    bil = van(as_, users)
    withdraw(as_, job(as_, users), part, 2)
    one = found(as_, "missed_transfer")[0]
    assert one["location_id"] == bil["id"] and "finns 10 st" in one["description"]
    assert any("överföringen" in cause for cause in one["causes"])


def test_a_place_below_zero_with_the_part_elsewhere_is_a_wrong_place(shop):
    _, users, as_ = shop
    part, other = make_part(as_, stock=10), shelf(as_, "B-02")
    ok(as_("tech").post("/workshop/withdrawals", json={
        "part_id": part["id"], "work_order_id": job(as_, users)["id"], "quantity": 2, "location_id": other["id"]}), 201)
    assert found(as_, "wrong_location")[0]["location_id"] == other["id"]


def test_a_shortage_for_a_job_that_is_near_is_urgent(shop):
    _, _, as_ = shop
    part = make_part(as_, stock=1)
    order = make_order(as_, planned_date=now().date().isoformat(), priority="urgent")
    ok(as_("office").put(f"/workshop/work-orders/{order['id']}/planned-parts",
                         json={"lines": [{"part_id": part["id"], "quantity": 4}]}))
    one = found(as_, "planned_shortage")[0]
    assert one["severity"] == "critical" and one["quantity"] == 3
    assert {"Ett jobb är planerat inom två dagar", "Ett akut jobb behöver materialet"} <= set(one["reasons"])


def test_the_same_place_corrected_three_times_is_a_recurring_error(shop):
    _, _, as_ = shop
    part = make_part(as_, stock=10)
    for quantity in (9, 8, 7):
        row = ok(count(as_, part, quantity), 201)
        ok(as_("admin").post(f"/workshop/reconciliations/{row['id']}/review", json={"decision": "approved"}))
    assert "rättats 3 gånger" in found(as_, "recurring_count_error")[0]["description"]


def test_stock_nobody_has_touched_for_a_year_is_slow(shop):
    _, _, as_ = shop
    part = make_part(as_, stock=10, price="400.00")
    assert found(as_, "slow_stock") == []
    with TestingSessionLocal() as db:
        # Ledger rows cannot be changed, so an old one is written.
        first = db.query(StockMovementDB).filter_by(part_id=uuid.UUID(part["id"])).one()
        assert first.kind == "opening_balance"
        from app.workshop.deviations import stock
        later = now() + timedelta(days=366)
        original, stock.now = stock.now, lambda: later
        try:
            slow = stock.slow_stock(db, first.tenant_id)
        finally:
            stock.now = original
    assert [each.part_id for each in slow] == [uuid.UUID(part["id"])] and slow[0].amount == Decimal("4000.00")


def test_a_part_sold_under_what_it_costs_is_flagged_with_its_prices(shop):
    _, _, as_ = shop
    part = make_part(as_, price="100.00")
    ok(as_("admin").patch(f"/workshop/parts/{part['id']}", json={"purchase_price": "120.00"}))
    assert "100,00 kr" in found(as_, "sales_price_deviation")[0]["description"]


# -------------------------
# Who sees and does what
# -------------------------

def test_technicians_do_not_open_the_page(shop):
    _, _, as_ = shop
    assert as_("tech").get("/workshop/deviations").status_code == 403


def test_only_whoever_invoices_sees_what_customers_should_pay(shop):
    _, users, as_ = shop
    named_part(as_, "Motorolja 10W-40", unit="l")
    hand_over(as_, job(as_, users), "Bytt motorolja")
    assert len(found(as_, "missing_material", "office")) == 1
    store = listed(as_, "lager")
    assert store["items"] == [] and store["money"] is None and not any(g["group"] == "billing" for g in store["groups"])


def test_the_assistant_gives_technicians_no_amounts_or_invoice_matters(shop):
    tenant_id, users, as_ = shop
    named_part(as_, "Motorolja 10W-40", unit="l")
    hand_over(as_, job(as_, users), "Bytt motorolja")
    cheap = make_part(as_, price="100.00")
    ok(as_("admin").patch(f"/workshop/parts/{cheap['id']}", json={"purchase_price": "120.00"}))
    with TestingSessionLocal() as db:
        actor = WorkshopActor(tenant_id=uuid.UUID(str(tenant_id)), user_id=uuid.UUID(str(users["tech"])), role="technician")
        stock = assistant_ops.stock_deviations(db, actor)
    assert stock["total"] == 0 and "kr" not in str(stock["items"])


def test_a_blind_counts_differences_wait_for_whoever_approves(shop):
    _, _, as_ = shop
    part = make_part(as_, stock=10)
    made = ok(as_("admin").post("/workshop/stock-counts", json={"name": "Blind", "kind": "full", "blind": True}), 201)
    whole = ok(as_("lager").get(f"/workshop/stock-counts/{made['id']}"))
    line = next(each for each in whole["lines"] if each["part_id"] == part["id"])
    for each in whole["lines"]:
        ok(as_("lager").post(f"/workshop/stock-counts/{made['id']}/entries", json={
            "entries": [{"line_id": each["id"], "quantity": 8 if each["id"] == line["id"] else 0}]}))
    assert found(as_, "count_difference") == []
    submitted = as_("lager").post(f"/workshop/stock-counts/{made['id']}/submit")
    assert submitted.status_code == 200, submitted.text
    assert found(as_, "count_difference", "admin")[0]["quantity"] == -2
    assert found(as_, "count_difference", "lager") == []


# -------------------------
# Handling
# -------------------------

def test_a_deviation_is_assigned_commented_explained_and_reopened(shop):
    _, users, as_ = shop
    withdraw(as_, job(as_, users), make_part(as_, stock=0), 2)
    one = found(as_, "negative_stock")[0]
    path = f"/workshop/deviations/{one['id']}"
    ok(as_("office").patch(path, json={"assigned_to": str(users["lager"])}))
    # A technician has no such page.
    assert as_("office").patch(path, json={"assigned_to": str(users["tech"])}).status_code == 422
    assert [each["id"] for each in listed(as_, "lager", mine=True)["items"]] == [one["id"]]
    ok(as_("lager").post(f"{path}/comments", json={"comment": "Leveransen låg kvar på bryggan."}))
    ok(as_("lager").patch(path, json={"cause": "registration_error"}))
    act(as_, one, "status", "lager", status="investigating")
    resolved = act(as_, one, "status", "lager", status="resolved")
    assert resolved["decided_name"] and resolved["cause"] == "registration_error"
    reopened = act(as_, one, "status", "lager", status="open", comment="Fel igen")
    assert reopened["status"] == "open" and reopened["decided_by"] is None
    assert [each["kind"] for each in reopened["events"]] == [
        "reopened", "resolved", "investigating", "cause", "comment", "assigned", "found"]


def test_a_recount_flags_the_part_and_changes_no_stock(shop):
    _, users, as_ = shop
    part = make_part(as_, stock=1)
    withdraw(as_, job(as_, users), part, 3)
    one = found(as_, "negative_stock")[0]
    before = balance(as_, part, {"id": one["location_id"]})
    assert act(as_, one, "recount")["status"] == "investigating"
    assert balance(as_, part, {"id": one["location_id"]}) == before
    assert flagged(as_, part, {"id": one["location_id"]})


def test_people_report_what_the_app_cannot_find(shop):
    _, _, as_ = shop
    part = make_part(as_)
    made = ok(as_("lager").post("/workshop/deviations", json={
        "kind": "replaced_article_number", "description": "Leverantören har nytt nummer: 4711-B", "part_id": part["id"]}), 201)
    assert made["created_name"] and made["title"] == "Ersatt artikelnummer"
    # Looking for deviations does not close what a person has reported.
    assert [each["id"] for each in found(as_, "replaced_article_number")] == [made["id"]]
    assert as_("lager").post("/workshop/deviations", json={
        "kind": "missing_material", "description": "Olja"}).status_code == 403
    assert as_("viewer").post("/workshop/deviations", json={
        "kind": "other", "description": "Något"}).status_code == 403


# -------------------------
# Missing material before invoicing
# -------------------------

def oil_change(as_, users, text="Bytt motorolja och oljefilter samt kontrollerat hydrauliken."):
    """The example of the specification: the text names oil and a filter,
    the order has only the filter."""
    oil = named_part(as_, "Motorolja 10W-40", stock=100, price="95.00", unit="l")
    oil_filter = named_part(as_, "Oljefilter W950", price="189.00")
    _, machine = make_machine(as_)
    earlier = job(as_, users, machine, description="Service")
    withdraw(as_, earlier, oil, 12)
    hand_over(as_, earlier, "Bytt motorolja")
    order = job(as_, users, machine, description="Service")
    withdraw(as_, order, oil_filter, 1)
    hand_over(as_, order, text)
    return oil, oil_filter, order


def booked(as_, order):
    return {line["ref_id"] for line in detail(as_, order)["basis"]["lines"] if line["kind"] == "part"}


def test_material_named_in_the_text_but_not_on_the_order_is_suggested(shop):
    _, users, as_ = shop
    oil, oil_filter, order = oil_change(as_, users)
    missing = found(as_, "missing_material", work_order_id=order["id"])
    assert len(missing) == 1
    one = missing[0]
    assert "Motorolja nämns i arbetsbeskrivningen men saknas bland registrerade artiklar" in one["description"]
    # The article, the amount the machine took last time and what it is worth.
    assert one["part_id"] == oil["id"] and one["quantity"] == 12 and Decimal(str(one["amount"])) == 1140
    assert one["amount_basis"] == "sales" and one["confirmed_amount"] is None
    labels = [each["label"] for each in one["sources"]]
    assert any("Bytt motorolja och oljefilter" in label for label in labels) and any("samma maskin: 12 l" in label for label in labels)
    # Nothing is on the invoice because of it.
    assert booked(as_, order) == {oil_filter["id"]}


def test_the_office_must_answer_before_it_approves(shop):
    _, users, as_ = shop
    oil_change(as_, users)
    order = next(each for each in ok(as_("office").get("/workshop/work-orders")) if each["order_number"] == "1002")
    warnings = ok(as_("office").get(f"/workshop/work-orders/{order['id']}/billing-check"))["warnings"]
    gap = next(each for each in warnings if each["code"] == "missing_material")
    assert gap["level"] == "confirm" and gap["deviation_id"]
    assert as_("office").post(f"/workshop/work-orders/{order['id']}/approve", json={}).status_code == 409
    act(as_, {"id": gap["deviation_id"]}, "status", status="dismissed", decision="customer_supplied")
    warnings = ok(as_("office").get(f"/workshop/work-orders/{order['id']}/billing-check"))["warnings"]
    assert not any(each["code"] == "missing_material" for each in warnings)
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/approve", json={}))


def test_approving_with_the_warning_confirmed_settles_it(shop):
    _, users, as_ = shop
    _, _, order = oil_change(as_, users)
    one = found(as_, "missing_material", work_order_id=order["id"])[0]
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/approve", json={"confirmed": True}))
    after = ok(as_("office").get(f"/workshop/deviations/{one['id']}"))
    assert after["status"] == "dismissed" and after["events"][0]["comment"].startswith("Kontoret godkände")


def test_the_office_adds_the_material_and_the_amount_is_confirmed(shop):
    _, users, as_ = shop
    oil, _, order = oil_change(as_, users)
    one = found(as_, "missing_material", work_order_id=order["id"])[0]
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/approve", json={"confirmed": True}))
    decide(as_, one, "open")
    before = detail(as_, order)["basis"]
    done = act(as_, one, "material", part_id=oil["id"], quantity=10)
    assert done["decision"] == "added" and Decimal(str(done["confirmed_amount"])) == 950
    after = detail(as_, order)
    assert Decimal(str(after["basis"]["net_amount"])) - Decimal(str(before["net_amount"])) == 950
    # The office looks at the changed invoice again before it goes out.
    assert after["work_order"]["approved_at"] is None
    assert balance(as_, oil, {"id": done["location_id"]}) == 78
    logged = audit(as_, "work_order.material_added")[0]["details"]
    assert logged["quantity"] == "10" and logged["amount"] == "950.00"

    money = listed(as_)["money"]
    assert (Decimal(str(money["added_amount"])), Decimal(str(money["invoiced_amount"]))) == (950, 0)


def test_possible_added_and_invoiced_money_are_never_mixed(shop):
    _, users, as_ = shop
    oil, _, order = oil_change(as_, users)
    one = found(as_, "missing_material", work_order_id=order["id"])[0]

    def money():
        return tuple(Decimal(str(listed(as_)["money"][key])) for key in ("possible_amount", "added_amount", "invoiced_amount"))

    assert money() == (1140, 0, 0)
    act(as_, one, "material", part_id=oil["id"], quantity=12)
    assert money() == (0, 1140, 0)
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/approve", json={"confirmed": True}))
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/invoiced"))
    assert money() == (0, 0, 1140)


def test_material_included_in_an_agreed_price_is_booked_without_a_charge(shop):
    _, users, as_ = shop
    oil, _, order = oil_change(as_, users)
    one = found(as_, "missing_material", work_order_id=order["id"])[0]
    before = detail(as_, order)["basis"]["net_amount"]
    done = act(as_, one, "material", part_id=oil["id"], quantity=12, charge=False)
    assert Decimal(str(done["confirmed_amount"])) == 0 and detail(as_, order)["basis"]["net_amount"] == before
    assert oil["id"] in booked(as_, order)


def test_material_is_only_added_by_a_person_who_may_invoice_and_before_the_invoice(shop):
    _, users, as_ = shop
    oil, _, order = oil_change(as_, users)
    one = found(as_, "missing_material", work_order_id=order["id"])[0]
    body = {"part_id": oil["id"], "quantity": 1}
    for who in ("lager", "tech", "viewer"):
        assert as_(who).post(f"/workshop/deviations/{one['id']}/material", json=body).status_code in (403, 404)
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/approve", json={"confirmed": True}))
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/invoiced"))
    assert as_("office").post(f"/workshop/deviations/{one['id']}/material", json=body).status_code == 409


def test_a_text_that_gives_another_amount_than_the_order(shop):
    _, users, as_ = shop
    oil = named_part(as_, "Motorolja 10W-40", stock=100, price="95.00", unit="l")
    order = job(as_, users)
    withdraw(as_, order, oil, 3)
    hand_over(as_, order, "Fyllt på 4 liter motorolja.")
    one = found(as_, "note_conflict", work_order_id=order["id"])[0]
    assert "Texten säger 4 l motorolja men 3 l" in one["description"] and Decimal(str(one["amount"])) == 95


def test_a_word_no_article_has_is_asked_about_without_inventing_one(shop):
    _, users, as_ = shop
    order = job(as_, users)
    hand_over(as_, order, "Bytt kylarvätska.")
    one = found(as_, "missing_material", work_order_id=order["id"])[0]
    assert (one["part_id"], one["quantity"], one["amount"]) == (None, None, None)


def test_planned_material_that_was_never_taken_is_suggested(shop):
    _, users, as_ = shop
    part, order = named_part(as_, "Styrspindel vänster", price="850.00"), job(as_, users)
    ok(as_("office").put(f"/workshop/work-orders/{order['id']}/planned-parts",
                         json={"lines": [{"part_id": part["id"], "quantity": 2}]}))
    hand_over(as_, order, "Klart och provkört.")
    one = found(as_, "missing_material", work_order_id=order["id"])[0]
    assert "var planerat på ordern" in one["description"] and one["quantity"] == 2


def test_the_same_withdrawal_twice_is_asked_about(shop):
    _, users, as_ = shop
    part, order = make_part(as_), job(as_, users)
    withdraw(as_, order, part, 1)
    withdraw(as_, order, part, 1)
    finish(as_, order)
    assert "registrerades 2 gånger" in found(as_, "duplicate_withdrawal", work_order_id=order["id"])[0]["description"]


def test_hours_far_from_the_clock_and_material_without_a_price(shop):
    _, users, as_ = shop
    free, order = make_part(as_, price="0"), job(as_, users)
    withdraw(as_, order, free, 1)
    finish(as_, order, seconds=4 * 3600)
    ok(as_("office").patch(f"/workshop/work-orders/{order['id']}", json={"billed_hours": "1"}))
    kinds = {each["kind"] for each in listed(as_, work_order_id=order["id"])["items"]}
    assert kinds == {"hours_conflict", "unbilled_material"}


def test_the_technician_is_asked_before_the_job_is_handed_over_and_sees_no_prices(shop):
    _, users, as_ = shop
    oil, order = named_part(as_, "Motorolja 10W-40", unit="l"), job(as_, users)
    path = f"/workshop/work-orders/{order['id']}/material-check"
    gaps = ok(as_("tech").post(path, json={"work_text": "Bytt motorolja"}))
    assert [each["part_id"] for each in gaps] == [oil["id"]] and "amount" not in gaps[0] and " kr" not in gaps[0]["text"]
    withdraw(as_, order, oil, 4)
    assert ok(as_("tech").post(path, json={"work_text": "Bytt motorolja"})) == []
    # Nothing was saved by asking.
    with TestingSessionLocal() as db:
        assert db.query(DeviationDB).filter_by(work_order_id=uuid.UUID(order["id"])).count() == 0
        assert db.query(PartWithdrawalDB).filter_by(work_order_id=uuid.UUID(order["id"])).count() == 1


def test_a_transfer_solves_a_missed_transfer(shop):
    _, users, as_ = shop
    part = make_part(as_, stock=10)
    bil = van(as_, users)
    withdraw(as_, job(as_, users), part, 2)
    assert found(as_, "missed_transfer")
    ok(transfer(as_, part, default_location(as_), bil, 2), 201)
    assert found(as_, "missed_transfer") == []
