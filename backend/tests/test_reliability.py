"""What must hold whatever happens around an order: the invoice is what was
approved, a wrong invoice is corrected without losing it, forgotten clocks do
not become invoices, nothing waits for a person who is gone, customers and
machines are not entered twice, and many users at once do not stop the
server."""

import asyncio
import threading
import uuid

from datetime import timedelta
from decimal import Decimal

import pytest
from alembic import command
from sqlalchemy import select

from conftest import TestingSessionLocal, alembic_config, test_engine

from app.core.concurrency import ConcurrencyMiddleware
from app.core.config import settings
from app.workshop.common import now
from app.workshop.duplicates import name_key, org_key, registration_key
from app.workshop.models import InvoiceBasisDB, WorkDayDB

from test_billing import audit, detail, finished_job, ok, set_prices
from test_integration import read_csv, save
from test_jobs import make_customer, make_order, make_part, shift_clock
from test_locations import new_shop


@pytest.fixture
def shop(client):
    return new_shop(client)


def path(order, end=""):
    return f"/workshop/work-orders/{order['id']}{end}"


def approve(as_, order, **body):
    return as_("office").post(path(order, "/approve"), json=body)


def invoiced(as_, users, **fields):
    order = finished_job(as_, users, **fields)
    ok(approve(as_, order))
    ok(as_("office").post(path(order, "/invoiced")))
    return order


def correct(as_, order, reason="Fel antal timmar", already_sent=False, who="office"):
    return as_(who).post(path(order, "/correct-invoice"), json={"reason": reason, "already_sent": already_sent})


# -------------------------
# The approved price
# -------------------------

def test_new_prices_do_not_reach_an_approved_order(shop):
    _, users, as_ = shop
    disc = make_part(as_, stock=5, price="1000.00")
    order = finished_job(as_, users, part=disc, quantity=1)
    ok(approve(as_, order))
    approved = detail(as_, order)["basis"]
    assert approved["locked_at"]

    ok(set_prices(as_("office"), hourly_rate="1200"))
    ok(as_("admin").patch(f"/workshop/parts/{disc['id']}", json={"unit_price": "2000.00"}))
    customer = make_customer(as_)
    ok(as_("office").patch(f"/workshop/customers/{customer['id']}", json={"parts_discount_percent": "50"}))

    seen = detail(as_, order)
    assert seen["basis"]["total_amount"] == approved["total_amount"]
    assert Decimal(seen["lines"][0]["unit_price"]) == 1000
    ok(as_("office").post(path(order, "/invoiced")))
    assert detail(as_, order)["basis"]["total_amount"] == approved["total_amount"]


def test_a_new_cost_needs_a_new_approval_at_todays_prices(shop):
    _, users, as_ = shop
    disc = make_part(as_, stock=5, price="1000.00")
    order = finished_job(as_, users, part=disc, quantity=1)
    ok(approve(as_, order))
    ok(set_prices(as_("office"), hourly_rate="1200"))
    row = ok(as_("office").post(path(order, "/charges"), json={"kind": "callout", "quantity": 1}), 201)
    ok(as_("office").patch(path(order, f"/charges/{row['id']}"), json={"unit_price": "450"}))

    seen = detail(as_, order)
    assert seen["work_order"]["approved_at"] is None and seen["reviews"][0]["kind"] == "approval_withdrawn"
    assert seen["reviews"][0]["comment"]
    assert as_("office").post(path(order, "/invoiced")).status_code == 409
    assert Decimal(seen["hourly_rate"]) == 1200
    ok(approve(as_, order))
    ok(as_("office").post(path(order, "/invoiced")))
    assert Decimal(detail(as_, order)["basis"]["net_amount"]) == 1200 + 1000 + 450


