"""What the coming jobs will need, and the assistant's suggestions from it:
planned against expected, whether a part is free, and what to do next."""

import uuid

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from conftest import TestingSessionLocal

from app.core.config import settings
from app.workshop.foresight import topics
from app.workshop.models import PartWithdrawalDB

from test_availability import plan
from test_billing import ok
from test_jobs import make_machine, make_part
from test_locations import add_location, new_shop
from test_price_access import money_in
from test_workshop_wishes import day, finish, job, withdraw


@pytest.fixture(autouse=True)
def rules_mode(monkeypatch):
    """No language model: everything here works without one."""
    monkeypatch.setattr(settings, "AI_PROVIDER", "none")


@pytest.fixture
def shop(client):
    return new_shop(client)


def part(as_, name, stock=5, **fields):
    made = make_part(as_, stock=stock)
    return ok(as_("admin").patch(f"/workshop/parts/{made['id']}", json={"name": name, **fields}))


def done(as_, users, machine, text, *used):
    order = job(as_, users, machine, description=text)
    for item, quantity in used:
        withdraw(as_, order, item, quantity)
    finish(as_, order)
    return order


def needs(as_, item, who="tech"):
    return next((each for each in ok(as_(who).get("/assistant/needs")) if each["part_id"] == item["id"]), None)


def suggested(as_, who, kind):
    found = ok(as_(who).get("/assistant/briefing"))["suggestions"]
    return [each for each in found if each["key"].startswith(f"{kind}:")]


def ask(as_, question, who="tech"):
    return ok(as_(who).post("/assistant/ask", json={"question": question}))


def test_words_with_different_endings_are_the_same_topic():
    assert topics("Gnissel från bromsar fram") & topics("Bromsarna gnisslar")
    assert not topics("Kontrollera maskinen") and not topics(None)
    assert not topics("Läckage hydraulik") & topics("Byt bromsskiva")


def test_a_job_like_earlier_ones_is_expected_to_need_the_same_parts(shop):
    _, users, as_ = shop
    _, machine = make_machine(as_)
    pads, once = part(as_, "Bromsbelägg"), part(as_, "Skruv")
    done(as_, users, machine, "Gnissel från bromsar", (pads, 1))
    order = job(as_, users, machine, description="Bromsarna gnisslar", planned_date=day(1))
    # One earlier job says too little.
    assert needs(as_, pads) is None
    last = done(as_, users, machine, "Bromsar tar dåligt", (pads, 2), (once, 1))

    seen = needs(as_, pads)
    assert (seen["reserved"], seen["expected"]) == (0, 2)
    line = seen["lines"][0]
    assert (line["order_number"], line["kind"], line["planned_date"]) == (order["order_number"], "expected", day(1))
    assert last["order_number"] in line["reason"]
    # Used once in two jobs, and a job about something else.
    assert needs(as_, once) is None
    job(as_, users, machine, description="Läckage hydraulik")
    assert needs(as_, pads)["expected"] == 2
    # The job shows the same, with how many jobs it is based on.
    kit = ok(as_("tech").get(f"/workshop/work-orders/{order['id']}/service-kit"))
    assert (kit["similar_jobs"], [each["name"] for each in kit["parts"]]) == (2, ["Bromsbelägg"])

    # Planned by the office: reserved, and no longer a guess.
    plan(as_, order, pads, 3)
    seen = needs(as_, pads)
    assert (seen["reserved"], seen["expected"], seen["lines"][0]["kind"]) == (3, 0, "planned")
    # A job that has begun to take material is not guessed about.
    other = job(as_, users, machine, description="Bromsar")
    assert needs(as_, pads)["expected"] == 2
    withdraw(as_, other, once)
    assert needs(as_, pads)["expected"] == 0


def test_the_answer_says_if_a_part_is_free_and_who_will_use_it(shop):
    _, users, as_ = shop
    hose = part(as_, "Hydraulslang", stock=5)
    part(as_, "Luftfilter", stock=0)
    reply = ask(as_, "finns det en hydraulslang eller ska någon använda den?")
    assert "inget öppet jobb behöver den" in reply["answer"]
    order = job(as_, users, planned_date=day(1))
    plan(as_, order, hose, 3)

    for question in ("Finns slangen, eller ska någon använda den?", f"är {hose['article_number']} ledig"):
        reply = ask(as_, question)
        assert [fact["tool"] for fact in reply["facts"]] == ["part_outlook"], question
        assert "varav 2 st är fria" in reply["answer"], question
        assert f"3 st till order {order['order_number']}" in reply["answer"] and "imorgon" in reply["answer"], question
        assert {source["id"] for source in reply["sources"]} == {hose["id"], order["id"]}
    plan(as_, order, hose, 5)
    assert "allt behövs till andra jobb" in ask(as_, "finns hydraulslang?")["answer"]
    assert ask(as_, "har vi luftfiltret kvar?")["answer"].count("Nej, Luftfilter") == 1
    # Questions that name no part are answered as before.
    assert "part_outlook" not in str(ask(as_, "Vad behöver beställas?")["facts"])
    assert "part_outlook" not in str(ask(as_, "Vad saknas i min servicebil?")["facts"])


