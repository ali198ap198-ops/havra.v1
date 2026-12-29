"""The connection to Fortnox, against a stand-in that answers by Fortnox's
published documentation (httpx.MockTransport). Nothing here has talked to
Fortnox: that needs a developer account."""

import json

from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from sqlalchemy import select, update

from conftest import TestingSessionLocal

from app.core.config import settings
from app.workshop.common import now
from app.workshop.economy import fortnox, service
from app.workshop.models import EconomyConnectionDB, EconomyInvoiceDB, StockMovementDB

from test_billing import audit, finished_job, ok
from test_jobs import make_part
from test_locations import new_shop


class FakeFortnox:
    """The addresses of the documentation that the app uses."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.answers: dict[str, list] = {}
        self.invoices: list[dict] = []
        self.tokens = 0

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.answer))

    def paths(self) -> list[str]:
        return [request.url.path for request in self.requests]

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        planned = self.answers.get(path)
        if planned:
            given = planned.pop(0)
            if isinstance(given, Exception):
                raise given
            return given
        if path == "/oauth-v1/token":
            self.tokens += 1
            return httpx.Response(200, json={
                "access_token": f"access-{self.tokens}", "refresh_token": f"refresh-{self.tokens}",
                "scope": fortnox.SCOPES, "expires_in": 3600, "token_type": "bearer"})
        if path == "/3/companyinformation":
            return httpx.Response(200, json={"CompanyInformation": {
                "CompanyName": "Verkstaden AB", "OrganizationNumber": "556677-8899"}})
        if path == "/3/customers":
            page = int(request.url.params["page"])
            return httpx.Response(200, json={
                "MetaInformation": {"@TotalResources": 2, "@TotalPages": 2, "@CurrentPage": page},
                "Customers": [{"CustomerNumber": str(page), "Name": f"Kund {page}", "City": "Uppsala",
                               "ZipCode": "753 21", "Address1": "Kungsgatan 2"}]})
        if path == "/3/articles":
            return httpx.Response(200, json={"MetaInformation": {"@TotalPages": 1}, "Articles": [
                {"ArticleNumber": "FI-7", "Description": "Oljefilter", "Unit": "st", "SalesPrice": "145",
                 "PurchasePrice": "50", "QuantityInStock": 99}]})
        if path == "/3/invoices" and request.method == "POST":
            self.invoices.append(json.loads(request.content)["Invoice"])
            return httpx.Response(201, json={"Invoice": {"DocumentNumber": str(200 + len(self.invoices))}})
        if path.startswith("/3/invoices/"):
            return httpx.Response(200, json={"Invoice": {"Booked": True, "Balance": 0, "Total": 500}})
        return httpx.Response(404, json={"ErrorInformation": {"message": "Finns inte"}})


@pytest.fixture
def far(monkeypatch):
    fake = FakeFortnox()
    monkeypatch.setattr(settings, "FORTNOX_CLIENT_ID", "test-app")
    monkeypatch.setattr(settings, "FORTNOX_CLIENT_SECRET", "not-a-real-secret")
    monkeypatch.setattr(settings, "FORTNOX_REDIRECT_URL", "https://example.test/lagg-upp/fortnox")
    monkeypatch.setattr(settings, "INTEGRATION_SECRET_KEY", "only-for-these-tests-0123456789abcdef")
    monkeypatch.setattr(service, "new_client", fake.client)
    monkeypatch.setattr(fortnox.time, "sleep", lambda seconds: None)
    return fake


@pytest.fixture
def shop(client):
    return new_shop(client)


def connect(as_):
    url = ok(as_("admin").post("/workshop/economy/fortnox/connect"))["url"]
    query = {name: values[0] for name, values in parse_qs(urlparse(url).query).items()}
    return query, as_("admin").post("/workshop/economy/fortnox/finish",
                                    json={"code": "the-code", "state": query["state"]})


def invoiced(as_, users, **options) -> dict:
    order = finished_job(as_, users, **options)
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/approve"))
    ok(as_("office").post(f"/workshop/work-orders/{order['id']}/invoiced"))
    return order


def give_number(as_, number="100") -> None:
    for customer in as_("office").get("/workshop/customers").json():
        ok(as_("office").patch(f"/workshop/customers/{customer['id']}", json={"customer_number": number}))


def send(as_, *orders):
    return as_("office").post("/workshop/economy/fortnox/invoices",
                              json={"work_order_ids": [order["id"] for order in orders]})


def test_without_a_developer_account_it_is_not_connected(shop):
    _, _, as_ = shop
    assert ok(as_("office").get("/workshop/economy/fortnox"))["state"] == "not_configured"
    assert as_("admin").post("/workshop/economy/fortnox/connect").status_code == 503


def test_connecting_and_disconnecting(shop, far):
    _, _, as_ = shop
    assert ok(as_("office").get("/workshop/economy/fortnox"))["state"] == "not_connected"
    query, done = connect(as_)
    assert query["scope"] == fortnox.SCOPES and query["code_challenge_method"] == "S256"
    page = ok(done)
    assert (page["state"], page["company_name"]) == ("connected", "Verkstaden AB")
    form = parse_qs(far.requests[0].content.decode())
    assert fortnox.challenge(form["code_verifier"][0]) == query["code_challenge"]
    with TestingSessionLocal() as db:
        row = db.scalar(select(EconomyConnectionDB))
        # Nothing readable in the database, and nothing in the answer.
        assert "access-1" not in row.access_token and "refresh-1" not in row.refresh_token
    assert "access-1" not in done.text and "secret" not in done.text
    # The state is for one use.
    again = as_("admin").post("/workshop/economy/fortnox/finish", json={"code": "x", "state": query["state"]})
    assert again.status_code == 409
    assert as_("office").delete("/workshop/economy/fortnox").status_code == 403
    assert ok(as_("admin").delete("/workshop/economy/fortnox"))["state"] == "not_connected"
    assert audit(as_, "economy.disconnected")
    assert as_("lager").get("/workshop/economy/fortnox").status_code == 403


def test_a_refused_connection_is_never_shown_as_connected(shop, far):
    _, _, as_ = shop
    far.answers["/3/companyinformation"] = [httpx.Response(403, json={"ErrorInformation": {
        "message": "Saknar behörighet"}})]
    _, done = connect(as_)
    assert done.status_code == 502
    page = ok(as_("office").get("/workshop/economy/fortnox"))
    assert page["state"] == "not_connected"
    assert (page["events"][0]["error"], page["events"][0]["detail"]) == ("refused", "Saknar behörighet")


def test_an_order_becomes_one_draft(shop, far):
    _, users, as_ = shop
    part = make_part(as_, stock=10, price="100.00", number="BR-1")
    order = invoiced(as_, users, part=part)
    give_number(as_)
    connect(as_)
    [waiting] = ok(as_("office").get("/workshop/economy/fortnox"))["waiting"]
    assert waiting["order_number"] == order["order_number"] and waiting["problem"] is None
    [sent] = ok(send(as_, order))
    assert (sent["number"], sent["error"]) == ("201", None)
    [invoice] = far.invoices
    assert (invoice["CustomerNumber"], invoice["ExternalInvoiceReference1"]) == ("100", order["order_number"])
    row = next(row for row in invoice["InvoiceRows"] if row.get("ArticleNumber") == "BR-1")
    assert (row["DeliveredQuantity"], row["Price"]) == ("2", 100.0)
    # Not twice, neither to Fortnox nor in a file for the ERP.
    assert ok(send(as_, order)) == [] and len(far.invoices) == 1
    ok(as_("office").put("/workshop/integration/settings", json={
        "config": ok(as_("office").get("/workshop/integration/settings"))["config"],
        "export_invoices_from": "2020-01-01"}))
    assert ok(as_("office").get("/workshop/integration/invoices/pending"))["orders"] == []
    # Never booked or sent from here.
    assert not [path for path in far.paths() if path.endswith(("/bookkeep", "/email", "/print"))]
    page = ok(as_("office").post("/workshop/economy/fortnox/invoices/refresh"))
    assert page["invoices"][0]["state"] == "paid"


def test_an_order_that_is_not_invoiced_or_lacks_a_customer_number_is_not_sent(shop, far):
    _, users, as_ = shop
    connect(as_)
    done = finished_job(as_, users)
    assert ok(send(as_, done)) == []
    ok(as_("office").post(f"/workshop/work-orders/{done['id']}/approve"))
    # Approved but not invoiced here: still not sent.
    assert ok(send(as_, done)) == []
    ok(as_("office").post(f"/workshop/work-orders/{done['id']}/invoiced"))
    assert ok(send(as_, done))[0]["error"] in ("no_customer", "no_customer_number")
    assert far.invoices == []


def test_an_answer_that_never_comes_is_settled_by_hand(shop, far):
    _, users, as_ = shop
    order = invoiced(as_, users)
    give_number(as_)
    connect(as_)
    far.answers["/3/invoices"] = [httpx.ReadTimeout("slow")]
    assert ok(send(as_, order))[0]["error"] == "uncertain"
    # It is not sent again by itself: it may be there.
    assert ok(send(as_, order)) == []
    [row] = ok(as_("office").get("/workshop/economy/fortnox"))["invoices"]
    assert row["state"] == "uncertain"
    address = f"/workshop/economy/fortnox/invoices/{row['id']}/settle"
    assert ok(as_("office").post(address, json={"number": None}))["waiting"][0]["order_number"] == order["order_number"]
    assert ok(send(as_, order))[0]["number"] == "201"
    assert as_("office").post(address, json={"number": "7"}).status_code == 404


def test_a_refusal_leaves_the_order_waiting(shop, far):
    _, users, as_ = shop
    order = invoiced(as_, users)
    give_number(as_)
    connect(as_)
    far.answers["/3/invoices"] = [httpx.Response(400, json={"ErrorInformation": {"message": "Kunden finns inte"}})]
    [result] = ok(send(as_, order))
    assert (result["error"], result["detail"]) == ("refused", "Kunden finns inte")
    assert ok(send(as_, order))[0]["number"] == "201"


def test_tokens_are_renewed_and_a_dead_connection_ends(shop, far):
    _, _, as_ = shop
    connect(as_)
    with TestingSessionLocal() as db:
        db.execute(update(EconomyConnectionDB).values(token_expires_at=now() - timedelta(hours=1)))
        db.commit()
    ok(as_("office").post("/workshop/economy/fortnox/fetch/customers", json={}))
    assert far.tokens == 2 and far.requests[-1].headers["Authorization"] == "Bearer access-2"
    far.answers["/3/customers"] = [httpx.Response(401, json={"message": "unauthorized"})]
    assert as_("office").post("/workshop/economy/fortnox/fetch/customers", json={}).status_code == 502
    page = ok(as_("office").get("/workshop/economy/fortnox"))
    assert (page["state"], page["last_error"]) == ("not_connected", "not_authorized")
    assert as_("office").post("/workshop/economy/fortnox/fetch/customers", json={}).status_code == 409


def test_customers_and_articles_are_read_like_a_file(shop, far):
    _, _, as_ = shop
    connect(as_)
    # Busy twice, then all the pages.
    far.answers["/3/customers"] = [httpx.Response(429), httpx.Response(503)]
    check = ok(as_("office").post("/workshop/economy/fortnox/fetch/customers", json={}))
    assert (check["created"], check["saved"]) == (2, False)
    saved = ok(as_("office").post("/workshop/economy/fortnox/fetch/customers", json={"save": True}))
    assert saved["saved"]
    customers = {each["customer_number"]: each for each in as_("office").get("/workshop/customers").json()}
    assert customers["2"]["address"] == "Kungsgatan 2, 753 21 Uppsala"
    ok(as_("office").post("/workshop/economy/fortnox/fetch/parts", json={"save": True}))
    # Havra owns the balances: Fortnox's 99 are left alone.
    with TestingSessionLocal() as db:
        assert db.scalars(select(StockMovementDB.id)).all() == []
    runs = ok(as_("admin").get("/workshop/setup-import/runs"))
    assert {run["system"] for run in runs} == {"fortnox"}


def test_a_lost_key_means_connect_again(shop, far, monkeypatch):
    _, _, as_ = shop
    connect(as_)
    monkeypatch.setattr(settings, "INTEGRATION_SECRET_KEY", "another-key-0123456789abcdefghijklmn")
    assert as_("office").post("/workshop/economy/fortnox/fetch/customers", json={}).status_code == 409


def test_another_company_sees_nothing_of_it(client, far):
    _, users, first = new_shop(client)
    order = invoiced(first, users)
    give_number(first)
    connect(first)
    _, _, second = new_shop(client)
    assert ok(second("office").get("/workshop/economy/fortnox"))["state"] == "not_connected"
    connect(second)
    assert ok(send(second, order)) == [] and far.invoices == []
    ok(send(first, order))
    with TestingSessionLocal() as db:
        invoice = db.scalar(select(EconomyInvoiceDB))
    assert second("office").post(f"/workshop/economy/fortnox/invoices/{invoice.id}/settle",
                                 json={"number": "1"}).status_code == 404


def test_the_pace_stays_below_fortnox_limit():
    at, slept = [0.0], []

    def sleep(seconds):
        slept.append(seconds)
        at[0] += seconds

    pace = fortnox._Pace(lambda: at[0], sleep)
    for _ in range(60):
        pace.wait()
        at[0] += 0.01
    # 60 requests need at least two waits of most of five seconds.
    assert len(slept) >= 2 and at[0] >= 9