def test_the_office_can_take_its_approval_back(shop):
    _, users, as_ = shop
    order = finished_job(as_, users)
    assert as_("office").post(path(order, "/withdraw-approval")).status_code == 409
    ok(approve(as_, order))
    ok(set_prices(as_("office"), hourly_rate="1200"))
    assert as_("tech").post(path(order, "/withdraw-approval")).status_code == 403
    assert ok(as_("office").post(path(order, "/withdraw-approval")))["approved_at"] is None
    assert Decimal(detail(as_, order)["hourly_rate"]) == 1200


def test_an_amount_that_changed_since_it_was_shown_is_not_approved(shop):
    _, users, as_ = shop
    order = finished_job(as_, users)
    shown = detail(as_, order)["basis"]["total_amount"]
    ok(set_prices(as_("office"), hourly_rate="1200"))
    refused = approve(as_, order, expected_total=shown)
    assert refused.status_code == 409 and "amount has changed" in refused.json()["detail"]
    ok(approve(as_, order, expected_total=detail(as_, order)["basis"]["total_amount"]))


# -------------------------
# Correcting an invoice
# -------------------------

def test_an_invoice_that_never_left_is_voided_and_made_again(shop):
    _, users, as_ = shop
    order = invoiced(as_, users)
    first = detail(as_, order)["basis"]
    assert as_("tech").post(path(order, "/correct-invoice"),
                            json={"reason": "x", "already_sent": False}).status_code == 403
    assert correct(as_, order, reason="  ").status_code == 422

    again = ok(correct(as_, order))
    assert (again["status"], again["approved_at"], again["invoiced_at"]) == ("completed", None, None)
    seen = detail(as_, order)
    assert [(each["kind"], each["version"]) for each in seen["invoices"]] == [("invoice", 1), ("void", 2)]
    assert Decimal(seen["invoices"][0]["total_amount"]) == -Decimal(seen["invoices"][1]["total_amount"])
    assert (seen["reviews"][0]["kind"], seen["reviews"][0]["comment"]) == ("invoice_corrected", "Fel antal timmar")
    assert audit(as_, "work_order.invoice_corrected")[0]["details"]["kind"] == "void"
    assert seen["basis"]["frozen"] is False
    assert correct(as_, order).status_code == 409

    ok(as_("office").patch(path(order), json={"billed_hours": "2"}))
    ok(approve(as_, order))
    ok(as_("office").post(path(order, "/invoiced")))
    seen = detail(as_, order)
    assert Decimal(seen["basis"]["net_amount"]) == 2 * Decimal(first["net_amount"])
    assert [each["kind"] for each in seen["invoices"]] == ["invoice", "void", "invoice"]
    for version in (None, 1, 2, 3):
        pdf = as_("office").get(path(order, "/invoice-basis.pdf"), params={} if version is None else {"version": version})
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert as_("office").get(path(order, "/invoice-basis.pdf"), params={"version": 9}).status_code == 404


def test_the_stored_invoices_cannot_be_changed_or_taken_back_twice(shop):
    _, users, as_ = shop
    order = invoiced(as_, users)
    ok(correct(as_, order))
    with test_engine.connect() as connection, connection.begin() as transaction:
        original = connection.scalar(select(InvoiceBasisDB.id).where(InvoiceBasisDB.version == 1))
        with pytest.raises(Exception, match="uq_invoice_bases_corrects"):
            row = dict(connection.execute(select(InvoiceBasisDB.__table__).where(
                InvoiceBasisDB.version == 2)).mappings().one())
            connection.execute(InvoiceBasisDB.__table__.insert().values(
                {**row, "id": uuid.uuid4(), "version": 5, "corrects_id": original}))
        transaction.rollback()


