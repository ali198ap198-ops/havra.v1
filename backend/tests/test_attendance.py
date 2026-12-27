"""Clocking in and out, breaks, corrections, the payroll file and the work
report."""

import csv
import io

from datetime import datetime, timedelta, timezone

import pytest

from app.workshop.models import WorkDayDB
from test_billing import audit, detail, ok
from test_jobs import TestingSessionLocal, make_order
from test_locations import new_shop


BASE = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=10)
FROM_TO = {"from": (BASE - timedelta(days=2)).date().isoformat(), "to": (BASE + timedelta(days=2)).date().isoformat()}


@pytest.fixture
def shop(client):
    return new_shop(client)


def at(minutes):
    return (BASE + timedelta(minutes=minutes)).isoformat()


def clock(as_, action, minutes, who="tech"):
    return as_(who).post("/workshop/attendance/clock", json={"action": action, "at": at(minutes)})


def order_press(as_, order, button, minutes, who="tech"):
    return ok(as_(who).post(f"/workshop/work-orders/{order['id']}/{button}", json={"at": at(minutes)}))


def days(as_, who="office", **params):
    return ok(as_(who).get("/workshop/attendance/days", params={**FROM_TO, **params}))["days"]


def report(as_, who="admin", **params):
    return ok(as_(who).get("/workshop/attendance/report", params={**FROM_TO, **params}))


def body(start, stop, *breaks):
    return {"started_at": at(start), "ended_at": None if stop is None else at(stop),
            "breaks": [{"started_at": at(a), "ended_at": None if b is None else at(b)} for a, b in breaks],
            "reason": "Glömde stämpla"}


def test_a_day_with_a_break_pauses_the_job_and_goes_on_with_it(shop):
    _, users, as_ = shop
    order = make_order(as_, assigned_to=users["tech"])
    ok(clock(as_, "in", 0))
    order_press(as_, order, "start", 30)
    assert ok(clock(as_, "break", 120))["day"]["breaks"][0]["ended_at"] is None
    assert detail(as_, order)["work_order"]["status"] == "paused"
    ok(clock(as_, "break", 125))  # already on it
    ok(clock(as_, "resume", 150))
    assert detail(as_, order)["work_order"]["status"] == "in_progress"
    assert ok(clock(as_, "out", 480))["day"] is None

    # The break is on neither the attendance nor the job.
    [day] = days(as_)
    assert (day["present_seconds"], day["break_seconds"], day["job_seconds"]) == (450 * 60, 30 * 60, 420 * 60)
    assert day["flags"] == []
    job = detail(as_, order)
    assert job["work_order"]["status"] == "paused" and job["work_order"]["worked_seconds"] == 420 * 60


def test_presses_that_do_not_fit(shop):
    _, users, as_ = shop
    assert clock(as_, "out", 0).status_code == 409
    ok(clock(as_, "in", 60))
    first = ok(clock(as_, "in", 90))["day"]["id"]
    # Sent late, with an earlier time: never before the day began.
    ok(clock(as_, "out", 30))
    [day] = days(as_)
    assert day["id"] == first and day["present_seconds"] == 0
    assert clock(as_, "in", -60 * 24 * 40).status_code == 422


def test_a_job_started_on_a_break_ends_it_and_a_closed_job_is_not_started_again(shop):
    _, users, as_ = shop
    order = make_order(as_, assigned_to=users["tech"])
    ok(clock(as_, "in", 0))
    ok(clock(as_, "break", 60))
    order_press(as_, order, "start", 80)
    [day] = days(as_)
    assert datetime.fromisoformat(day["breaks"][0]["ended_at"]) == BASE + timedelta(minutes=80)

    ok(clock(as_, "break", 100))
    order_press(as_, order, "complete", 110)
    ok(clock(as_, "resume", 120))
    assert detail(as_, order)["work_order"]["status"] == "completed"
    assert ok(as_("tech").get("/workshop/attendance/me"))["day"]["breaks"][1]["ended_at"] is not None


def test_correction_keeps_the_clock_and_ends_a_forgotten_day(shop):
    tenant_id, users, as_ = shop
    ok(clock(as_, "in", -20 * 60))
    [day] = days(as_)
    assert day["flags"] == ["forgotten"] and day["present_seconds"] == 0
    path = f"/workshop/attendance/days/{day['id']}"

    ok(as_("tech").patch(path, json=body(-20 * 60, -12 * 60, (-16 * 60, -15 * 60))))
    [day] = days(as_)
    assert day["present_seconds"] == 7 * 3600 and day["adjusted_by"] == str(users["tech"])
    ok(as_("office").patch(path, json=body(-20 * 60, -11 * 60)))
    [day] = days(as_)
    assert day["clocked"]["ended_at"] is None and day["breaks"] == []
    assert day["flags"] == ["no_break"]
    assert len(audit(as_, "work_day.adjusted")) == 2

    for wrong in (body(-20 * 60, None), body(0, -5), body(0, 60 * 24), body(-40 * 60, -10 * 60),
                  body(0, 60, (50, 70)), body(0, 60, (10, 30), (20, 40)), body(0, 60, (10, None))):
        assert as_("office").patch(path, json=wrong).status_code == 409, wrong


