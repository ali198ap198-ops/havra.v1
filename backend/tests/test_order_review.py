"""The office's review: submit, send back with what is missing, approve;
and the suppliers' invoices the office waits for."""

import uuid

from datetime import timedelta

import pytest
from alembic import command

from conftest import TestingSessionLocal, alembic_config, test_engine

from app.workshop.common import now
from app.workshop.models import WorkOrderInvoiceHoldDB

from test_billing import audit, detail, finished_job, ok
from test_jobs import make_machine, make_order, shop  # noqa: F401
from test_workshop_wishes import new_shop


@pytest.fixture
def wide(client):
    """A company with office and warehouse as well."""
    return new_shop(client)


def path(order, end=""):
    return f"/workshop/work-orders/{order['id']}{end}"


def test_submit_send_back_correct_and_approve(wide):
    _, users, as_ = wide
    order = finished_job(as_, users)
    assert as_("office").post(path(order, "/return"), json={"comment": "  "}).status_code == 422
    returned = ok(as_("office").post(path(order, "/return"), json={"comment": "Foto på typskylten saknas."}))
    assert (returned["status"], returned["return_comment"]) == ("paused", "Foto på typskylten saknas.")
    assert returned["returned_by"] == str(users["office"]) and returned["completed_at"] is None

    # It is the technician's again, and says why while they work on it.
    ok(as_("tech").post(path(order, "/start")))
    assert detail(as_, order)["work_order"]["return_comment"] == "Foto på typskylten saknas."
    again = ok(as_("tech").post(path(order, "/complete"), json={}))
    assert (again["status"], again["return_comment"], again["returned_at"]) == ("completed", None, None)

    approved = ok(as_("office").post(path(order, "/approve")))
    assert approved["approved_at"] and approved["approved_by"] == str(users["office"])
    assert as_("office").post(path(order, "/approve")).status_code == 409
    history = detail(as_, order)["reviews"]
    assert [(each["kind"], each["comment"]) for each in history] == [
        ("approved", None), ("submitted", None), ("returned", "Foto på typskylten saknas."), ("submitted", None)]
    assert audit(as_, "work_order.returned")[0]["details"]["comment"] == "Foto på typskylten saknas."
    assert ok(as_("office").post(path(order, "/invoiced")))["status"] == "invoiced"
    assert as_("office").post(path(order, "/return"), json={"comment": "För sent"}).status_code == 409


def test_what_the_technician_changes_after_the_approval_is_reviewed_again(wide):
    _, users, as_ = wide
    order = finished_job(as_, users)
    ok(as_("office").post(path(order, "/approve")))
    # The office's own changes too: what is invoiced is what was approved.
    ok(as_("office").patch(path(order), json={"billed_hours": "2", "work_text": "Justerat bromsarna och provkört."}))
    assert detail(as_, order)["work_order"]["approved_at"] is None
    ok(as_("office").post(path(order, "/approve")))

    ok(as_("tech").patch(path(order), json={"work_text": "Justerat bromsarna, provkört och rengjort."}))
    seen = detail(as_, order)
    assert seen["work_order"]["approved_at"] is None and seen["reviews"][0]["kind"] == "approval_withdrawn"
    assert as_("office").post(path(order, "/invoiced")).status_code == 409

    ok(as_("office").post(path(order, "/approve")))
    session = seen["sessions"][0]
    correct = {"started_at": session["started_at"], "ended_at": session["ended_at"]}
    url = path(order, f"/sessions/{session['id']}")
    assert as_("tech").patch(url, json=correct).status_code == 422
    # Without a change there is nothing to review.
    ok(as_("tech").patch(url, json={**correct, "reason": "Fel tid"}))
    assert detail(as_, order)["work_order"]["approved_at"]
    earlier = (now() - timedelta(hours=3)).isoformat()
    ok(as_("tech").patch(url, json={**correct, "started_at": earlier, "reason": "Glömde starta klockan"}))
    seen = detail(as_, order)
    assert seen["work_order"]["approved_at"] is None
    assert seen["sessions"][0]["adjust_reason"] == "Glömde starta klockan"
    assert audit(as_, "work_order.session_adjusted")[0]["details"]["reason"] == "Glömde starta klockan"


def test_only_the_office_reviews_and_only_its_own_company(wide, client):
    _, users, as_ = wide
    order = finished_job(as_, users)
    for who in ("tech", "lager"):
        assert as_(who).post(path(order, "/approve")).status_code == 403
        assert as_(who).post(path(order, "/return"), json={"comment": "x"}).status_code == 403
    _, _, theirs = new_shop(client)
    assert theirs("office").post(path(order, "/approve")).status_code == 404
    assert theirs("office").post(path(order, "/return"), json={"comment": "x"}).status_code == 404
    open_order = make_order(as_)
    assert as_("office").post(path(open_order, "/approve")).status_code == 409


def test_the_list_of_suppliers_invoices_that_have_not_come(wide, client):
    _, users, as_ = wide
    _, machine = make_machine(as_)
    order = make_order(as_, machine_id=machine["id"], assigned_to=users["tech"])
    ok(as_("tech").post(path(order, "/invoice-holds"), json={"supplier": "AC-firman"}), 201)
    ok(as_("office").post(path(order, "/invoice-holds"), json={
        "supplier": "Lackeraren", "expected_amount": "2400", "expected_date": "2026-01-15",
        "responsible_id": str(users["office"])}), 201)
    late, other = ok(as_("office").get("/workshop/work-orders/invoice-holds"))
    assert (late["supplier"], late["expected_amount"], late["overdue"]) == ("Lackeraren", "2400.00", True)
    assert late["responsible_id"] == str(users["office"]) and late["customer_name"]
    assert (other["supplier"], other["overdue"], other["order_number"]) == ("AC-firman", False, order["order_number"])

    with TestingSessionLocal() as db:
        db.get(WorkOrderInvoiceHoldDB, uuid.UUID(other["id"])).created_at = now() - timedelta(days=12)
        db.commit()
    url = path(order, f"/invoice-holds/{other['id']}")
    ok(as_("office").patch(url, json={"expected_amount": "900", "expected_date": "2099-01-01"}))
    other = next(row for row in ok(as_("office").get("/workshop/work-orders/invoice-holds")) if row["id"] == other["id"])
    assert (other["age_days"], other["expected_amount"], other["note"]) == (12, "900.00", None)
    assert audit(as_, "work_order.hold_changed")[0]["details"]["to"]["expected_amount"] == "900.00"
    assert as_("office").patch(url, json={"responsible_id": str(uuid.uuid4())}).status_code == 404

    _, _, theirs = new_shop(client)
    assert ok(theirs("office").get("/workshop/work-orders/invoice-holds")) == []
    assert theirs("office").patch(url, json={"note": "x"}).status_code == 404
    ok(as_("office").post(f"{url}/release", json={}))
    assert len(ok(as_("office").get("/workshop/work-orders/invoice-holds"))) == 1
    assert as_("office").patch(url, json={"note": "x"}).status_code == 409


def test_the_migration_refuses_to_drop_the_history(wide):
    _, users, as_ = wide
    finished_job(as_, users)
    with test_engine.connect() as connection:
        config = alembic_config(connection)
        with pytest.raises(RuntimeError, match="reviews of work orders"):
            command.downgrade(config, "d2f6b8a4c1e7")
        connection.rollback()
        command.upgrade(config, "head")