def test_an_exported_invoice_is_credited_in_the_erp_and_the_new_one_follows(shop):
    _, users, as_ = shop
    customer = make_customer(as_)
    ok(as_("office").patch(f"/workshop/customers/{customer['id']}", json={"customer_number": "K100"}))
    ok(save(as_, start="2000-01-01"))
    order = invoiced(as_, users)
    ok(as_("office").post("/workshop/integration/export/invoices"), 201)

    # Exported, whatever the office answers.
    ok(correct(as_, order, already_sent=False))
    assert [each["kind"] for each in detail(as_, order)["invoices"]] == ["invoice", "credit"]
    [pending] = ok(as_("office").get("/workshop/integration/invoices/pending"))["orders"]
    assert pending["kind"] == "credit"
    ok(as_("office").patch(path(order), json={"billed_hours": "2"}))
    ok(approve(as_, order))
    ok(as_("office").post(path(order, "/invoiced")))

    run = ok(as_("office").post("/workshop/integration/export/invoices"), 201)
    assert run["order_numbers"] == [f"{order['order_number']} (kredit)", order["order_number"]]
    rows = read_csv(as_("office").get(f"/workshop/integration/runs/{run['id']}/file").content)
    assert [(row["Fakturatyp"], row["Antal"], row["Belopp"]) for row in rows] == [
        ("Kredit", "-1", "-895,00"), ("Faktura", "2", "1790,00")]
    again = ok(as_("office").post(f"/workshop/integration/runs/{run['id']}/repeat"), 201)
    assert again["order_numbers"] == run["order_numbers"]
    assert as_("office").post("/workshop/integration/export/invoices").status_code == 409


def test_a_voided_invoice_never_reaches_the_erp_but_a_sent_one_is_credited(shop):
    _, users, as_ = shop
    customer = make_customer(as_)
    ok(as_("office").patch(f"/workshop/customers/{customer['id']}", json={"customer_number": "K100"}))
    ok(save(as_, start="2000-01-01"))
    order = invoiced(as_, users)
    ok(correct(as_, order))
    assert ok(as_("office").get("/workshop/integration/invoices/pending"))["orders"] == []
    ok(approve(as_, order))
    ok(as_("office").post(path(order, "/invoiced")))
    ok(correct(as_, order, already_sent=True))
    assert [each["kind"] for each in detail(as_, order)["invoices"]] == ["invoice", "void", "invoice", "credit"]
    # The ERP never had the invoice, so it gets no credit of it either.
    assert ok(as_("office").get("/workshop/integration/invoices/pending"))["orders"] == []


def test_an_order_without_a_customer_is_not_invoiced(shop):
    _, users, as_ = shop
    order = make_order(as_, assigned_to=users["tech"])
    ok(as_("tech").post(path(order, "/start")))
    shift_clock(order["id"], 3600)
    ok(as_("tech").post(path(order, "/complete"), json={}))
    ok(approve(as_, order))
    refused = as_("office").post(path(order, "/invoiced"))
    assert refused.status_code == 409 and "needs a customer" in refused.json()["detail"]
    # The customer can still be chosen when the work is done.
    ok(as_("office").patch(path(order), json={"customer_id": make_customer(as_)["id"]}))
    ok(approve(as_, order))
    ok(as_("office").post(path(order, "/invoiced")))


def test_the_migration_keeps_invoices_and_refuses_to_drop_corrections(shop):
    _, users, as_ = shop
    order, kept = invoiced(as_, users), finished_job(as_, users)
    ok(approve(as_, kept))
    before = detail(as_, order)["basis"]
    with test_engine.connect() as connection:
        config = alembic_config(connection)
        command.downgrade(config, "f1b7d3e9a5c2")
        command.upgrade(config, "head")
        connection.commit()
    assert detail(as_, order)["basis"] == before
    # Approved before the prices were locked: approved once more.
    seen = detail(as_, kept)
    assert seen["work_order"]["approved_at"] is None and seen["reviews"][0]["kind"] == "approval_withdrawn"
    ok(correct(as_, order))
    with test_engine.connect() as connection:
        with pytest.raises(RuntimeError, match="correct"):
            command.downgrade(alembic_config(connection), "f1b7d3e9a5c2")
        connection.rollback()


# -------------------------
# Clocks
# -------------------------