def test_the_technician_is_told_what_to_bring_that_is_not_in_the_van(shop):
    _, users, as_ = shop
    hose, bolts = part(as_, "Hydraulslang", stock=10), part(as_, "Skruv", stock=50)
    van = ok(add_location(as_, "vehicle", "BIL-1", technician=users["tech"], name="Servicebil"), 201)
    ok(as_("tech").post("/workshop/transfers", headers={"Idempotency-Key": str(uuid.uuid4())}, json={
        "part_id": bolts["id"], "from_location_id": bolts["default_location_id"], "to_location_id": van["id"], "quantity": 20}), 201)
    order = job(as_, users, planned_date=day(1))
    ok(as_("office").put(f"/workshop/work-orders/{order['id']}/planned-parts", json={"lines": [
        {"part_id": hose["id"], "quantity": 3}, {"part_id": bolts["id"], "quantity": 8}]}))
    later = job(as_, users, planned_date=day(30))
    plan(as_, later, hose, 1)

    [pack] = suggested(as_, "tech", "pack")
    assert order["order_number"] in pack["title"] and "imorgon" in pack["title"]
    assert "3 st Hydraulslang (hylla 14B)" in pack["detail"] and "Skruv" not in pack["detail"]
    assert (pack["area"], pack["route"]) == ("field", f"/jobb/{order['id']}")
    assert suggested(as_, "tech2", "pack") == []


def test_the_office_is_told_what_to_plan_and_who_has_room(shop):
    _, users, as_ = shop
    _, machine = make_machine(as_)
    oil = part(as_, "Oljefilter")
    done(as_, users, machine, "500-timmars service", (oil, 1))
    order = job(as_, users, machine, description="Service 500 h", planned_date=day(0))
    urgent = ok(as_("office").post("/workshop/work-orders", json={
        "description": "Står still", "priority": "urgent"}), 201)

    [planned] = suggested(as_, "office", "plan")
    assert order["order_number"] in planned["title"] and "1 st Oljefilter" in planned["detail"]
    [who] = suggested(as_, "office", "assign")
    assert urgent["order_number"] in who["title"] and str(users["tech2"]) in who["key"]
    assert "0 jobb i schemat idag, minst av alla" in who["detail"]
    # Only suggestions: the order is as it was.
    assert ok(as_("office").get(f"/workshop/work-orders/{urgent['id']}"))["work_order"]["assigned_to"] is None
    # Planning is the office's, buying the warehouse's.
    assert suggested(as_, "tech", "plan") == suggested(as_, "tech", "assign") == suggested(as_, "tech", "short") == []


def test_the_warehouse_is_told_what_will_not_be_enough(shop):
    _, users, as_ = shop
    pump, bolts = part(as_, "Hydraulpump", stock=1), part(as_, "Skruv", stock=40, lead_time_days=10)
    plan(as_, job(as_, users, planned_date=day(2)), pump, 3)
    [short] = suggested(as_, "lager", "short")
    assert "2 st fattas" in short["detail"] and short["route"] == "/lager/inkop"

    order = job(as_, users)
    for _ in range(3):
        withdraw(as_, order, bolts, 10)
    # 30 in 15 days, 10 left: about five days, and ten to get more.
    with TestingSessionLocal() as db:
        db.execute(update(PartWithdrawalDB).where(PartWithdrawalDB.part_id == uuid.UUID(bolts["id"]))
                   .values(created_at=datetime.now(timezone.utc) - timedelta(days=15, hours=1)))
        db.commit()
    [out] = suggested(as_, "lager", "runs_out")
    assert "om cirka 5 dagar" in out["title"] and "Leveransen tar 10 dagar" in out["detail"]
    assert "Hydraulpump" in ask(as_, "Vad behövs till jobben framöver?", "lager")["answer"]


def test_nothing_shows_prices_or_another_company(shop, client):
    _, users, as_ = shop
    hose = part(as_, "Hydraulslang")
    plan(as_, job(as_, users, planned_date=day(0)), hose, 9)
    for who in ("tech", "lager", "office"):
        seen = [ok(as_(who).get("/assistant/needs")), ok(as_(who).get("/assistant/briefing"))["suggestions"]]
        assert seen[0] and list(money_in(seen)) == [] and " kr" not in str(seen)
    assert as_("viewer").get("/assistant/needs").status_code == 403

    _, _, theirs = new_shop(client)
    assert ok(theirs("office").get("/assistant/needs")) == []
    assert ok(theirs("office").get("/assistant/briefing"))["suggestions"] == []
    assert hose["article_number"] not in ask(theirs, "finns hydraulslang?")["answer"]


def test_an_order_without_a_machine_has_no_history_to_go_by(shop):
    _, users, as_ = shop
    order = job(as_, users, description="Bromsar")
    assert ok(as_("tech").get(f"/workshop/work-orders/{order['id']}/service-kit")) is None
