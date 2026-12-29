"""What a discount does to each row of the invoice, who changed the price,
and where the material on an order was really taken from."""

from decimal import Decimal

import pytest

from test_billing import detail, ok, set_prices
from test_documents import pdf_text, plain
from test_jobs import make_customer, make_machine, make_part
from test_locations import location
from test_workshop_wishes import campaign, finish, job, new_shop, patch, withdraw


@pytest.fixture
def shop(client):
    return new_shop(client)


def money(value):
    return Decimal(value).quantize(Decimal("0.01"))


def check_sums(basis):
    """Every discounted amount and the VAT, worked out again by hand."""
    for line in basis["lines"]:
        assert money(line["gross_amount"]) - money(line["discount_amount"]) == money(line["amount"])
        assert (Decimal(line["discount_percent"]) > 0) == (line["discount_source"] is not None)
    assert sum(money(line["amount"]) for line in basis["lines"]) == money(basis["net_amount"])
    assert money(basis["gross_amount"]) - money(basis["discount_amount"]) == money(basis["net_amount"])
    assert money(basis["net_amount"]) + money(basis["vat_amount"]) == money(basis["total_amount"])


def test_the_basis_shows_the_ordinary_price_and_the_discount_in_kronor(shop):
    _, users, as_ = shop
    ok(set_prices(as_("office"), mileage_rate="3.50"))
    order = job(as_, users, customer_id=make_customer(as_)["id"])
    # 3 × 33.33 = 99.99, less 10 % = 89.991, rounded to 89.99.
    withdraw(as_, order, make_part(as_, price="33.33"), 3)
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/charges", json={"kind": "mileage", "quantity": "20"}), 201)
    finish(as_, order)

    # A running campaign is not on the order until someone puts it there.
    winter = ok(campaign(as_), 201)
    before = detail(as_, order)
    assert before["campaign"] is None
    assert Decimal(before["basis"]["discount_amount"]) == 0
    assert before["basis"]["gross_amount"] == before["basis"]["net_amount"]

    ok(patch(as_, order, campaign_id=winter["id"]))
    basis = detail(as_, order)["basis"]
    check_sums(basis)
    part = next(line for line in basis["lines"] if line["kind"] == "part")
    assert (part["gross_amount"], part["discount_amount"], part["amount"]) == ("99.99", "10.00", "89.99")
    assert part["discount_source"] == "campaign"
    travel = next(line for line in basis["lines"] if line["kind"] == "mileage")
    assert (travel["discount_source"], Decimal(travel["discount_percent"])) == (None, 0)
    assert money(basis["vat_amount"]) == money(Decimal(basis["net_amount"]) * Decimal("0.25"))


def test_the_same_discount_when_shown_approved_invoiced_credited_and_printed(shop):
    _, users, as_ = shop
    winter = ok(campaign(as_, percent="12.5"), 201)
    order = job(as_, users, customer_id=make_customer(as_)["id"], campaign_id=winter["id"])
    withdraw(as_, order, make_part(as_, price="1999.99"), 1)
    finish(as_, order)
    path = f"/workshop/work-orders/{order['id']}"
    amounts = ("gross_amount", "discount_amount", "net_amount", "vat_amount", "total_amount")
    shown = detail(as_, order)["basis"]
    check_sums(shown)

    ok(as_("office").post(f"{path}/approve"))
    approved = detail(as_, order)["basis"]
    ok(as_("office").post(f"{path}/invoiced"))
    invoiced = detail(as_, order)["basis"]
    for basis in (approved, invoiced):
        check_sums(basis)
        assert [basis[field] for field in amounts] == [shown[field] for field in amounts]
        assert {line["discount_source"] for line in basis["lines"]} == {"campaign"}

    text = plain(pdf_text(as_("office").get(f"{path}/invoice-basis.pdf")))
    def written(value):
        return f"{Decimal(value):,.2f}".replace(",", " ").replace(".", ",") + " kr"
    assert "Rabatt (Vinterkampanj)" in text and "12,5 %" in text
    for value in (shown["gross_amount"], "-" + shown["discount_amount"], shown["net_amount"], shown["total_amount"]):
        assert written(value) in text

    ok(as_("office").post(f"{path}/correct-invoice", json={"reason": "Fel kund", "already_sent": True}))
    credit = as_("office").get(f"{path}/invoice-basis.pdf?version=2")
    assert written("-" + shown["gross_amount"]) in plain(pdf_text(credit))