def test_a_clock_forgotten_for_days_stops_the_approval(shop):
    _, users, as_ = shop
    order = finished_job(as_, users, hours_seconds=3 * 24 * 3600)
    [stop] = [each for each in ok(as_("office").get(path(order, "/billing-check")))["warnings"]
              if each["code"] == "long_session"]
    assert stop["level"] == "stop" and "72,0 h" in stop["text"] and stop["text"].endswith(".")
    assert approve(as_, order).status_code == 409
    assert "24 hours" in approve(as_, order, confirmed=True).json()["detail"]
    ok(as_("office").patch(path(order), json={"billed_hours": "3"}))
    ok(approve(as_, order))


def test_a_long_day_is_confirmed_and_the_confirmation_kept(shop):
    _, users, as_ = shop
    order = finished_job(as_, users, hours_seconds=13 * 3600)
    assert "Confirm" in approve(as_, order).json()["detail"]
    ok(approve(as_, order, confirmed=True))
    assert detail(as_, order)["reviews"][0]["comment"].startswith("Kontrollerat: ")
    assert audit(as_, "work_order.approved")[0]["details"]["confirmed"]


def test_a_job_without_time_is_billed_for_no_time_and_says_so(shop):
    _, users, as_ = shop
    order = make_order(as_, assigned_to=users["tech"], customer_id=make_customer(as_)["id"])
    ok(as_("tech").post(path(order, "/complete"), json={"work_text": "Klart."}))
    seen = detail(as_, order)
    assert Decimal(seen["work_order"]["billed_hours"]) == 0 and Decimal(seen["basis"]["net_amount"]) == 0
    assert "no_time" in [each["code"] for each in ok(as_("office").get(path(order, "/billing-check")))["warnings"]]
    assert approve(as_, order).status_code == 409
    ok(approve(as_, order, confirmed=True))


def test_the_clock_stops_when_the_job_goes_to_someone_else(shop):
    _, users, as_ = shop
    order = make_order(as_, assigned_to=users["tech"])
    ok(as_("tech").post(path(order, "/start")))
    shift_clock(order["id"], 3600)
    ok(as_("office").patch(path(order), json={"assigned_to": str(users["admin"])}))
    seen = detail(as_, order)
    assert seen["work_order"]["status"] == "paused" and seen["work_order"]["timer_started_at"] is None
    [session] = seen["sessions"]
    assert session["user_id"] == str(users["tech"]) and session["ended_at"]
    assert audit(as_, "work_order.clock_stopped")[0]["details"]["of_user_id"] == str(users["tech"])
    # Free to start another job, and the new one starts a session of their own.
    other = make_order(as_, assigned_to=users["tech"])
    ok(as_("tech").post(path(other, "/start")))
    ok(as_("admin").post(path(order, "/start")))
    assert {each["user_id"] for each in detail(as_, order)["sessions"]} == {str(users["tech"]), str(users["admin"])}


def test_a_pause_pressed_offline_before_the_reassignment_counts(shop):
    _, users, as_ = shop
    order = make_order(as_, assigned_to=users["tech"])
    ok(as_("tech").post(path(order, "/start")))
    shift_clock(order["id"], 3600)
    ok(as_("office").patch(path(order), json={"assigned_to": str(users["admin"])}))
    pressed = now() - timedelta(minutes=30)
    ok(as_("tech").post(path(order, "/pause"), json={"at": pressed.isoformat()}))
    assert detail(as_, order)["work_order"]["worked_seconds"] in range(1795, 1806)


def test_the_office_can_stop_a_forgotten_clock(shop):
    _, users, as_ = shop
    order = make_order(as_, assigned_to=users["tech"])
    ok(as_("tech").post(path(order, "/start")))
    assert ok(as_("office").post(path(order, "/pause")))["status"] == "paused"


# -------------------------
# A person who leaves
# -------------------------

