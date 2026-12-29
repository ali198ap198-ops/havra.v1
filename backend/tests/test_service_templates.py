"""Servicemallar (app/workshop/templates_service.py): material and check
points when a job is planned, and the comparison when it is done."""

import uuid

import pytest

from test_billing import audit, detail, ok
from test_deviations import found, hand_over, named_part
from test_jobs import make_machine, make_order
from test_locations import new_shop
from test_workshop_wishes import withdraw


@pytest.fixture
def shop(client):
    return new_shop(client)


def template(as_, who="office", code=201, **fields):
    return ok(as_(who).post("/workshop/service-templates", json={"name": "1000-timmarsservice", **fields}), code)


def service(as_, **fields):
    """A 1000-hour service: oil, a filter or another brand of it, and two
    things to check."""
    oil = named_part(as_, "Motorolja 10W-40", stock=100, price="95.00", unit="l")
    ours, other = named_part(as_, "Oljefilter W950"), named_part(as_, "Oljefilter P550")
    made = template(as_, interval_hours=1000, checkpoints=["Kontrollera hydraulslangar", "Smörj leder"], expected_hours="3.5", parts=[
        {"part_id": oil["id"], "quantity": 12},
        {"part_id": ours["id"], "quantity": 1, "alternatives": [{"part_id": other["id"], "quantity": 1}]}], **fields)
    return made, oil, ours, other


def planned(as_, order):
    return {line["part_id"]: line["quantity"] for line in ok(as_("office").get(f"/workshop/work-orders/{order['id']}/planned-parts"))}


def test_an_order_from_a_template_gets_its_material_and_check_points(shop):
    _, users, as_ = shop
    made, oil, ours, other = service(as_)
    assert [each["part_id"] for each in made["parts"][1]["alternatives"]] == [other["id"]]
    order = make_order(as_, assigned_to=users["tech"], template_id=made["id"])
    assert planned(as_, order) == {oil["id"]: 12, ours["id"]: 1}
    seen = detail(as_, order)
    assert seen["template"]["name"] == "1000-timmarsservice"
    assert [each["text"] for each in seen["checks"]] == ["Kontrollera hydraulslangar", "Smörj leder"]


def test_a_template_is_suggested_by_interval_words_and_machine(shop):
    _, _, as_ = shop
    _, machine = make_machine(as_)
    big = template(as_, interval_hours=1000)
    template(as_, name="500-timmarsservice", interval_hours=500, keywords=["service"])
    brakes = template(as_, name="Bromsservice", keywords=["broms"])
    template(as_, name="Bromsservice Scania", keywords=["broms"], machines=["Scania"])

    def names(text):
        return [each["id"] for each in ok(as_("office").get(
            "/workshop/service-templates/suggested", params={"text": text, "machine_id": machine["id"]}))]
    assert names("1000-timmars service") == [big["id"]]
    assert names("Gnissel från bromsarna") == [brakes["id"]]
    assert names("Punktering") == []


def test_choosing_another_template_keeps_what_is_done_and_planned(shop):
    _, users, as_ = shop
    made, oil, ours, _ = service(as_)
    other = template(as_, name="Årsservice", checkpoints=["Mät batteri"])
    order = make_order(as_, assigned_to=users["tech"])
    path = f"/workshop/work-orders/{order['id']}"
    checks = ok(as_("office").put(f"{path}/template", json={"template_id": made["id"]}))["checks"]
    ticked = ok(as_("tech").patch(f"{path}/checks/{checks[1]['id']}", json={"done": True}))["checks"][1]
    assert ticked["done_by"] == str(users["tech"]) and ticked["done_at"]
    after = ok(as_("office").put(f"{path}/template", json={"template_id": other["id"]}))
    assert {each["text"] for each in after["checks"]} == {"Smörj leder", "Mät batteri"}
    assert planned(as_, order) == {oil["id"]: 12, ours["id"]: 1}


def test_the_job_is_compared_with_its_template_when_it_is_done(shop):
    _, users, as_ = shop
    made, oil, _, other = service(as_)
    order = make_order(as_, assigned_to=users["tech"], template_id=made["id"])
    # The other brand of the filter is as good.
    withdraw(as_, order, other, 1)
    hand_over(as_, order, "Service utförd.")
    missing = found(as_, "missing_material", work_order_id=order["id"])
    assert [(each["part_id"], each["quantity"]) for each in missing] == [(oil["id"], 12)]