def test_the_larger_discount_wins_and_says_whose_it_is(shop):
    _, users, as_ = shop
    customer, machine = make_machine(as_)
    ok(as_("office").patch(f"/workshop/customers/{customer['id']}", json={"parts_discount_percent": "15"}))
    order = job(as_, users, machine, campaign_id=ok(campaign(as_), 201)["id"])
    withdraw(as_, order, make_part(as_, price="100"), 1)
    finish(as_, order)
    basis = detail(as_, order)["basis"]
    check_sums(basis)
    assert {line["kind"]: line["discount_source"] for line in basis["lines"]} == {"labor": "campaign", "part": "customer"}
    assert next(line["amount"] for line in basis["lines"] if line["kind"] == "part") == "85.00"


def test_the_history_tells_who_changed_the_discount_and_the_prices(shop):
    _, users, as_ = shop
    winter, spring = ok(campaign(as_), 201), ok(campaign(as_, name="Vårkampanj", percent="20"), 201)
    order = job(as_, users, customer_id=make_customer(as_)["id"], campaign_id=winter["id"])
    item = make_part(as_, price="100")
    withdraw(as_, order, item)
    finish(as_, order)
    path = f"/workshop/work-orders/{order['id']}"
    ok(patch(as_, order, campaign_id=spring["id"]))
    ok(patch(as_, order, hourly_rate="700"))
    ok(as_("office").put(f"{path}/parts/{item['id']}/price", json={"unit_price": "80"}))
    ok(patch(as_, order, campaign_id=None))

    history = ok(as_("office").get(f"{path}/price-history"))
    assert [each["action"] for each in history] == [
        "work_order.campaign_changed", "work_order.price_adjusted", "work_order.rate_adjusted",
        "work_order.campaign_changed", "work_order.campaign_changed",
    ]
    changed = history[3]["details"]
    assert (changed["from"], changed["from_percent"], changed["to"], changed["to_percent"]) == (
        "Vinterkampanj", "10.00", "Vårkampanj", "20.00")
    # The campaign chosen when the order was booked is there too.
    assert (history[4]["details"]["from"], history[4]["details"]["to"]) == (None, "Vinterkampanj")
    assert all(each["actor_email"] for each in history)

    assert as_("tech").get(f"{path}/price-history").status_code == 403


def test_a_corrected_travel_row_needs_a_new_approval(shop):
    _, users, as_ = shop
    order = job(as_, users, customer_id=make_customer(as_)["id"])
    path = f"/workshop/work-orders/{order['id']}"
    charge = ok(as_("tech").post(f"{path}/charges", json={"kind": "mileage", "quantity": "20"}), 201)
    ok(as_("office").patch(f"{path}/charges/{charge['id']}", json={"unit_price": "5"}))
    finish(as_, order)
    ok(as_("office").post(f"{path}/approve"))
    ok(as_("office").patch(f"{path}/charges/{charge['id']}", json={"unit_price": "9"}))
    seen = detail(as_, order)
    assert seen["work_order"]["approved_at"] is None
    assert seen["reviews"][0]["kind"] == "approval_withdrawn"
    assert as_("office").post(f"{path}/invoiced").status_code == 409


def test_the_order_shows_where_the_material_was_really_taken(shop):
    _, users, as_ = shop
    van = location(as_, "vehicle", "BIL-SARA", technician=users["tech"], name="Servicebil Sara")
    item = make_part(as_, stock=10)
    shelf_id = next(row["location_id"] for row in ok(as_("admin").get("/workshop/stock-balances")) if row["part_id"] == item["id"])
    ok(as_("admin").post("/workshop/transfers", json={
        "from_location_id": shelf_id, "to_location_id": van["id"], "part_id": item["id"], "quantity": 4,
    }, headers={"Idempotency-Key": "5c1d7a60-0000-4000-8000-000000000001"}), 201)
    order = job(as_, users)
    # From the technician's van without saying so, and once from the shelf.
    withdraw(as_, order, item, 3)
    ok(as_("tech").post("/workshop/withdrawals", json={
        "part_id": item["id"], "work_order_id": order["id"], "quantity": 1, "location_id": shelf_id}), 201)
    ok(as_("tech").post("/workshop/returns", json={
        "part_id": item["id"], "work_order_id": order["id"], "quantity": 1}), 201)

    seen = detail(as_, order)
    assert seen["lines"][0]["location"] == item["location"]
    assert [(each["kind"], each["location_code"], each["is_vehicle"], each["quantity"])
            for each in seen["material_events"]] == [
        ("withdrawal", "BIL-SARA", True, 3), ("withdrawal", "14B", False, 1), ("return", "BIL-SARA", True, 1),
    ]
    assert {each["user_id"] for each in seen["material_events"]} == {str(users["tech"])}
    # What the order says is what the ledger moved.
    stock = {row["location_id"]: row["quantity"]
             for row in ok(as_("admin").get("/workshop/stock-balances")) if row["part_id"] == item["id"]}
    assert (stock[van["id"]], stock[shelf_id]) == (2, 5)