def test_a_closed_account_leaves_no_clock_and_no_jobs(shop):
    _, users, as_ = shop
    running, planned = (make_order(as_, assigned_to=users["tech"]) for _ in range(2))
    done = finished_job(as_, users)
    ok(as_("tech").post(path(running, "/start")))
    ok(as_("tech").post("/workshop/attendance/clock", json={"action": "in"}))
    ok(as_("admin").patch(f"/users/{users['tech']}/status", json={"is_active": False}))

    seen = detail(as_, running)["work_order"]
    assert (seen["status"], seen["assigned_to"], seen["timer_started_at"]) == ("paused", None, None)
    assert detail(as_, planned)["work_order"]["assigned_to"] is None
    assert detail(as_, done)["work_order"]["assigned_to"] == str(users["tech"])
    assert len(audit(as_, "work_order.released")) == 2
    people = {each["id"]: each["is_active"] for each in as_("office").get("/workshop/users").json()}
    assert people[str(users["tech"])] is False
    with TestingSessionLocal() as db:
        assert db.scalars(select(WorkDayDB).where(WorkDayDB.ended_at.is_(None))).all() == []


def test_a_role_that_does_no_jobs_releases_them(shop):
    _, users, as_ = shop
    order = make_order(as_, assigned_to=users["tech"])
    ok(as_("admin").patch(f"/users/{users['tech']}/role", json={"role": "warehouse"}))
    assert detail(as_, order)["work_order"]["assigned_to"] == str(users["tech"])
    ok(as_("admin").patch(f"/users/{users['tech']}/role", json={"role": "viewer"}))
    assert detail(as_, order)["work_order"]["assigned_to"] is None


# -------------------------
# Orders, dates
# -------------------------

def test_an_order_says_something_and_can_have_a_customer_without_a_machine(shop, client):
    _, _, as_ = shop
    office = as_("office")
    assert office.post("/workshop/work-orders", json={"description": "  "}).status_code == 422
    customer = make_customer(as_)
    order = ok(as_("office").post("/workshop/work-orders", json={"customer_id": customer["id"]}), 201)
    assert detail(as_, order)["customer"]["id"] == customer["id"]
    _, _, theirs = new_shop(client)
    assert theirs("office").post("/workshop/work-orders", json={"customer_id": customer["id"]}).status_code == 404


@pytest.mark.parametrize("day", ["0002-01-05", "0202-01-05", "1999-12-31", "20260-01-01"])
def test_a_year_that_is_still_being_typed_is_not_saved(shop, day):
    _, _, as_ = shop
    order = make_order(as_, planned_date="2026-12-15")
    assert as_("office").patch(path(order), json={"planned_date": day}).status_code == 422
    assert detail(as_, order)["work_order"]["planned_date"] == "2026-12-15"


# -------------------------
# The same customer twice
# -------------------------

def test_ways_of_writing_the_same_number_and_name():
    assert org_key("556677-8899") == org_key("16556677-8899") == org_key("SE556677889901") == "5566778899"
    assert org_key("  ") is None and org_key("saknas") is None
    assert name_key("Ekholms  Åkeri AB") == name_key("EKHOLMS ÅKERI") != name_key("Ekholms Bygg AB")
    assert name_key("AB") == "ab"
    assert registration_key("abc 123") == registration_key("ABC-123") == "ABC123"
    assert registration_key("saknas") is None


def customer(as_, name, org=None, **fields):
    return as_("office").post("/workshop/customers", json={"name": name, "org_number": org, **fields})


def test_real_duplicates_are_refused_and_lookalikes_asked_about(shop):
    _, _, as_ = shop
    ok(customer(as_, "Ekholms Åkeri AB", "556677-8899"), 201)
    refused = customer(as_, "ekholms åkeri", "5566778899", allow_similar=True)
    assert refused.status_code == 409 and "already exists: Ekholms Åkeri AB (org.nr 556677-8899)" in refused.json()["detail"]
    # The same name is another company when the organisation numbers differ.
    ok(customer(as_, "Ekholms Åkeri AB", "556000-0001"), 201)
    # Without a number nobody knows.
    asked = customer(as_, "Ekholms Åkeri AB")
    assert asked.status_code == 409 and "may already be" in asked.json()["detail"]
    ok(customer(as_, "Ekholms Åkeri AB", allow_similar=True), 201)
    # One company, two accounts in the ERP.
    ok(customer(as_, "Bygg AB", "556111-1111", customer_number="1"), 201)
    assert customer(as_, "Bygg AB", "556111-1111", customer_number="2").status_code == 409
    ok(customer(as_, "Bygg AB", "556111-1111", customer_number="2", allow_similar=True), 201)


