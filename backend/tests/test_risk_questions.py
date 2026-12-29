"""The assistant's answers about what is wrong or about to go wrong
(app/services/assistant/risk_questions.py)."""

import uuid

from datetime import date, timedelta

import pytest

from conftest import TestingSessionLocal

from app.core.config import settings
from app.services.assistant import risk_questions
from app.workshop.common import now
from app.workshop.models import WorkOrderDB

from test_assistant import ask
from test_billing import ok
from test_deviations import hand_over, named_part
from test_jobs import make_machine, make_order
from test_locations import new_part, new_shop, van
from test_workshop_wishes import job, withdraw


@pytest.fixture(autouse=True)
def rules_mode(monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "none")


@pytest.fixture
def shop(client):
    return new_shop(client)


@pytest.fixture
def forgotten(shop):
    """A finished job whose text names a filter nobody has registered."""
    _, users, as_ = shop
    part = named_part(as_, "Oljefilter", price="180.00")
    order = make_order(as_, assigned_to=users["tech"])
    hand_over(as_, order, "Bytt 2 st oljefilter.")
    return as_, part, order


def answer(as_, who, question):
    reply = ask(as_, who, question)
    return reply["answer"], {fact["tool"] for fact in reply["facts"]}


@pytest.mark.parametrize("question", [
    "Vilka arbetsorder riskerar att sakna debiterat material?",
    "Hur mycket potentiell debitering saknas?",
    "Har vi glömt att fakturera något material?",
])
def test_missing_charges_name_the_order_and_keep_the_amounts_apart(forgotten, question):
    as_, part, order = forgotten
    text, used = answer(as_, "office", question)
    assert used == {"unbilled"}
    assert order["order_number"] in text and "Oljefilter" in text
    assert "Möjlig debitering som inte är kontrollerad: 360,00 kr" in text.replace("\u00a0", " ")
    assert "fakturerat: 0,00 kr" in text.replace("\u00a0", " ")


@pytest.mark.parametrize("who", ["tech", "lager"])
def test_missing_charges_are_not_for_everyone(forgotten, who):
    as_, _, order = forgotten
    text, used = answer(as_, who, "Hur mycket potentiell debitering saknas?")
    assert "360" not in text and "unbilled" not in used


def test_why_a_balance_is_wrong_shows_what_happened_and_calls_causes_possible(shop):
    _, _, as_ = shop
    item = new_part(as_, stock=1)
    withdraw(as_, job(as_, shop[1]), item, 3)
    text, used = answer(as_, "lager", f"Varför stämmer inte saldot på {item['article_number']}?")
    assert used == {"why_balance"}
    assert "saldot är -2" in text and "Uttag -3" in text and "Möjliga orsaker, inte bekräftade" in text
    text, _ = answer(as_, "lager", "Varför stämmer inte saldot?")
    assert "Skriv artikelnumret" in text


def test_parts_with_most_deviations_and_what_to_count(shop):
    _, _, as_ = shop
    item, calm = new_part(as_, stock=1), new_part(as_, stock=9)
    withdraw(as_, job(as_, shop[1]), item, 3)
    for question, tool in (("Vilka artiklar har flest lageravvikelser?", "most_deviations"),
                           ("Vilka artiklar behöver inventeras idag?", "to_count")):
        text, used = answer(as_, "lager", question)
        assert used == {tool}
        assert item["article_number"] in text and calm["article_number"] not in text


def test_jobs_at_risk_of_being_late_say_why(shop):
    _, users, as_ = shop
    late = make_order(as_, assigned_to=users["tech"], planned_date=(date.today() - timedelta(days=2)).isoformat())
    alone = make_order(as_, planned_date=(date.today() + timedelta(days=1)).isoformat())
    fine = make_order(as_, assigned_to=users["tech"], planned_date=(date.today() + timedelta(days=9)).isoformat())
    text, used = answer(as_, "office", "Vilka arbetsorder riskerar att bli försenade?")
    assert used == {"late_risk"}
    assert f"{late['order_number']}" in text and "redan försenad" in text
    assert alone["order_number"] in text and "ingen tekniker" in text
    assert fine["order_number"] not in text
    # What is late already is still its own question.
    assert answer(as_, "office", "Vilka jobb är försenade?")[1] == {"late_jobs"}


