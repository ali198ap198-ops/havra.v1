"""One-time codes by e-mail: a forgotten password, and a new sign-in address.

A code has six digits, works for CODE_MINUTES and for MAX_ATTEMPTS guesses,
and only once; a newer code replaces it. Only an HMAC of it is stored, keyed
with the server's secret, since a plain hash of six digits is quickly
reversed by whoever reads the table.

Nobody learns from here whether an address has an account: a request for an
unknown (or deactivated) address is stored, counted and answered like any
other, only without a mail, and the mail is sent after the answer so the
time does not tell either.
"""

import hashlib
import hmac
import logging
import secrets
import uuid

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import AuditAction, record
from app.core.config import settings
from app.security.models import UserDB, VerificationCodeDB
from app.security.password import hash_password
from app.security.session_service import (
    IssuedSession,
    account_is_usable,
    normalize_email,
    session_service,
)
from app.workshop import mail

logger = logging.getLogger(__name__)

PASSWORD_RESET = "password_reset"
EMAIL_CHANGE = "email_change"

CODE_MINUTES = 15
MAX_ATTEMPTS = 5
# Codes asked for, before a pause: per address (and, for a new address, per
# user) and per IP address.
MAX_PER_ADDRESS = ((timedelta(minutes=15), 3), (timedelta(days=1), 10))
MAX_PER_IP = ((timedelta(hours=1), 20),)
RETENTION = timedelta(days=1)

SENDER = settings.APP_NAME


class CodeThrottled(Exception):
    def __init__(self, retry_after_seconds: int):
        super().__init__("Too many codes requested")
        self.retry_after_seconds = retry_after_seconds


class CodeInvalid(Exception):
    """Wrong, expired, used or replaced code, or too many guesses."""


class EmailTaken(Exception):
    """Another account signs in with the address."""


@dataclass
class EmailChanged:
    issued: IssuedSession
    old_email: str


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash_code(row_id: uuid.UUID, code: str) -> str:
    # The row's id is part of it, so equal codes have different hashes.
    return hmac.new(
        settings.JWT_SECRET_KEY.encode(), f"verification-code:{row_id}:{code}".encode(), hashlib.sha256,
    ).hexdigest()


def _throttle(db: Session, condition, limits) -> None:
    for window, limit in limits:
        recent = db.scalars(
            select(VerificationCodeDB.created_at)
            .where(condition, VerificationCodeDB.created_at > _now() - window)
            .order_by(VerificationCodeDB.created_at.desc())
            .limit(limit)
        ).all()
        if len(recent) >= limit:
            # Free again when the oldest of the last `limit` leaves the window.
            raise CodeThrottled(max(1, int((recent[-1] + window - _now()).total_seconds()) + 1))


def _create(db: Session, *, purpose: str, email: str, user: UserDB | None, ip_address: str) -> str:
    """A new code for `email`; earlier ones for the same thing stop working.
    The caller commits."""
    db.execute(delete(VerificationCodeDB).where(VerificationCodeDB.created_at < _now() - RETENTION))

    same_address = VerificationCodeDB.email == email
    limited = email
    if purpose == EMAIL_CHANGE and user is not None:
        same_address = or_(same_address, VerificationCodeDB.user_id == user.id)
        limited = str(user.id)
    # Requests for the same address (or from the same user) wait for each
    # other, so that many at once cannot pass the limit together.
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"{purpose}:{limited}"))))
    _throttle(db, (VerificationCodeDB.purpose == purpose) & same_address, MAX_PER_ADDRESS)
    _throttle(db, VerificationCodeDB.ip_address == ip_address, MAX_PER_IP)

    replaced = VerificationCodeDB.user_id == user.id if user is not None else VerificationCodeDB.email == email
    db.execute(
        update(VerificationCodeDB)
        .where(VerificationCodeDB.purpose == purpose, replaced, VerificationCodeDB.used_at.is_(None))
        .values(used_at=_now())
    )

    code = f"{secrets.randbelow(1_000_000):06d}"
    row_id = uuid.uuid4()
    db.add(VerificationCodeDB(
        id=row_id, purpose=purpose, email=email, user_id=user.id if user is not None else None,
        code_hash=_hash_code(row_id, code), ip_address=ip_address,
        expires_at=_now() + timedelta(minutes=CODE_MINUTES),
    ))
    return code


