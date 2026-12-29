"""When two customers or two machines are the same one.

A name alone does not say so: two companies may share it. What does is the
organisation number, and for a machine the registration number, however they
are written. So:

- the same organisation number and name: the customer exists already, unless
  the two have different customer numbers in the ERP (one company, two
  accounts), which is asked about;
- the same organisation number with another name, or the same name while one
  of them lacks an organisation number: asked about, since it may be either;
- the same name with different organisation numbers: two customers;
- the same registration number on two active machines: refused.
"""

import re
import unicodedata
import uuid

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.workshop.common import conflict
from app.workshop.models import CustomerDB, MachineDB


CUSTOMER_EXISTS = "The customer already exists: {customer}"
# Saved anyway with allow_similar.
CUSTOMER_SIMILAR = "There may already be such a customer: {customer}"
REGISTRATION_EXISTS = "The registration number already exists: {machine}"

_COMPANY_FORMS = {"ab", "aktiebolag", "aktiebolaget", "hb", "handelsbolag", "kb", "kommanditbolag", "publ"}


def org_key(value: str | None) -> str | None:
    """The organisation number without what is only a way of writing it:
    "556677-8899", "16556677-8899" and "SE556677889901" are the same."""
    key = re.sub(r"[^0-9A-Z]", "", (value or "").upper())
    if re.fullmatch(r"SE\d{12}", key):
        return key[2:12]
    if re.fullmatch(r"(16|18|19|20)\d{10}", key):
        return key[2:]
    return key if any(character.isdigit() for character in key) else None


def name_key(value: str | None) -> str:
    """The name without case, punctuation, spacing and company form."""
    text = unicodedata.normalize("NFKC", value or "").casefold()
    words = re.findall(r"\w+", text)
    return " ".join([word for word in words if word not in _COMPANY_FORMS] or words)


def registration_key(value: str | None) -> str | None:
    """"abc 123" and "ABC-123" are the same. Without a digit it is no
    registration number ("saknas", "-")."""
    key = re.sub(r"[\W_]", "", (value or "").upper())
    return key if any(character.isdigit() for character in key) else None


def claim_registry(db: Session, tenant_id: uuid.UUID) -> None:
    """One at a time per company, until the transaction ends: two people
    adding the same customer at once must not both find nothing."""
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(f"registry:{tenant_id}", 0))))


def _described(customer: CustomerDB) -> str:
    details = [
        f"kundnr {customer.customer_number}" if customer.customer_number else None,
        f"org.nr {customer.org_number}" if customer.org_number else None,
        "arkiverad" if customer.archived_at is not None else None,
    ]
    details = [detail for detail in details if detail]
    return f"{customer.name} ({', '.join(details)})" if details else customer.name


def check_customer(db: Session, tenant_id: uuid.UUID, *, name: str, org_number: str | None,
                   customer_number: str | None, allow_similar: bool, other_than: uuid.UUID | None = None) -> None:
    claim_registry(db, tenant_id)
    org, called = org_key(org_number), name_key(name)
    similar = None
    for other in db.scalars(select(CustomerDB).where(CustomerDB.tenant_id == tenant_id).order_by(CustomerDB.name)):
        if other.id == other_than:
            continue
        their_org = org_key(other.org_number)
        same_org = org is not None and org == their_org
        same_name = called == name_key(other.name)
        two_accounts = bool(customer_number and other.customer_number)
        if same_org and same_name and not two_accounts:
            raise conflict(CUSTOMER_EXISTS.format(customer=_described(other)))
        if same_org or (same_name and (org is None or their_org is None)):
            similar = similar or other
    if similar is not None and not allow_similar:
        raise conflict(CUSTOMER_SIMILAR.format(customer=_described(similar)))


def check_registration(db: Session, tenant_id: uuid.UUID, registration_number: str | None,
                       other_than: uuid.UUID | None = None) -> None:
    key = registration_key(registration_number)
    if key is None:
        return
    claim_registry(db, tenant_id)
    for other in db.scalars(select(MachineDB).where(
        MachineDB.tenant_id == tenant_id, MachineDB.archived_at.is_(None),
        MachineDB.registration_number.is_not(None),
    )):
        if other.id != other_than and registration_key(other.registration_number) == key:
            raise _registration_taken(other)


def _registration_taken(machine: MachineDB) -> HTTPException:
    return conflict(REGISTRATION_EXISTS.format(machine=f"{machine.machine_number} {machine.model}"))


def same_customer(values: dict, candidates_by_name: list[CustomerDB], customers: list[CustomerDB],
                  taken: set) -> CustomerDB | None:
    """The customer that a row of an imported file without a known customer
    number is about: the one with its organisation number, else the only one
    of its name that does not have another organisation number."""
    org, number = org_key(values.get("org_number")), values.get("customer_number")

    def free(customer: CustomerDB) -> bool:
        return customer.id not in taken and (not number or not customer.customer_number)

    if org is not None:
        found = [item for item in customers if free(item) and org_key(item.org_number) == org]
        same_name = [item for item in found if name_key(item.name) == name_key(values.get("name"))]
        if len(same_name or found) == 1:
            return (same_name or found)[0]
    found = [item for item in candidates_by_name
             if free(item) and (org is None or org_key(item.org_number) in (None, org))]
    return found[0] if len(found) == 1 else None
