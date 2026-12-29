"""Correcting when a work session started and stopped, until the invoice."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from alembic import command
from sqlalchemy import text

from conftest import alembic_config, test_engine
from test_billing import audit, detail, ok
from test_jobs import TestingSessionLocal, make_customer, make_order
from test_locations import new_shop

from app.workshop.models import WorkSessionDB

BASE = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=10)


@pytest.fixture
def shop(client):
    return new_shop(client)


def at(minutes):
    return (BASE + timedelta(minutes=minutes)).isoformat()


def press(as_, order, button, minutes, who="tech"):
    return ok(as_(who).post(f"/workshop/work-orders/{order['id']}/{button}", json={"at": at(minutes)}))


def adjust(as_, order, start, stop, who="tech", index=0, **more):
    session = detail(as_, order)["sessions"][index]
    return as_(who).patch(f"/workshop/work-orders/{order['id']}/sessions/{session['id']}", json={
        "started_at": at(start), "ended_at": None if stop is None else at(stop),
        "reason": "Glömde stämpla", **more})


def spans(as_, order):
    """Start and stop of each session, in minutes after BASE."""
    def minutes(value):
        return None if value is None else int((datetime.fromisoformat(value) - BASE).total_seconds() // 60)
    return [(minutes(s["started_at"]), minutes(s["ended_at"])) for s in detail(as_, order)["sessions"]]


def job_with_call(as_, users):
    """A job 0–60, a call 60–90, the job again 90–120; both finished. The
    call is a plain order, since phone calls cannot be started in the past."""
    main = make_order(as_, assigned_to=users["tech"], customer_id=make_customer(as_)["id"])
    call = make_order(as_, assigned_to=users["tech"])
    press(as_, main, "start", 0)
    press(as_, call, "start", 60)
    press(as_, call, "complete", 90)
    press(as_, main, "start", 90)
    press(as_, main, "complete", 120)
    return main, call


def test_a_finished_call_and_the_job_are_corrected_together(shop):
    _, users, as_ = shop
    main, call = job_with_call(as_, users)

    refused = adjust(as_, call, 60, 100)
    assert refused.status_code == 409 and refused.json()["detail"].startswith(
        f"The time runs into the work on order {main['order_number']}, ")
    assert spans(as_, call) == [(60, 90)]

    changed = ok(adjust(as_, call, 45, 100, move_others=True))
    assert (changed["status"], Decimal(changed["billed_hours"])) == ("completed", Decimal("1"))
    assert spans(as_, call) == [(45, 100)] and spans(as_, main) == [(0, 45), (100, 120)]
    assert Decimal(detail(as_, main)["work_order"]["billed_hours"]) == Decimal("1.25")

    # The office sees what the clock said and who changed it.
    session = detail(as_, call)["sessions"][0]
    assert datetime.fromisoformat(session["original_ended_at"]) == BASE + timedelta(minutes=90)
    assert session["adjusted_by"] == str(users["tech"])
    assert len(audit(as_, "work_order.session_adjusted")) == 3

    # A second change keeps the clock's own times.
    ok(adjust(as_, call, 50, 80))
    session = detail(as_, call)["sessions"][0]
    assert datetime.fromisoformat(session["original_started_at"]) == BASE + timedelta(minutes=60)


def test_what_cannot_give_way_is_refused(shop):
    _, users, as_ = shop
    main, call = job_with_call(as_, users)
    over = adjust(as_, call, 60, 130, move_others=True)
    assert over.status_code == 409 and "over all of the work" in over.json()["detail"]
    inside = adjust(as_, call, 10, 20, move_others=True)
    assert inside.status_code == 409 and "inside the work" in inside.json()["detail"]
    assert spans(as_, main) == [(0, 60), (90, 120)] and spans(as_, call) == [(60, 90)]


@pytest.mark.parametrize("start, stop, message", [
    (90, 60, "must stop after"), (60, 60, "must stop after"), (60, 6000, "in the future"),
    (-1500, 90, "at most 24 hours"), (60, None, "Give when"),
])
def test_impossible_times_are_refused(shop, start, stop, message):
    _, users, as_ = shop
    _, call = job_with_call(as_, users)
    refused = adjust(as_, call, start, stop)
    assert refused.status_code == 409 and message in refused.json()["detail"]


def test_technicians_correct_their_own_and_the_office_anyones(shop):
    _, users, as_ = shop
    _, call = job_with_call(as_, users)
    assert adjust(as_, call, 60, 80, who="viewer").status_code == 403
    assert adjust(as_, call, 60, 80, who="lager").status_code == 403
    ok(adjust(as_, call, 60, 80, who="office"))

    theirs = make_order(as_)
    press(as_, theirs, "start", 200, who="admin")
    press(as_, theirs, "complete", 260, who="admin")
    assert adjust(as_, theirs, 200, 230).status_code == 403


def test_nothing_changes_after_the_invoice(shop):
    _, users, as_ = shop
    main, call = job_with_call(as_, users)
    ok(as_("office").post(f"/workshop/work-orders/{main['id']}/approve"))
    ok(as_("office").post(f"/workshop/work-orders/{main['id']}/invoiced"))
    assert adjust(as_, main, 0, 50).status_code == 409
    refused = adjust(as_, call, 60, 100, move_others=True)
    assert refused.status_code == 409 and "is invoiced" in refused.json()["detail"]
    ok(adjust(as_, call, 60, 80))


def test_the_offices_own_hours_are_kept(shop):
    _, users, as_ = shop
    _, call = job_with_call(as_, users)
    ok(as_("office").patch(f"/workshop/work-orders/{call['id']}", json={"billed_hours": "3"}))
    assert Decimal(ok(adjust(as_, call, 60, 75))["billed_hours"]) == 3


def test_a_running_clock_gets_a_new_start_only(shop):
    _, users, as_ = shop
    order = make_order(as_, assigned_to=users["tech"])
    press(as_, order, "start", 60)
    assert adjust(as_, order, 30, 90).status_code == 409
    ok(adjust(as_, order, 30, None))
    assert detail(as_, order)["work_order"]["status"] == "in_progress"
    press(as_, order, "pause", 90)
    ok(adjust(as_, order, 30, 80))
    session = detail(as_, order)["sessions"][0]
    assert datetime.fromisoformat(session["original_ended_at"]) == BASE + timedelta(minutes=90)


def test_a_support_call_moves_to_and_from_invoicing(shop):
    _, users, as_ = shop
    call = ok(as_("tech").post("/workshop/phone-calls", json={}), 201)
    assert ok(as_("tech").post(f"/workshop/work-orders/{call['id']}/complete", json={}))["status"] == "no_charge"
    longer = ok(adjust(as_, call, 0, 40))
    assert (longer["status"], Decimal(longer["billed_hours"])) == ("completed", Decimal("0.75"))
    shorter = ok(adjust(as_, call, 0, 5))
    assert (shorter["status"], Decimal(shorter["billed_hours"])) == ("no_charge", Decimal("0"))


def test_another_company_finds_no_session(client, shop):
    _, users, as_ = shop
    _, call = job_with_call(as_, users)
    session = detail(as_, call)["sessions"][0]
    _, _, theirs = new_shop(client)
    body = {"started_at": at(60), "ended_at": at(70), "reason": "Glömde stämpla"}
    path = f"/workshop/work-orders/{call['id']}/sessions/{session['id']}"
    assert theirs("admin").patch(path, json=body).status_code == 404
    assert as_("tech").patch(f"/workshop/work-orders/{call['id']}/sessions/{call['id']}", json=body).status_code == 404


def test_the_migration_keeps_corrected_times_both_ways(shop):
    _, users, as_ = shop
    _, call = job_with_call(as_, users)
    ok(adjust(as_, call, 60, 80))
    with test_engine.connect() as connection:
        config = alembic_config(connection)
        connection.execute(text("DELETE FROM work_order_reviews"))
        command.downgrade(config, "a9d4f7c2e6b8")
        command.upgrade(config, "head")
        connection.commit()
    assert spans(as_, call) == [(60, 80)]
    with TestingSessionLocal() as db:
        assert all(session.adjusted_at is None for session in db.query(WorkSessionDB))