def _use(db: Session, condition, code: str) -> VerificationCodeDB:
    """The unused code row that `code` opens, marked as used. A wrong guess
    is counted and committed; the row is locked, so guesses sent at the
    same moment are counted one by one."""
    row = db.scalar(
        select(VerificationCodeDB)
        .where(condition, VerificationCodeDB.used_at.is_(None))
        .order_by(VerificationCodeDB.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if row is None or row.expires_at <= _now() or row.attempts >= MAX_ATTEMPTS:
        raise CodeInvalid()
    if not hmac.compare_digest(row.code_hash, _hash_code(row.id, code)):
        row.attempts += 1
        db.commit()
        raise CodeInvalid()
    row.used_at = _now()
    return row


def _message(to: str, subject: str, *paragraphs: str) -> EmailMessage:
    return mail.build(
        sender_name=SENDER, reply_to=None, to=[to], subject=subject,
        text="\n\n".join(["Hej!", *paragraphs, "Med vänliga hälsningar", SENDER]),
    )


def deliver(message: EmailMessage) -> None:
    """Send after the answer has gone. Nobody waits for the result, so a
    failure is only logged (mail.send does that)."""
    try:
        mail.send(message)
    except HTTPException:
        logger.warning("An account e-mail could not be sent")


def request_password_reset(db: Session, email: str, ip_address: str) -> EmailMessage | None:
    """The mail to send, or None when the address has no usable account."""
    email = normalize_email(email)
    try:
        user = db.scalar(select(UserDB).where(UserDB.email == email))
        if user is not None and not account_is_usable(db, user):
            user = None
        code = _create(db, purpose=PASSWORD_RESET, email=email, user=user, ip_address=ip_address)
        db.commit()
    except Exception:
        db.rollback()
        raise
    if user is None:
        return None
    return _message(
        email, f"{code} är din kod till {settings.APP_NAME}",
        f"Skriv in koden {code} i appen för att välja ett nytt lösenord. Den gäller i {CODE_MINUTES} minuter.",
        "Lämna aldrig ut koden till någon. Har du inte bett om den kan du strunta i det här mejlet, "
        "ditt lösenord är oförändrat.",
    )


def reset_password(db: Session, email: str, code: str, new_password: str) -> IssuedSession:
    """Set the password with a code, end every session and start a new one."""
    email = normalize_email(email)
    try:
        row = _use(
            db, (VerificationCodeDB.purpose == PASSWORD_RESET) & (VerificationCodeDB.email == email), code,
        )
        user = db.get(UserDB, row.user_id) if row.user_id is not None else None
        # The account may have been closed, or its address changed, since.
        if user is None or user.email != email or not account_is_usable(db, user):
            raise CodeInvalid()
        user.hashed_password = hash_password(new_password)
        record(db, AuditAction.USER_PASSWORD_RECOVERED, tenant_id=user.tenant_id, actor_id=user.id,
               entity_type="user", entity_id=user.id, details={"email": user.email})
        issued = session_service.start_after_verification(db, user, row.ip_address)
        db.commit()
        return issued
    except Exception:
        db.rollback()
        raise


def password_changed_notice(email: str) -> EmailMessage:
    return _message(
        email, f"Ditt lösenord till {settings.APP_NAME} har ändrats",
        "Lösenordet till ditt konto har precis ändrats, och alla andra enheter har loggats ut.",
        "Var det inte du? Välj \"Glömt lösenordet?\" på inloggningssidan och sätt ett nytt direkt, "
        "och säg till den som är administratör hos er.",
    )


def request_email_change(db: Session, user: UserDB, new_email: str, ip_address: str) -> EmailMessage:
    """The mail with the code, to the new address. The caller has checked
    the user's password."""
    new_email = normalize_email(new_email)
    try:
        code = _create(db, purpose=EMAIL_CHANGE, email=new_email, user=user, ip_address=ip_address)
        # Counted against the limits also when the address is taken, so the
        # answer cannot be used to look up many addresses.
        db.commit()
    except Exception:
        db.rollback()
        raise
    if _taken(db, new_email, user.id):
        raise EmailTaken()
    return _message(
        new_email, f"{code} är din kod till {settings.APP_NAME}",
        f"Skriv in koden {code} i appen för att börja logga in med {new_email}. Den gäller i {CODE_MINUTES} minuter.",
        "Lämna aldrig ut koden till någon. Har du inte bett om den kan du strunta i det här mejlet.",
    )


def _taken(db: Session, email: str, user_id: uuid.UUID) -> bool:
    return db.scalar(select(UserDB.id).where(UserDB.email == email, UserDB.id != user_id)) is not None


def change_email(db: Session, user: UserDB, code: str) -> EmailChanged:
    """Sign in with the address the code was sent to from now on. Every
    other session ends."""
    try:
        row = _use(
            db, (VerificationCodeDB.purpose == EMAIL_CHANGE) & (VerificationCodeDB.user_id == user.id), code,
        )
        if _taken(db, row.email, user.id):
            raise EmailTaken()
        old_email, user.email = user.email, row.email
        record(db, AuditAction.USER_EMAIL_CHANGED, tenant_id=user.tenant_id, actor_id=user.id,
               entity_type="user", entity_id=user.id, details={"from": old_email, "to": user.email})
        issued = session_service.restart(db, user)
        db.commit()
        return EmailChanged(issued=issued, old_email=old_email)
    except IntegrityError:
        # Someone took the address at the same moment.
        db.rollback()
        raise EmailTaken() from None
    except Exception:
        db.rollback()
        raise


def email_changed_notice(old_email: str, new_email: str) -> EmailMessage:
    return _message(
        old_email, f"Din e-postadress i {settings.APP_NAME} har ändrats",
        f"Ditt konto loggar nu in med {new_email} i stället för den här adressen.",
        "Var det inte du? Kontakta genast den som är administratör hos er.",
    )
