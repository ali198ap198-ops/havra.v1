"""A supplier's price file: matched on the supplier's own numbers, shown
before it is saved, never adding articles or guessing what fits, and
possible to undo."""

import pytest

from test_billing import finished_job, ok
from test_jobs import make_machine, make_part
from test_locations import new_shop
from test_setup_import import csv_file, post
from test_setup_runs import by_number, undo


MAPPING = {"supplier_article_number": "Artikelnr", "name": "Benämning", "purchase_price": "Nettopris",
           "new_number": "Nytt nummer", "replacement_number": "Ersätts av", "discontinued": "Status",
           "min_order_quantity": "Minsta order", "lead_time_days": "Ledtid"}


@pytest.fixture
def shop(client):
    return new_shop(client)


def supplier(as_, name="Filterbolaget"):
    return ok(as_("admin").post("/workshop/suppliers", json={"name": name}), 201)


def part(as_, number, theirs=None, owner=None, cost="100.00", **more):
    made = make_part(as_, stock=2, price="200.00", number=number)
    return ok(as_("admin").patch(f"/workshop/parts/{made['id']}", json={
        "purchase_price": cost, "supplier_id": owner["id"] if owner else None,
        "supplier_article_number": theirs, **more}))


def price_file(*rows):
    return csv_file("Artikelnr;Benämning;Nettopris;Nytt nummer;Ersätts av;Status;Minsta order;Ledtid", *rows)


def send(as_, action, content, owner, who="lager", mapping=None, **data):
    return post(as_, action, content, who=who, entity="prices", mapping=mapping or MAPPING,
                **({"supplier_id": owner["id"]} if owner else {}), **data)


def test_a_price_file_changes_only_the_suppliers_own_articles(shop):
    _, _, as_ = shop
    ours, other = supplier(as_), supplier(as_, "Hydraulbolaget")
    part(as_, "OF-1", "F100", ours)
    part(as_, "OF-2", "F200", ours)
    part(as_, "OF-3", "F300", ours)
    part(as_, "HY-1", "F100", other)
    part(as_, "F900", None, other)
    part(as_, "F800", None, None)
    content = price_file(
        "F100;Oljefilter;110;;;;5;3", "F200;Luftfilter;40;F201;;;;", "F700;Okänd;10;;;;;",
        "F900;Slang;20;;;;;", "F800;Packning;95;;F801;Utgått;;")

    checked = ok(send(as_, "check", content, ours))

    assert (checked["created"], checked["updated"], checked["errors"]) == (0, 3, 0)
    info = checked["prices"]
    assert (info["not_ours"], info["not_ours_examples"][0]["number"]) == (1, "F700")
    assert [row["article_number"] for row in info["not_in_file_examples"]] == ["OF-3"]
    assert (info["raised"], info["lowered"], info["discontinued"], info["new_numbers"]) == (1, 2, 1, 1)
    # +10, -60 and -5 per cent.
    assert info["average_percent"] == "-18.3"
    codes = {(warning["row"], warning["code"]) for warning in checked["warnings"]}
    assert codes == {(3, "price_moved"), (5, "other_supplier"), (6, "own_number")}
    assert by_number(as_)["OF-1"]["purchase_price"] == "100.00"

    saved = ok(send(as_, "save", content, ours))

    assert saved["saved"] and saved["control"]["unexplained"] == {}
    parts = by_number(as_)
    assert (parts["OF-1"]["purchase_price"], parts["OF-1"]["min_order_quantity"], parts["OF-1"]["lead_time_days"]) == ("110.00", 5, 3)
    # Another supplier's articles are not touched, whatever their number.
    assert (parts["HY-1"]["purchase_price"], parts["F900"]["purchase_price"]) == ("100.00", "100.00")
    # The new number is the same article, and the old one still finds it.
    assert (parts["OF-2"]["supplier_article_number"], parts["OF-2"]["aliases"]) == ("F201", ["F200"])
    # The replacement is another article: only told, never swapped.
    assert (parts["F800"]["discontinued"], parts["F800"]["replacement_number"], parts["F800"]["supplier_id"]) == (
        True, "F801", ours["id"])
    run = as_("lager").get("/workshop/setup-import/runs").json()[0]
    assert (run["entity"], run["supplier_name"]) == ("prices", "Filterbolaget")


def test_a_price_file_can_be_undone_and_the_prices_history_tells(shop):
    _, _, as_ = shop
    ours = supplier(as_)
    made = part(as_, "OF-2", "F200", ours)
    saved = ok(send(as_, "save", price_file("F200;Luftfilter;120;F201;;;;"), ours))

    report = ok(undo(as_, saved["run_id"], who="lager"))

    assert (report["undone"], report["kept"]) == (2, 0)
    back = by_number(as_)["OF-2"]
    assert (back["purchase_price"], back["supplier_article_number"], back["aliases"]) == ("100.00", "F200", [])
    prices = ok(as_("office").get(f"/workshop/parts/{made['id']}/history"))["prices"]
    assert [(each["before"], each["after"], each["price_file"], each["undone"]) for each in prices[:2]] == [
        ("120", "100", None, True), ("100", "120", "Filterbolaget", False)]
    # A technician sees that it changed, never the money.
    seen = ok(as_("tech").get(f"/workshop/parts/{made['id']}/history"))["prices"][0]
    assert (seen["before"], seen["after"]) == (None, None)


def test_a_price_file_needs_its_supplier_and_readable_rows(shop, client):
    _, _, as_ = shop
    ours = supplier(as_)
    part(as_, "OF-1", "F100", ours)
    content = price_file("F100;Oljefilter;110;;;kanske;-1;999", "F100;Oljefilter;120;;;;;", ";Utan;1;;;;;")
    assert send(as_, "check", content, None).status_code == 422
    _, _, theirs = new_shop(client)
    assert send(as_, "check", content, supplier(theirs)).status_code == 422
    assert send(as_, "check", content, ours, who="office").status_code == 403
    checked = ok(send(as_, "check", content, ours))
    assert {(problem["row"], problem["code"]) for problem in checked["problems"]} == {
        (2, "invalid_flag"), (2, "negative"), (2, "invalid_days"), (3, "duplicate_key"), (4, "required")}
    refused = ok(send(as_, "save", content, ours))
    assert not refused["saved"] and by_number(as_)["OF-1"]["purchase_price"] == "100.00"


def test_the_machines_an_article_has_been_used_on(shop, client):
    _, users, as_ = shop
    disc = make_part(as_, stock=20, price="200.00", number="BR-1")
    _, machine = make_machine(as_)
    for _ in range(2):
        finished_job(as_, users, part=disc, quantity=2, machine_id=machine["id"])
    finished_job(as_, users, part=disc)

    history = ok(as_("tech").get(f"/workshop/parts/{disc['id']}/history"))

    assert [(each["machine_number"], each["name"], each["orders"], each["quantity"]) for each in history["machines"]] == [
        ("MK-1042", "Volvo L60H", 2, 4)]
    _, _, theirs = new_shop(client)
    assert theirs("admin").get(f"/workshop/parts/{disc['id']}/history").status_code == 404