def test_who_fits_a_job_ranks_experience_and_load(shop):
    _, users, as_ = shop
    _, machine = make_machine(as_)
    earlier = make_order(as_, machine["id"], users["tech"])
    hand_over(as_, earlier, "Klart")
    ok(as_("office").post(f"/workshop/work-orders/{earlier['id']}/approve"))
    ok(as_("office").post(f"/workshop/work-orders/{earlier['id']}/invoiced"))
    order = make_order(as_, machine["id"])
    question = f"Vilken tekniker passar bäst för order {order['order_number']}?"
    text, used = answer(as_, "office", question)
    assert used == {"who_fits"} and "har gjort 1 jobb på maskinen" in text
    assert ask(as_, "tech", question)["refused"] == [risk_questions.PLANNING]


def test_service_is_due_only_where_the_history_says_so(shop):
    tenant_id, users, as_ = shop
    _, machine = make_machine(as_)
    for days in (300, 200, 100):
        order = make_order(as_, machine["id"], users["tech"], description="Service")
        with TestingSessionLocal() as db:
            row = db.get(WorkOrderDB, uuid.UUID(order["id"]))
            row.status, row.completed_at, row.completed_by = "completed", now() - timedelta(days=days), users["tech"]
            db.commit()
        ok(as_("office").post(f"/workshop/work-orders/{order['id']}/approve"))
        ok(as_("office").post(f"/workshop/work-orders/{order['id']}/invoiced"))
    text, used = answer(as_, "office", "Vilka maskiner behöver snart service?")
    assert used == {"service_due"}
    assert "MK-1042" in text and "i snitt var 100:e dag" in text and "mätarställning finns inte" in text


def test_vans_below_their_level_are_listed(shop):
    _, users, as_ = shop
    car, item = van(as_, users), new_part(as_, stock=10)
    ok(as_("lager").put(f"/workshop/locations/{car['id']}/levels/{item['id']}", json={"min_level": 2, "max_level": 4}))
    text, used = answer(as_, "lager", "Vilka servicebilar behöver fyllas på?")
    assert used == {"van_refill"}
    assert car["name"] in text and "fyll på 4" in text


def test_recurring_faults_and_parts_unused_for_a_year(shop):
    _, users, as_ = shop
    _, machine = make_machine(as_)
    for _ in range(3):
        make_order(as_, machine["id"], description="Hydraulläckage")
    text, used = answer(as_, "office", "Vilka fel återkommer oftast?")
    assert used == {"recurring_faults"} and "Hydraulläckage: 3 jobb" in text and "Volvo L60H 3 ggr" in text
    new_part(as_, stock=2)
    reply = ask(as_, "lager", "Vilka artiklar har vi inte använt på ett år?")
    assert [(fact["tool"], fact["title"]) for fact in reply["facts"]] == [("standing_still", "Står still (inget uttag på 12 månader)")]
    assert answer(as_, "office", "Hur mycket kapital är bundet i långsamt omsatta artiklar?")[1] == {"standing_still"}


def test_another_company_is_never_in_an_answer(forgotten, client):
    _, _, order = forgotten
    _, _, other = new_shop(client)
    for question in ("Hur mycket potentiell debitering saknas?", "Vilka artiklar har flest lageravvikelser?",
                     "Vilka artiklar behöver inventeras idag?", "Vilka arbetsorder riskerar att bli försenade?"):
        text, _ = answer(other, "office", question)
        assert order["order_number"] not in text and "Oljefilter" not in text


@pytest.mark.parametrize("question", [
    "Vilka jobb väntar på fakturering?", "Hur mycket har vi fakturerat denna månad?", "Vad behöver beställas?",
    "Vad ska jag göra idag?", "Vem är på jobbet?", "Vad kostar en timme?", "Vilka maskiner bör bytas ut snart?",
    "Visa historiken för MK-1001", "Vad ska jag ta tag i först idag?",
])
def test_other_questions_are_left_to_their_own_answers(question):
    assert risk_questions._named(question) is None
