"""Fortnox, by its published documentation (read 2026-12-29):

- https://www.fortnox.se/developer/authorization: OAuth2 authorization code
  flow with PKCE (S256). The code lives 10 minutes, the access token 1 hour
  and the refresh token 45 days; each refresh gives a new refresh token.
- .../guides-and-good-to-know/scopes: article, companyinformation, customer
  and invoice. Invoice needs the licence Order or Kundfaktura.
- .../guides-and-good-to-know/rate-limits-for-fortnox-api: 25 requests per
  5 seconds and connection, then HTTP 429.
- https://api.fortnox.se/apidocs: /3/companyinformation, /3/customers,
  /3/articles and /3/invoices, 1-500 records a page.

It has been tested against answers written after that documentation, never
against Fortnox itself: that needs a developer account (FORTNOX_CLIENT_ID).
"""

import base64
import hashlib
import threading
import time

from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import urlencode

import httpx

from app.workshop.economy.adapter import (
    Busy,
    EconomyError,
    InvoiceDraft,
    InvoiceState,
    NotAuthorized,
    Refused,
    Tokens,
    Uncertain,
)


AUTH_URL = "https://apps.fortnox.se/oauth-v1/auth"
TOKEN_URL = "https://apps.fortnox.se/oauth-v1/token"
API_URL = "https://api.fortnox.se/3"
SCOPES = "companyinformation customer article invoice"
TIMEOUT = 20.0
PAGE = 500
MAX_PAGES = 100
# 25 requests per 5 seconds: one fewer, for clocks that differ.
REQUESTS, PERIOD = 24, 5.0
READ_TRIES = 4


def challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def authorize_url(client_id: str, redirect_url: str, state: str, verifier: str) -> str:
    return f"{AUTH_URL}?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_url, "scope": SCOPES, "state": state,
        "access_type": "offline", "response_type": "code",
        "code_challenge": challenge(verifier), "code_challenge_method": "S256",
    })


def _said(response: httpx.Response) -> str:
    """The error in Fortnox's words: {"ErrorInformation": {"message": ...}}
    or OAuth's {"error_description": ...}."""
    try:
        body = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    if isinstance(body, dict):
        about = body.get("ErrorInformation")
        if isinstance(about, dict):
            return str(about.get("message") or about.get("Message") or f"HTTP {response.status_code}")
        return str(body.get("error_description") or body.get("error") or f"HTTP {response.status_code}")
    return f"HTTP {response.status_code}"


def _tokens(client: httpx.Client, client_id: str, client_secret: str, form: dict[str, str]) -> Tokens:
    try:
        response = client.post(TOKEN_URL, data=form, auth=(client_id, client_secret), timeout=TIMEOUT)
    except httpx.HTTPError as error:
        raise Busy(type(error).__name__) from error
    if response.status_code >= 500 or response.status_code == 429:
        raise Busy(_said(response))
    if response.status_code != 200:
        raise NotAuthorized(_said(response))
    body = response.json()
    return Tokens(
        access_token=body["access_token"], refresh_token=body["refresh_token"],
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=int(body.get("expires_in", 3600))),
        scopes=str(body.get("scope", "")),
    )


def exchange_code(client: httpx.Client, client_id: str, client_secret: str, redirect_url: str, code: str,
                  verifier: str) -> Tokens:
    return _tokens(client, client_id, client_secret, {
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_url, "code_verifier": verifier,
    })


def refresh(client: httpx.Client, client_id: str, client_secret: str, refresh_token: str) -> Tokens:
    return _tokens(client, client_id, client_secret,
                   {"grant_type": "refresh_token", "refresh_token": refresh_token})


class _Pace:
    """Waits before a request that would be one too many."""

    def __init__(self, clock: Callable[[], float], sleep: Callable[[float], None]) -> None:
        self.clock, self.sleep = clock, sleep
        self.sent: deque[float] = deque()
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            at = self.clock()
            while self.sent and at - self.sent[0] >= PERIOD:
                self.sent.popleft()
            if len(self.sent) >= REQUESTS:
                self.sleep(PERIOD - (at - self.sent[0]))
                self.sent.popleft()
            self.sent.append(self.clock())


def _text(value) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def _number(value: Decimal) -> str:
    return format(value.normalize(), "f") if value else "0"