def test_who_may_see_and_change_whose_time(shop):
    _, users, as_ = shop
    added = as_("office").post("/workshop/attendance/days", json={**body(0, 60), "user_id": str(users["tech"])})
    assert added.status_code == 201 and added.json()["added_by"] == str(users["office"])
    overlap = as_("tech").post("/workshop/attendance/days", json=body(30, 90))
    assert overlap.status_code == 409
    ok(clock(as_, "in", 0, who="office"))

    assert {day["user_id"] for day in days(as_)} == {str(users["tech"]), str(users["office"])}
    assert {day["user_id"] for day in days(as_, own=True)} == {str(users["office"])}
    assert {day["user_id"] for day in days(as_, "tech")} == {str(users["tech"])}
    other = next(day for day in days(as_) if day["user_id"] == str(users["office"]))
    assert as_("tech").patch(f"/workshop/attendance/days/{other['id']}", json=body(0, 30)).status_code == 403
    assert as_("tech").delete(f"/workshop/attendance/days/{other['id']}").status_code == 403
    assert as_("viewer").get("/workshop/attendance/me").status_code == 403
    assert as_("office").delete(f"/workshop/attendance/days/{added.json()['id']}").status_code == 204
    assert days(as_, "tech") == [] and len(audit(as_, "work_day.removed")) == 1


def test_another_company_sees_nothing(shop, client):
    _, users, as_ = shop
    ok(clock(as_, "in", 0))
    [day] = days(as_)
    _, others, as_other = new_shop(client)
    assert days(as_other) == []
    assert as_other("office").patch(f"/workshop/attendance/days/{day['id']}", json=body(0, 30)).status_code == 404
    assert as_other("office").delete(f"/workshop/attendance/days/{day['id']}").status_code == 404
    assert as_other("office").post("/workshop/attendance/days", json={
        **body(0, 30), "user_id": str(users["tech"])}).status_code == 404


def test_the_payroll_file(shop):
    _, users, as_ = shop
    ok(clock(as_, "in", 0))
    ok(clock(as_, "break", 60))
    ok(clock(as_, "resume", 90))
    ok(clock(as_, "out", 180))
    answer = as_("office").get("/workshop/attendance/days.csv", params=FROM_TO)
    [row] = csv.DictReader(io.StringIO(answer.content.decode("utf-8-sig")), delimiter=";")
    assert (row["Rast h"], row["Närvaro h"], row["På order h"], row["Övrig tid h"]) == ("0,5", "2,5", "0", "2,5")
    assert as_("office").get("/workshop/attendance/days.xlsx", params=FROM_TO).content[:2] == b"PK"
    assert as_("tech").get("/workshop/attendance/days.csv", params=FROM_TO).status_code == 403
    too_long = {"from": "2026-01-01", "to": "2026-12-01"}
    assert as_("office").get("/workshop/attendance/days", params=too_long).status_code == 422


def test_the_report_is_off_until_turned_on_and_shows_each_their_own(shop):
    _, users, as_ = shop
    order = make_order(as_, assigned_to=users["tech"])
    # Worked 30 minutes before clocking in, then 3 of 9 hours on the job.
    order_press(as_, order, "start", -30)
    ok(clock(as_, "in", 0))
    order_press(as_, order, "complete", 180)
    ok(clock(as_, "out", 540))
    assert report(as_) == {"enabled": False, "people": []}
    assert as_("office").put("/workshop/attendance/report", json={"enabled": True}).status_code == 403
    ok(as_("admin").put("/workshop/attendance/report", json={"enabled": True}))
    assert len(audit(as_, "staff_report.switched")) == 1

    everyone = report(as_)["people"]
    assert len(everyone) > 1
    row = next(each for each in everyone if each["user_id"] == str(users["tech"]))
    assert (row["present_seconds"], row["job_seconds"], row["unclocked_job_seconds"]) == (9 * 3600, 3 * 3600, 1800)
    assert row["job_share"] == pytest.approx(1 / 3) and row["follow_up"] is True
    assert (row["jobs_done"], float(row["billed_hours"]), row["done_seconds"]) == (1, 3.5, 210 * 60)
    # The technician reads the same figures, and only their own; so does the office.
    assert report(as_, "tech")["people"] == [row]
    assert [each["user_id"] for each in report(as_, "office")["people"]] == [str(users["office"])]


def test_one_open_day_per_person(shop):
    _, users, as_ = shop
    ok(clock(as_, "in", 0))
    with TestingSessionLocal() as db:
        assert db.query(WorkDayDB).filter(WorkDayDB.user_id == users["tech"]).count() == 1
