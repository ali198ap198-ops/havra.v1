"""The assistant's answers about the whole stock: what to order, what is
used the most, what stands still and what ties up money."""

from datetime import timedelta

import pytest
from sqlalchemy import update

from conftest import TestingSessionLocal

from app.core.config import settings
from app.services.assistant import stock_questions
from app.workshop.common import now
from app.workshop.models import PartWithdrawalDB
from app.workshop.tables import Column, Table, to_xlsx

from test_foresight import ask, part
from test_jobs import make_machine
from test_locations import new_shop
from test_workshop_wishes import job, withdraw


@pytest.fixture(autouse=True)
def rules_mode(monkeypatch):
    """No language model: everything here works without one."""
    monkeypatch.setattr(settings, "AI_PROVIDER", "none")


@pytest.fixture
def shop(client):
    return new_shop(client)


def tools(reply):
    return [each["tool"] for each in reply["facts"]]


def line(reply, name):
    found = [fact for each in reply["facts"] for fact in each["facts"] if name in fact]
    return found[0].replace("\xa0", " ") if found else None


def taken_days_ago(days):
    with TestingSessionLocal() as db:
        db.execute(update(PartWithdrawalDB).values(created_at=now() - timedelta(days=days)))
        db.commit()


def test_what_to_order_says_how_much_and_why(shop):
    _, _, as_ = shop
    low = part(as_, "Oljefilter", stock=2, min_level=5, max_level=12, lead_time_days=4)
    part(as_, "Luftfilter", stock=9, min_level=5)
    for question in ("Vad behöver vi beställa den här veckan?", "Vad behöver beställas?", "Vad håller på att ta slut?"):
        reply = ask(as_, question, "lager")
        assert tools(reply) == ["to_order"]
        fact = line(reply, "Oljefilter")
        assert "beställ 10 " in fact and "ska vara minst 5" in fact and "leveranstid 4 dagar" in fact
        assert line(reply, "Luftfilter") is None
        assert [each["id"] for each in reply["sources"]] == [low["id"]]
    # Asked together with counting, the stock's state is there too.
    assert tools(ask(as_, "Vad behöver inventeras eller beställas?", "lager")) == ["to_order", "stock"]


def test_a_part_without_a_minimum_is_judged_by_its_pace(shop):
    _, users, as_ = shop
    _, machine = make_machine(as_)
    oil = part(as_, "Hydraulolja", stock=30)
    order = job(as_, users, machine)
    for _ in range(3):
        withdraw(as_, order, oil, 9)
    taken_days_ago(14)
    reply = ask(as_, "Vad behöver beställas?", "lager")
    assert "tar slut om cirka 1 dag" in line(reply, "Hydraulolja")
    assert "saknar miniminivå: 1" in reply["answer"]
    # 27 in 14 days is 13.5 a week, and 3 are left.
    used = line(ask(as_, "Vilka artiklar går åt mest?", "lager"), "Hydraulolja")
    assert "27 " in used and "på 3 uttag" in used and "räcker mindre än en vecka" in used


def test_what_stands_still_and_what_ties_up_money(shop):
    _, users, as_ = shop
    _, machine = make_machine(as_)
    part(as_, "Vattenpump", stock=2, purchase_price="3000.00")
    used = part(as_, "Kilrem", stock=5, purchase_price="100.00")
    withdraw(as_, job(as_, users, machine), used, 1)

    idle = ask(as_, "Vilka varor har legat still och vad är de värda?", "lager")
    assert tools(idle) == ["standing_still"]
    assert "6 000,00 kr" in line(idle, "Vattenpump") and "aldrig uttagen" in line(idle, "Vattenpump")
    assert line(idle, "Kilrem") is None

    value = ask(as_, "Hur många kronor är lagret värt?", "office")
    assert tools(value) == ["tied_up"]
    assert "6 400,00 kr" in value["answer"].replace("\xa0", " ")


def test_a_technician_sees_no_values(shop):
    _, _, as_ = shop
    part(as_, "Vattenpump", stock=2, purchase_price="3000.00")
    reply = ask(as_, "Vad binder mest pengar i lagret?")
    assert reply["refused"] == [stock_questions.PRICES_HIDDEN]
    assert " kr" not in reply["answer"].replace("\xa0", " ") and tools(reply) == []
    idle = ask(as_, "Vilka varor står still i lagret?")
    assert "2 " in line(idle, "Vattenpump") and " kr" not in idle["answer"].replace("\xa0", " ")


def test_another_company_is_never_counted(shop, client):
    _, _, as_ = shop
    _, _, other = new_shop(client)
    part(other, "Främmande del", stock=0, min_level=5)
    assert "Främmande" not in ask(as_, "Vad behöver beställas?", "lager")["answer"]


def test_a_long_list_becomes_an_excel_file_quickly():
    # Reading sheet.max_row for every cell made this take minutes.
    started = now()
    to_xlsx([Table("Lista", [Column("Artikel")] + [Column("Antal", "quantity")] * 9, [["A", *range(9)]] * 8_000)])
    assert now() - started < timedelta(seconds=30)
