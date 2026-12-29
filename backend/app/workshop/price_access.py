"""Prices are shown only to roles with VIEW_PRICES.

Technicians get jobs, customers and parts without money: no purchase or
sales prices, rates, discounts or invoice basis. That is decided here, once
for every workshop endpoint, instead of in each schema: the routers use
WorkshopRoute, which empties the money fields of an answer before it is
sent to a role that may not see them. A field added to a schema later is
hidden as soon as its name is in MONEY_FIELDS; tests/test_price_access.py
checks every money field of the schemas against it.

Files with prices (the invoice basis, the stock value list) are refused
for these roles with the `price_viewer` dependency.
"""

import json

from collections.abc import Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute


# Every field of the workshop's answers that holds money, a rate or a
# discount. basis is the whole invoice basis.
MONEY_FIELDS = frozenset({
    "unit_price", "list_price", "purchase_price", "amount", "difference_value", "missing_value",
    "hourly_rate", "travel_rate", "callout_fee", "mileage_rate", "parts_markup_percent",
    "parts_discount_percent", "labor_discount_percent", "discount_percent", "percent", "vat_percent",
    # An article's price before and after a change.
    "before", "after",
    "labor_amount", "parts_amount", "charges_amount", "net_amount", "vat_amount", "total_amount",
    "gross_amount", "discount_amount", "expected_amount", "basis",
    # Deviations: what missing material may be worth, was added and invoiced.
    # The count analysis: what was missing and over, and what that adds up to.
    "short_value", "over_value", "net_value", "absolute_value",
    "stock_value", "deviation_value", "expired_value", "expiring_value", "potential_amount", "paid_amount",
    "confirmed_amount", "possible_amount", "added_amount", "invoiced_amount",
})


def without_money(value):
    """`value` (parsed JSON) with every money field empty."""
    if isinstance(value, dict):
        return {key: None if key in MONEY_FIELDS else without_money(each) for key, each in value.items()}
    if isinstance(value, list):
        return [without_money(each) for each in value]
    return value


class WorkshopRoute(APIRoute):
    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            response = await handler(request)
            # Set by require_workshop_permission for the signed-in user.
            if not getattr(request.state, "hides_prices", False):
                return response
            if not (response.headers.get("content-type") or "").startswith("application/json"):
                return response
            body = getattr(response, "body", b"")
            if not body:
                return response
            headers = {key: each for key, each in response.headers.items()
                       if key not in ("content-length", "content-type")}
            return JSONResponse(without_money(json.loads(body)), status_code=response.status_code,
                                headers=headers, background=response.background)

        return handle
