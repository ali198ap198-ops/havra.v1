"""Rekommenderad inventering and the count analysis (count_risk.py)."""

from decimal import Decimal

import pytest

from conftest import TestingSessionLocal

from app.workshop import count_risk

from test_billing import ok
from test_locations import balance, default_location, new_part, new_shop, shelf, transfer
from test_stock_counts import done, entered, line_of, on_line, started
from test_workshop_wishes import job, withdraw


@pytest.fixture
def shop(client):
    return new_shop(client)


def recommended(as_, who="lager"):
    return ok(as_(who).get("/workshop/stock-counts/recommended"))


def analysis(as_, who="admin", **params):
    return ok(as_(who).get("/workshop/stock-counts/analysis", params=params))


def counted_to(as_, item, quantity, reason=None):
    """The part is counted to `quantity` and approved by somebody else."""
    place = default_location(as_)
    count = started(as_, "rolling", parts=1, part_ids=[item["id"]])
    line = line_of(count, item, place)
    entered(as_, count, [on_line(line, quantity)])
    if reason:
        ok(as_("lager").patch(f"/workshop/stock-counts/{count['id']}/lines/{line['id']}", json={"reason": reason}))
    done(as_, count, "submit", who="lager")
    return done(as_, count, "approve")


def test_a_negative_balance_comes_first_and_says_why(shop):
    _, _, as_ = shop
    calm = new_part(as_, stock=20)
    short = new_part(as_, stock=1)
    order = job(as_, shop[1])
    withdraw(as_, order, short, 3)

    found = recommended(as_)

    assert [row["part_id"] for row in found["rows"]] == [short["id"]]
    assert calm["id"] not in {row["part_id"] for row in found["rows"]}
    row = found["rows"][0]
    assert row["risk"] == "high" and row["stock"] == -2
    assert row["reasons"][0].startswith("Saldot är negativt på ")
    assert "Aldrig inventerad" in row["reasons"]


def test_earlier_corrections_raise_the_risk(shop):
    _, _, as_ = shop
    item = new_part(as_, stock=10)
    counted_to(as_, item, 8)
    row = recommended(as_)["rows"][0]
    assert row["part_id"] == item["id"]
    assert row["reasons"] == ["Saldot har rättats vid 1 inventering det senaste året, 1 med brist"]
    assert row["last_counted"] is not None


def test_a_part_already_being_counted_is_left_out(shop):
    _, _, as_ = shop
    item = new_part(as_, stock=1)
    withdraw(as_, job(as_, shop[1]), item, 3)
    started(as_, "rolling", parts=1, part_ids=[item["id"]])
    assert recommended(as_)["rows"] == []


def test_value_is_a_reason_only_for_those_who_see_prices(shop):
    _, _, as_ = shop
    new_part(as_, stock=10, purchase_price="900.00")
    [row] = recommended(as_)["rows"]
    assert "Högt lagervärde" in row["reasons"] and row["amount"] == "9000.00"
    assert as_("tech").get("/workshop/stock-counts/recommended").status_code == 403
    with TestingSessionLocal() as db:
        assert count_risk.recommended(db, shop[0], prices=False)["rows"] == []


def test_the_recommended_parts_can_be_counted_at_once_and_change_nothing_before_approval(shop):
    _, _, as_ = shop
    item, other = new_part(as_, stock=1), new_part(as_, stock=5)
    withdraw(as_, job(as_, shop[1]), item, 3)
    chosen = [row["part_id"] for row in recommended(as_)["rows"]]
    count = started(as_, "rolling", parts=len(chosen), part_ids=chosen)
    assert {line["part_id"] for line in count["lines"]} == {item["id"]}
    assert (balance(as_, item, default_location(as_)), balance(as_, other, default_location(as_))) == (Decimal("-2"), Decimal("5"))


def test_time_is_estimated_only_from_enough_history(shop):
    _, _, as_ = shop
    items = [new_part(as_, stock=2) for _ in range(12)]
    withdraw(as_, job(as_, shop[1]), items[0], 5)
    assert recommended(as_)["estimated_minutes"] is None
    count = started(as_, "rolling", parts=11, part_ids=[item["id"] for item in items[1:]])
    place = default_location(as_)
    for item in items[1:]:
        entered(as_, count, [on_line(line_of(count, item, place), 2)])
    found = recommended(as_)
    assert found["seconds_per_line"] == 1
    assert found["estimated_minutes"] == 1


def test_shortages_and_surpluses_do_not_hide_each_other(shop):
    _, _, as_ = shop
    short, over, right = (new_part(as_, stock=10, purchase_price="100.00") for _ in range(3))
    unpriced = new_part(as_, stock=4)
    counted_to(as_, short, 7, "shrinkage")
    counted_to(as_, over, 13, "found")
    counted_to(as_, right, 10)
    counted_to(as_, unpriced, 3)

    found = analysis(as_)

    assert (found["lines"], found["wrong"], found["accuracy_percent"]) == (4, 3, "25.0")
    assert (found["short_value"], found["over_value"]) == ("300.00", "300.00")
    assert Decimal(found["net_value"]) == 0 and found["absolute_value"] == "600.00"
    assert found["without_price"] == 1 and found["counts"] == 4
    assert {row["label"]: row["wrong"] for row in found["reasons"]} == {"Svinn": 1, "Hittad": 1, "Ingen orsak angiven": 1}
    assert found["parts"][0]["absolute_value"] == "300.00"
    assert len(found["months"]) == 1 and found["months"][0]["lines"] == 4


def test_differences_are_grouped_by_shelf_and_by_warehouse(shop):
    _, _, as_ = shop
    warehouse, place = default_location(as_), shelf(as_, "A1")
    item = new_part(as_, stock=10, purchase_price="10.00")
    transfer(as_, item, warehouse, place, 10)
    count = started(as_, place=place)
    entered(as_, count, [on_line(line_of(count, item, place), 4)])
    done(as_, count, "submit", who="lager")
    done(as_, count, "approve")
    found = analysis(as_)
    assert [row["id"] for row in found["places"]] == [place["id"]]
    assert [row["id"] for row in found["sites"]] == [warehouse["id"]]


def test_the_analysis_is_for_those_who_see_prices_and_one_company(shop, client):
    _, _, as_ = shop
    item = new_part(as_, stock=10, purchase_price="100.00")
    counted_to(as_, item, 7)
    assert as_("tech").get("/workshop/stock-counts/analysis").status_code == 403
    _, _, other = new_shop(client)
    assert analysis(other)["lines"] == 0
    assert recommended(other)["rows"] == []
