"""What Havra needs from an economy system, whichever it is.

A system is one class with these methods (fortnox.py is the first). The
service (service.py) decides what is sent and keeps the history; it never
asks a system to book, send or credit an invoice: the drafts are looked
through and sent by a person in the economy system.
"""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Protocol


class EconomyError(Exception):
    """The system could not do it. `code` is shown in Swedish by the app;
    `detail` is the system's own words, without secrets."""

    code = "failed"

    def __init__(self, detail: str = ""):
        super().__init__(detail)
        self.detail = detail[:500]


class NotAuthorized(EconomyError):
    """The connection is no longer valid: connect again."""

    code = "not_authorized"


class Refused(EconomyError):
    """The system read the request and said no: nothing was saved there."""

    code = "refused"


class Busy(EconomyError):
    """Too many requests, or the system is down: nothing was saved there."""

    code = "busy"


class Uncertain(EconomyError):
    """The answer never came: it may or may not have been saved there."""

    code = "uncertain"


@dataclass(frozen=True)
class Tokens:
    access_token: str
    refresh_token: str
    expires_at: datetime
    scopes: str


@dataclass(frozen=True)
class DraftLine:
    description: str
    quantity: Decimal
    unit: str | None
    # Before the discount, without VAT.
    unit_price: Decimal
    discount_percent: Decimal
    article_number: str | None


@dataclass(frozen=True)
class InvoiceDraft:
    reference: str
    customer_number: str
    invoice_date: date
    lines: list[DraftLine] = field(default_factory=list)


@dataclass(frozen=True)
class InvoiceState:
    number: str
    state: Literal["draft", "booked", "paid", "cancelled"]


class EconomySystem(Protocol):
    system: str

    def company(self) -> tuple[str, str]:
        """The connected company's name and organisation number: proof that
        the connection works."""
        ...

    def customers(self) -> list[dict[str, str | None]]:
        """Every active customer, by the import's column titles."""
        ...

    def articles(self) -> list[dict[str, str | None]]:
        """Every active article, by the import's column titles. Never its
        stock: Havra owns the balances."""
        ...

    def create_draft(self, draft: InvoiceDraft) -> str:
        """An unbooked invoice; returns its number."""
        ...

    def invoice_state(self, number: str) -> InvoiceState:
        ...
