"""Reserved and available stock: planned parts of open jobs."""

from test_billing import ok
from test_jobs import make_order, make_part
from test_workshop_wishes import new_shop


def plan(as_, order, part, quantity):
    ok(as_("office").put(f"/workshop/work-orders/{order['id']}/planned-parts", json={
        "lines": [{"part_id": part["id"], "quantity": quantity}]}))


def row(as_, part):
    return next((each for each in ok(as_("tech").get("/workshop/stock-availability"))
                 if each["part_id"] == part["id"]), None)


def test_a_reservation_follows_the_job(client):
    _, users, as_ = new_shop(client)
    part = make_part(as_, stock=10)
    first, second = make_order(as_, assigned_to=users["tech"]), make_order(as_, assigned_to=users["tech"])
    assert row(as_, part) is None
    plan(as_, first, part, 4)
    plan(as_, second, part, 3)
    seen = row(as_, part)
    assert (seen["reserved"], seen["on_order"]) == (7, 0)
    assert {each["order_number"]: each["quantity"] for each in seen["reserved_for"]} == {
        first["order_number"]: 4, second["order_number"]: 3}

    take = {"part_id": part["id"], "work_order_id": first["id"]}
    ok(as_("tech").post("/workshop/withdrawals", json={**take, "quantity": 3}), 201)
    assert row(as_, part)["reserved"] == 4
    # More than planned reserves nothing more, and never less than nothing.
    ok(as_("tech").post("/workshop/withdrawals", json={**take, "quantity": 3}), 201)
    assert row(as_, part)["reserved"] == 3
    ok(as_("tech").post("/workshop/returns", json={**take, "quantity": 4}), 201)
    assert row(as_, part)["reserved"] == 5
    # What the job waits for on order is not taken from the shelf.
    ok(as_("tech").post(f"/workshop/work-orders/{second['id']}/backorders",
                        json={"part_id": part["id"], "quantity": 2}), 201)
    seen = row(as_, part)
    assert (seen["reserved"], seen["for_orders"]) == (3, 2)
    ok(as_("tech").post(f"/workshop/work-orders/{first['id']}/complete", json={}))
    assert row(as_, part)["reserved"] == 1

    _, _, theirs = new_shop(client)
    assert ok(theirs("office").get("/workshop/stock-availability")) == []


def test_planned_parts_that_are_not_in_stock_are_suggested_to_buy(client):
    _, users, as_ = new_shop(client)
    without_level, with_level = make_part(as_, stock=2, number="A-1"), make_part(as_, stock=6, number="B-1")
    ok(as_("lager").patch(f"/workshop/parts/{with_level['id']}", json={"min_level": 5, "max_level": 10}))
    order = make_order(as_)
    ok(as_("office").put(f"/workshop/work-orders/{order['id']}/planned-parts", json={"lines": [
        {"part_id": without_level["id"], "quantity": 5}, {"part_id": with_level["id"], "quantity": 2}]}))
    found = {each["article_number"]: each for each in ok(as_("lager").get("/workshop/purchase-suggestions"))}
    assert (found["A-1"]["reserved"], found["A-1"]["suggested_quantity"]) == (5, 3)
    # Six in stock, two spoken for: under five, so filled up to ten.
    assert (found["B-1"]["reserved"], found["B-1"]["suggested_quantity"]) == (2, 6)
