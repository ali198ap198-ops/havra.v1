"""One-time codes by e-mail: a forgotten password and a new sign-in address."""

import re
import uuid

from datetime import timedelta

import pytest

from sqlalchemy import select, update

from conftest import TestingSessionLocal

from app.audit.models import AuditLogDB
from app.core.config import settings
from app.security import verification_service
from app.security.models import UserDB, VerificationCodeDB
from app.workshop import mail

from test_sessions import PASSWORD, bearer, login, make_tenant_user

NEW_PASSWORD = "Traktor-och-Skog-27"
EMAIL = "technician@example.com"


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    mail.OUTBOX.clear()
    yield mail.OUTBOX
    mail.OUTBOX.clear()


def ask(client, email=EMAIL):
    return client.post("/auth/password-reset", json={"email": email})


def confirm(client, code, email=EMAIL, password=NEW_PASSWORD):
    return client.post("/auth/password-reset/confirm", json={"email": email, "code": code, "new_password": password})


def code_in(message) -> str:
    code = re.match(r"(\d{6}) ", message["Subject"]).group(1)
    assert code in message.get_content()
    return code


def wrong(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


def signed_in(client, email=EMAIL, password=PASSWORD):
    return bearer(login(client, email, password).json()["access_token"])


def ask_change(client, headers, new_email="ny@example.com", password=PASSWORD):
    return client.post("/auth/email-change", headers=headers,
                       json={"new_email": new_email, "current_password": password})


def confirm_change(client, headers, code):
    return client.post("/auth/email-change/confirm", headers=headers, json={"code": code})


def audit_entries(action):
    with TestingSessionLocal() as db:
        return [entry.details for entry in db.scalars(select(AuditLogDB).where(AuditLogDB.action == action))]


# -------------------------
# Forgotten password
# -------------------------

def test_a_code_sets_a_new_password_and_signs_in(client, outbox):
    old = login(client).json()
    asked = ask(client, "  Technician@Example.com ")
    assert asked.status_code == 202
    assert asked.json() == {"expires_in_minutes": 15, "mode": "log"}
    [message] = outbox
    assert message["To"] == EMAIL

    done = confirm(client, code_in(message))
    assert done.status_code == 200
    assert client.get("/auth/me", headers=bearer(done.json()["access_token"])).json()["email"] == EMAIL
    assert login(client).status_code == 401
    assert login(client, password=NEW_PASSWORD).status_code == 200
    assert audit_entries("user.password_recovered") == [{"email": EMAIL}]
    # The owner is told, in case it was someone else.
    assert outbox[-1]["To"] == EMAIL and "har ändrats" in outbox[-1]["Subject"]
    assert old["access_token"] != done.json()["access_token"]


def test_a_reset_ends_other_sessions(client, outbox):
    login(client)
    old_cookie = client.cookies.get("faltkoll_refresh")
    ask(client)
    client.cookies.clear()
    confirm(client, code_in(outbox[0]))
    client.cookies.clear()
    client.cookies.set("faltkoll_refresh", old_cookie, path="/auth")
    assert client.post("/auth/refresh").status_code == 401


def test_a_reset_clears_the_login_pause(client, outbox):
    for _ in range(settings.LOGIN_MAX_FAILURES_PER_EMAIL):
        login(client, password="fel")
    assert login(client).status_code == 429
    ask(client)
    assert confirm(client, code_in(outbox[0])).status_code == 200
    assert login(client, password=NEW_PASSWORD).status_code == 200


def test_an_unknown_or_inactive_address_gets_the_same_answers_but_no_mail(client, outbox):
    inactive, user_id, _ = make_tenant_user()
    with TestingSessionLocal() as db:
        db.execute(update(UserDB).where(UserDB.id == user_id).values(is_active=False))
        db.commit()
    closed, _, _ = make_tenant_user(active_tenant=False)
    known = [ask(client) for _ in range(4)]
    outbox.clear()
    for address in ("ingen@example.com", inactive, closed):
        answers = [ask(client, address) for _ in range(4)]
        assert [a.status_code for a in answers] == [a.status_code for a in known] == [202, 202, 202, 429]
        assert [a.json() for a in answers] == [a.json() for a in known]
        refused = confirm(client, "000000", email=address)
        assert (refused.status_code, refused.json()) == (400, confirm(client, "000000").json())
    assert not outbox


def test_a_code_works_once(client, outbox):
    ask(client)
    code = code_in(outbox[0])
    assert confirm(client, code).status_code == 200
    assert confirm(client, code, password="Ett-annat-ord-9").status_code == 400


def test_a_newer_code_replaces_the_older(client, outbox):
    ask(client)
    ask(client)
    first, second = (code_in(message) for message in outbox)
    if first != second:
        assert confirm(client, first).status_code == 400
    assert confirm(client, second).status_code == 200


def test_an_expired_code_is_refused(client, outbox):
    ask(client)
    with TestingSessionLocal() as db:
        db.execute(update(VerificationCodeDB).values(expires_at=verification_service._now() - timedelta(seconds=1)))
        db.commit()
    assert confirm(client, code_in(outbox[0])).status_code == 400


def test_five_wrong_guesses_stop_the_code(client, outbox):
    ask(client)
    code = code_in(outbox[0])
    for _ in range(verification_service.MAX_ATTEMPTS):
        assert confirm(client, wrong(code)).status_code == 400
    assert confirm(client, code).status_code == 400


def test_a_weak_password_does_not_use_up_the_code(client, outbox):
    ask(client)
    code = code_in(outbox[0])
    assert confirm(client, code, password="kort").status_code == 422
    # Pasted with a space in the middle.
    assert confirm(client, f" {code[:3]} {code[3:]}").status_code == 200


def test_only_so_many_codes_per_ip_address(client, monkeypatch):
    monkeypatch.setattr(verification_service, "MAX_PER_IP", ((timedelta(hours=1), 2),))
    assert ask(client, "a@example.com").status_code == 202
    assert ask(client, "b@example.com").status_code == 202
    refused = ask(client, "c@example.com")
    assert refused.status_code == 429
    assert 0 < int(refused.headers["Retry-After"]) <= 3601


def test_the_code_itself_is_not_stored(client, outbox):
    ask(client)
    with TestingSessionLocal() as db:
        row = db.scalar(select(VerificationCodeDB))
        assert code_in(outbox[0]) not in (row.code_hash, row.email)
        assert len(row.code_hash) == 64


def test_without_mail_in_production_the_app_says_so(client, monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    for address in (EMAIL, "ingen@example.com"):
        assert ask(client, address).status_code == 503


# -------------------------
# A new address
# -------------------------

def test_the_address_changes_once_the_code_is_entered(client, outbox):
    headers = signed_in(client)
    assert ask_change(client, headers, "Ny@Example.com").status_code == 202
    [message] = outbox
    assert message["To"] == "ny@example.com"
    assert client.get("/auth/me", headers=headers).json()["email"] == EMAIL

    done = confirm_change(client, headers, code_in(message))
    assert done.status_code == 200
    assert client.get("/auth/me", headers=bearer(done.json()["access_token"])).json()["email"] == "ny@example.com"
    assert login(client).status_code == 401
    assert login(client, "ny@example.com").status_code == 200
    assert audit_entries("user.email_changed") == [{"from": EMAIL, "to": "ny@example.com"}]
    # The old address is told where the account went.
    assert outbox[-1]["To"] == EMAIL and "ny@example.com" in outbox[-1].get_content()


def test_the_current_password_is_needed_and_wrong_ones_are_throttled(client, outbox):
    headers = signed_in(client)
    for _ in range(settings.LOGIN_MAX_FAILURES_PER_EMAIL):
        assert ask_change(client, headers, password="fel").status_code == 403
    assert ask_change(client, headers).status_code == 429
    assert not outbox


def test_an_address_in_use_or_unchanged_is_refused(client, outbox):
    other, _, _ = make_tenant_user()
    headers = signed_in(client)
    assert ask_change(client, headers, other.upper()).status_code == 409
    assert ask_change(client, headers, EMAIL).status_code == 422
    assert not outbox


def test_an_address_taken_meanwhile_is_refused(client, outbox):
    headers = signed_in(client)
    ask_change(client, headers)
    make_tenant_user(email="ny@example.com")
    assert confirm_change(client, headers, code_in(outbox[0])).status_code == 409


def test_only_so_many_new_addresses_per_user(client):
    headers = signed_in(client)
    answers = [ask_change(client, headers, f"{uuid.uuid4().hex}@example.com").status_code for _ in range(4)]
    assert answers == [202, 202, 202, 429]


def test_the_code_belongs_to_the_user_and_the_purpose(client, outbox):
    other, _, _ = make_tenant_user()
    headers = signed_in(client)
    ask_change(client, headers)
    code = code_in(outbox[0])
    assert confirm_change(client, signed_in(client, other), code).status_code == 400
    assert confirm(client, code, email="ny@example.com").status_code == 400
    assert confirm(client, code).status_code == 400
    assert confirm_change(client, headers, code).status_code == 200


def test_changing_the_password_stops_a_waiting_code(client, outbox):
    headers = signed_in(client)
    ask_change(client, headers)
    changed = client.post("/auth/password", headers=headers,
                          json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert "har ändrats" in outbox[-1]["Subject"]
    assert confirm_change(client, bearer(changed.json()["access_token"]), code_in(outbox[0])).status_code == 400


def test_changing_the_address_needs_a_session(client):
    assert ask_change(client, {}).status_code == 401
    assert confirm_change(client, {}, "123456").status_code == 401