def test_customers_that_were_alike_before_can_still_be_changed(shop):
    _, _, as_ = shop
    ok(customer(as_, "Bygg AB"), 201)
    twin = ok(customer(as_, "Bygg AB", allow_similar=True), 201)
    url = f"/workshop/customers/{twin['id']}"
    ok(as_("office").patch(url, json={"phone": "070-1", "name": "Bygg AB"}))
    ok(customer(as_, "Mark AB", "556222-2222"), 201)
    assert as_("office").patch(url, json={"name": "Mark", "org_number": "5562222222"}).status_code == 409


def test_two_people_adding_the_same_customer_at_once_get_one(shop):
    tenant_id, _, _ = shop
    from app.workshop import schemas
    from app.workshop.registry_service import registry_service
    results = []

    def add():
        with TestingSessionLocal() as db:
            try:
                registry_service.create_customer(db, tenant_id, schemas.CustomerCreate(
                    name="Samtidig AB", org_number="556333-3333"))
                results.append("saved")
            except Exception as error:
                db.rollback()
                results.append(error.status_code)

    threads = [threading.Thread(target=add) for _ in range(5)]
    [each.start() for each in threads]
    [each.join() for each in threads]
    assert sorted(results, key=str) == [409, 409, 409, 409, "saved"]


def test_a_registration_number_belongs_to_one_active_machine(shop):
    _, _, as_ = shop
    owner = make_customer(as_)["id"]

    def machine(number, plate):
        return as_("office").post("/workshop/machines", json={
            "machine_number": number, "model": "L60H", "customer_id": owner, "registration_number": plate})

    first = ok(machine("MK-1", "ABC 123"), 201)
    refused = machine("MK-2", "abc-123")
    assert refused.status_code == 409 and "MK-1 L60H" in refused.json()["detail"]
    ok(machine("MK-3", "saknas"), 201)
    second = ok(machine("MK-4", "saknas"), 201)
    assert as_("office").patch(f"/workshop/machines/{second['id']}",
                               json={"registration_number": "ABC123"}).status_code == 409
    ok(as_("office").post(f"/workshop/machines/{first['id']}/archive"))
    ok(as_("office").patch(f"/workshop/machines/{second['id']}", json={"registration_number": "ABC123"}))
    assert as_("office").post(f"/workshop/machines/{first['id']}/restore").status_code == 409


# -------------------------
# Many at once
# -------------------------

def test_requests_wait_in_line_instead_of_for_a_connection():
    most, running = 0, 0

    async def app(scope, receive, send):
        nonlocal most, running
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.01)
        running -= 1
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def call(limited, url="/workshop/parts", method="GET"):
        sent = []

        async def send(message):
            sent.append(message)
        await limited({"type": "http", "method": method, "path": url, "headers": []}, None, send)
        return sent[0]["status"]

    async def crowd():
        limited = ConcurrencyMiddleware(app, slots=3, model_slots=1, max_wait=5)
        answers = await asyncio.gather(*[call(limited) for _ in range(60)])
        assert answers == [200] * 60 and most == 3
        # The model has a line of its own, and health checks have none.
        await limited.model_slots.acquire()
        limited.max_wait = 0.01
        assert await call(limited, "/workshop/assistant/ask", "POST") == 503
        assert await call(limited) == 200
        for _ in range(3):
            await limited.slots.acquire()
        assert await call(limited) == 503 and await call(limited, "/health") == 200

    asyncio.run(crowd())


def test_there_are_fewer_slots_than_connections():
    from app.database import engine
    assert settings.request_slots + settings.AI_MAX_CONCURRENT < engine.pool.size()
    assert engine.pool._max_overflow == 0