class Fortnox:
    system = "fortnox"

    def __init__(self, client: httpx.Client, access_token: str, *, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.client, self.token, self.sleep = client, access_token, sleep
        self.pace = _Pace(clock, sleep)

    def _send(self, method: str, path: str, **options) -> dict:
        self.pace.wait()
        response = self.client.request(
            method, f"{API_URL}/{path}", timeout=TIMEOUT,
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/json"}, **options)
        if response.status_code == 429:
            raise Busy("429")
        if response.status_code == 401:
            raise NotAuthorized(_said(response))
        if response.status_code >= 500:
            # A read can be made again; what a write did is not known.
            raise Uncertain(_said(response)) if method != "GET" else Busy(_said(response))
        if response.status_code >= 400:
            raise Refused(_said(response))
        try:
            body = response.json()
        except ValueError as error:
            raise Uncertain("Unreadable answer") from error
        return body

    def _get(self, path: str, **params) -> dict:
        """Reads are tried again when Fortnox is busy, after 1, 2 and 4
        seconds."""
        for attempt in range(READ_TRIES):
            try:
                return self._send("GET", path, params=params or None)
            except (Busy, httpx.HTTPError) as error:
                if attempt == READ_TRIES - 1:
                    raise error if isinstance(error, EconomyError) else Busy(type(error).__name__) from error
                self.sleep(2.0 ** attempt)
        raise AssertionError("unreachable")

    def _pages(self, path: str, name: str) -> list[dict]:
        records: list[dict] = []
        for page in range(1, MAX_PAGES + 1):
            body = self._get(path, limit=PAGE, page=page)
            records += body.get(name) or []
            if page >= int((body.get("MetaInformation") or {}).get("@TotalPages", 1)):
                break
        return records

    def company(self) -> tuple[str, str]:
        about = self._get("companyinformation").get("CompanyInformation") or {}
        return str(about.get("CompanyName") or ""), str(about.get("OrganizationNumber") or "")

    def customers(self) -> list[dict[str, str | None]]:
        return [{
            "Kundnummer": _text(each.get("CustomerNumber")), "Namn": _text(each.get("Name")),
            "Organisationsnummer": _text(each.get("OrganisationNumber")), "Adress": _text(each.get("Address1")),
            "Postnummer": _text(each.get("ZipCode")), "Ort": _text(each.get("City")),
            "Telefon": _text(each.get("Phone")), "E-post": _text(each.get("Email")),
        } for each in self._pages("customers", "Customers")]

    def articles(self) -> list[dict[str, str | None]]:
        return [{
            "Artikelnummer": _text(each.get("ArticleNumber")), "Benämning": _text(each.get("Description")),
            "Enhet": _text(each.get("Unit")), "Utpris": _text(each.get("SalesPrice")),
            "Inpris": _text(each.get("PurchasePrice")), "Streckkod": _text(each.get("EAN")),
        } for each in self._pages("articles", "Articles")]

    def create_draft(self, draft: InvoiceDraft) -> str:
        rows = []
        for line in draft.lines:
            row: dict = {"Description": line.description[:255], "DeliveredQuantity": _number(line.quantity),
                         "Price": float(line.unit_price)}
            if line.article_number:
                row["ArticleNumber"] = line.article_number
            if line.unit:
                row["Unit"] = line.unit
            if line.discount_percent:
                row["Discount"], row["DiscountType"] = float(line.discount_percent), "PERCENT"
            rows.append(row)
        body = {"Invoice": {
            "CustomerNumber": draft.customer_number, "InvoiceDate": draft.invoice_date.isoformat(),
            "ExternalInvoiceReference1": draft.reference, "VATIncluded": False, "InvoiceRows": rows,
        }}
        try:
            # Sent once: a second try could give the customer two invoices.
            answer = self._send("POST", "invoices", json=body)
        except httpx.ConnectError as error:
            raise Busy(type(error).__name__) from error
        except httpx.HTTPError as error:
            raise Uncertain(type(error).__name__) from error
        number = _text((answer.get("Invoice") or {}).get("DocumentNumber"))
        if number is None:
            raise Uncertain("No invoice number in the answer")
        return number

    def invoice_state(self, number: str) -> InvoiceState:
        invoice = self._get(f"invoices/{number}").get("Invoice") or {}
        booked = invoice.get("Booked") is True
        if invoice.get("Cancelled") is True:
            return InvoiceState(number, "cancelled")
        if booked and Decimal(str(invoice.get("Balance") or 0)) == 0 and Decimal(str(invoice.get("Total") or 0)) > 0:
            return InvoiceState(number, "paid")
        return InvoiceState(number, "booked" if booked else "draft")