@pytest.mark.parametrize("billing, words", [("fixed_price", "fast pris"), ("agreement", "serviceavtal")])
def test_material_in_an_agreed_price_is_never_missing_money(shop, billing, words):
    _, users, as_ = shop
    made, oil, ours, _ = service(as_, billing=billing)
    order = make_order(as_, assigned_to=users["tech"], template_id=made["id"])
    withdraw(as_, order, ours, 1)
    hand_over(as_, order, "Bytt motorolja och oljefilter.")
    one = found(as_, "missing_material", work_order_id=order["id"])[0]
    assert one["part_id"] == oil["id"] and one["amount"] is None and words in one["description"]
    # Booked at its price although the price is agreed: the office is asked.
    codes = {each["code"]: each for each in ok(as_("office").get(
        f"/workshop/work-orders/{order['id']}/billing-check"))["warnings"]}
    assert codes["included_charged"]["level"] == "confirm"
    ok(as_("office").put(f"/workshop/work-orders/{order['id']}/parts/{ours['id']}/price", json={"unit_price": "0"}))
    codes = {each["code"] for each in ok(as_("office").get(
        f"/workshop/work-orders/{order['id']}/billing-check"))["warnings"]}
    assert not codes & {"included_charged", "zero_price"}


def test_templates_are_changed_and_archived_by_the_office(shop):
    _, _, as_ = shop
    made, oil, _, _ = service(as_)
    path = f"/workshop/service-templates/{made['id']}"
    changed = ok(as_("office").put(path, json={"name": "Service 1000 h", "parts": [{"part_id": oil["id"], "quantity": 10}]}))
    assert changed["parts"][0]["quantity"] == 10 and len(changed["parts"]) == 1 and changed["checkpoints"] == []
    assert as_("office").post("/workshop/service-templates", json={"name": "service 1000 H"}).status_code == 409
    assert as_("office").post("/workshop/service-templates", json={"name": "Dubbel", "parts": [
        {"part_id": oil["id"], "quantity": 1}, {"part_id": oil["id"], "quantity": 2}]}).status_code == 409
    # The log tells what it was and what it became.
    entry = audit(as_, "service_template.changed")[0]["details"]
    assert entry["name"] == "Service 1000 h" and entry["changes"]["material"]["to"].endswith(" 10 l")
    assert entry["changes"]["material"]["from"].count(",") == 1 and "billing" not in entry["changes"]
    for who in ("tech", "lager", "viewer"):
        assert as_(who).put(path, json={"name": "x2"}).status_code == 403
    assert as_("office").post(f"{path}/archive").status_code == 204
    assert ok(as_("tech").get("/workshop/service-templates")) == []
    assert audit(as_, "service_template.archived")[0]["details"] == {"name": "Service 1000 h"}
    assert as_("office").post("/workshop/work-orders", json={
        "description": "Service", "template_id": made["id"]}).status_code == 409
    # Its name is free again.
    template(as_, name="Service 1000 h")


def test_a_template_and_its_parts_belong_to_one_company(shop, client):
    _, _, as_ = shop
    made, oil, _, _ = service(as_)
    _, _, other = new_shop(client)
    assert ok(other("office").get("/workshop/service-templates")) == []
    assert other("office").put(f"/workshop/service-templates/{made['id']}", json={"name": "Min"}).status_code == 404
    assert other("office").post("/workshop/service-templates", json={
        "name": "Min", "parts": [{"part_id": oil["id"], "quantity": 1}]}).status_code == 404
    assert other("office").post("/workshop/work-orders", json={
        "description": "Service", "template_id": made["id"]}).status_code == 404


def test_only_whoever_does_the_job_ticks_its_check_points(shop):
    _, users, as_ = shop
    made, *_ = service(as_)
    order = make_order(as_, assigned_to=users["admin"], template_id=made["id"])
    check = detail(as_, order)["checks"][0]
    path = f"/workshop/work-orders/{order['id']}/checks"
    assert as_("tech").patch(f"{path}/{check['id']}", json={"done": True}).status_code == 403
    assert as_("office").patch(f"{path}/{uuid.uuid4()}", json={"done": True}).status_code == 404
    ok(as_("office").patch(f"{path}/{check['id']}", json={"done": True}))
    assert ok(as_("office").patch(f"{path}/{check['id']}", json={"done": False}))["checks"][0]["done_at"] is None
