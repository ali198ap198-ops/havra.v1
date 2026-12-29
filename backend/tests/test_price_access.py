"""Technicians do their jobs without seeing money, whatever they ask for."""

import uuid
from decimal import Decimal

import pytest
from fastapi.routing import APIRoute
from pydantic import BaseModel

from app.workshop import price_access, schemas
from app.workshop.price_access import MONEY_FIELDS, WorkshopRoute

from test_billing import finished_job, ok
from test_jobs import make_machine, make_order, make_part
from test_workshop_wishes import new_shop


# Decimal fields of the answers that are not money.
NOT_MONEY = {"approval_hours", "quantity", "accuracy_percent", "billed_hours", "hours", "expected_hours", "distance_km", "callout_radius_km"}


def money_in(value, path=""):
    """Every money field with something in it, as paths."""
    if isinstance(value, dict):
        for key, each in value.items():
            if key in MONEY_FIELDS and each is not None:
                yield f"{path}.{key}"
            yield from money_in(each, f"{path}.{key}")
    elif isinstance(value, list):
        for each in value:
            yield from money_in(each, f"{path}[]")


def test_every_decimal_in_the_answers_is_money_or_known_not_to_be():
    answers = [each for each in vars(schemas).values()
               if isinstance(each, type) and issubclass(each, BaseModel) and each is not BaseModel]
    unknown = {
        f"{model.__name__}.{name}" for model in answers for name, field in model.model_fields.items()
        if (field.annotation is Decimal or Decimal in getattr(field.annotation, "__args__", ()))
        and not any(type(each).__name__ == "PlainSerializer" for each in field.metadata)
        and name not in MONEY_FIELDS | NOT_MONEY
        and not model.__name__.endswith(("Create", "Update", "Set", "In", "Release", "Approve"))
    }
    # QuantityOut inside a union is not seen as a quantity here.
    assert {each for each in unknown if "QuantityOut" not in each} <= {
        "PartResponse.min_level", "PartResponse.max_level", "PurchaseSuggestion.min_level",
        "PurchaseSuggestion.max_level", "StockCountLineResponse.counted", "StockCountLineResponse.expected",
        "StockCountLineResponse.difference", "StockCountLineResponse.moved_since",
        "PickLine.van_stock", "LotTraceEvent.quantity",
    }


def test_every_workshop_endpoint_uses_the_route_that_hides_prices():
    def routes(router):
        for route in router.routes:
            if hasattr(route, "original_router"):
                yield from routes(route.original_router)
            elif isinstance(route, APIRoute):
                yield route
    from app.workshop.routers import router
    found = list(routes(router))
    assert len(found) > 100
    assert [route.path for route in found if not isinstance(route, WorkshopRoute)] == []


@pytest.fixture
def shop(client):
    return new_shop(client)


def test_a_technician_gets_the_job_without_prices(shop):
    _, users, as_ = shop
    _, machine = make_machine(as_)
    ok(as_("admin").patch(f"/workshop/customers/{machine['customer_id']}", json={
        "hourly_rate": "850", "parts_discount_percent": "10"}))
    part = make_part(as_, price="100")
    ok(as_("admin").patch(f"/workshop/parts/{part['id']}", json={"purchase_price": "60"}))
    order = finished_job(as_, users, part=part, quantity=2, machine_id=machine["id"])

    paths = [f"/workshop/work-orders/{order['id']}", "/workshop/work-orders", "/workshop/parts",
             "/workshop/customers", "/workshop/prices", "/workshop/campaigns", "/workshop/purchase-orders",
             "/workshop/purchase-suggestions", "/workshop/stock-counts"]
    for path in paths:
        assert list(money_in(ok(as_("tech").get(path)))) == [], path
        ok(as_("office").get(path))

    seen = ok(as_("tech").get(paths[0]))
    # The work itself is there: what was used, and the time.
    assert (seen["lines"][0]["quantity"], seen["lines"][0]["name"]) == (2, part["name"])
    assert Decimal(seen["hours"]) == 1
    assert seen["basis"] is None and seen["customer"]["name"]
    assert seen["customer"]["hourly_rate"] is None
    # A change answers without prices as well.
    assert list(money_in(ok(as_("tech").patch(paths[0], json={"work_text": "Klart."})))) == []

    full = ok(as_("office").get(paths[0]))
    assert Decimal(full["basis"]["net_amount"]) == Decimal("850") + 180
    assert Decimal(ok(as_("lager").get("/workshop/parts"))[0]["purchase_price"]) == 60


@pytest.mark.parametrize("path", [
    "/workshop/work-orders/{order}/invoice-basis.pdf", "/workshop/work-orders/{order}/billing-check",
    "/workshop/reports/stock-value.csv", "/workshop/reports/movements.xlsx?from=2026-12-01&to=2026-12-27",
    "/workshop/reports/slow-movers.csv", "/workshop/reports/shrinkage?from=2026-12-01&to=2026-12-27",
    "/workshop/work-orders/invoice-holds", "/audit-log", "/users", "/workshop/integration/settings",
])
def test_a_technician_is_refused_the_economy_and_the_administration(shop, path):
    _, users, as_ = shop
    order = make_order(as_, assigned_to=users["tech"])
    assert as_("tech").get(path.format(order=order["id"])).status_code == 403


def test_without_money_empties_nested_fields_only():
    value = {"id": str(uuid.uuid4()), "lines": [{"name": "Filter", "unit_price": "10", "quantity": 2}], "hours": "1"}
    assert price_access.without_money(value) == {
        **value, "lines": [{"name": "Filter", "unit_price": None, "quantity": 2}]}
