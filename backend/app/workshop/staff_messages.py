"""Meddelanden: messages between the people in the company.

There is one thread for the whole workshop ("alla") and one per colleague.
The workshop's thread is seen by everyone who may write (all roles but the
viewer); a thread with a colleague only by the two of them. Nobody else can
read it in the app, not the administrator either.

A message from someone else is unread until the thread is opened: opening
it moves the reader's mark (staff_message_reads) to the last message. A
new colleague does not get the workshop's older messages as unread.
"""

import uuid

from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.security.models import UserDB
from app.security.permissions import Permission, UserRole, has_permission
from app.workshop.common import commit, conflict, not_found, now
from app.workshop.dependencies import WorkshopActor
from app.workshop.models import StaffMessageDB, StaffMessageReadDB


EVERYONE = "alla"
# At most this many of a thread's latest messages are shown.
SHOWN = 200
NOT_YOURSELF = "You cannot write to yourself"
RECIPIENT_INACTIVE = "The account is deactivated and cannot get messages"

_WRITERS = [role.value for role in UserRole
            if role != UserRole.PLATFORM_ADMIN and has_permission(role, Permission.SEND_MESSAGES)]


def _peer(db: Session, actor: WorkshopActor, thread: str) -> UserDB | None:
    """The colleague of a thread, or None for the whole workshop. 404 for
    someone outside the company or who cannot have messages."""
    if thread == EVERYONE:
        return None
    try:
        user_id = uuid.UUID(thread)
    except ValueError as error:
        raise not_found("Thread") from error
    if user_id == actor.user_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=NOT_YOURSELF)
    user = db.scalar(select(UserDB).where(UserDB.id == user_id, UserDB.tenant_id == actor.tenant_id))
    if user is None or not (user.role in _WRITERS or _talked(db, actor, user_id)):
        raise not_found("Thread")
    return user


def _between(actor: WorkshopActor, peer_id: uuid.UUID | None):
    if peer_id is None:
        return and_(StaffMessageDB.tenant_id == actor.tenant_id, StaffMessageDB.recipient_id.is_(None))
    return and_(
        StaffMessageDB.tenant_id == actor.tenant_id,
        or_(
            and_(StaffMessageDB.sender_id == actor.user_id, StaffMessageDB.recipient_id == peer_id),
            and_(StaffMessageDB.sender_id == peer_id, StaffMessageDB.recipient_id == actor.user_id),
        ),
    )


def _talked(db: Session, actor: WorkshopActor, peer_id: uuid.UUID) -> bool:
    return db.scalar(select(StaffMessageDB.id).where(_between(actor, peer_id)).limit(1)) is not None


def _message(message: StaffMessageDB, actor: WorkshopActor, senders: dict[uuid.UUID, str]) -> dict:
    return {"id": message.id, "mine": message.sender_id == actor.user_id, "sender": senders.get(message.sender_id),
            "text": message.text, "created_at": message.created_at}


def threads(db: Session, actor: WorkshopActor) -> list[dict]:
    """The workshop's thread first, then the colleagues: the latest message
    first, then those never written to by address."""
    people = list(db.scalars(select(UserDB).where(UserDB.tenant_id == actor.tenant_id)))
    emails = {person.id: person.email for person in people}
    me = next((person for person in people if person.id == actor.user_id), None)
    joined = me.created_at if me is not None else None
    reads = dict(db.execute(select(StaffMessageReadDB.thread, StaffMessageReadDB.read_at).where(
        StaffMessageReadDB.tenant_id == actor.tenant_id, StaffMessageReadDB.user_id == actor.user_id)).all())

    def entry(peer: UserDB | None) -> dict:
        key = EVERYONE if peer is None else str(peer.id)
        mine = _between(actor, peer.id if peer else None)
        last = db.scalar(select(StaffMessageDB).where(mine).order_by(StaffMessageDB.created_at.desc()).limit(1))
        unread = 0
        if last is not None:
            since = reads.get(key) or (joined if peer is None else None)
            query = select(func.count()).select_from(StaffMessageDB).where(
                mine, StaffMessageDB.sender_id != actor.user_id)
            if since is not None:
                query = query.where(StaffMessageDB.created_at > since)
            unread = db.scalar(query)
        return {
            "key": key, "email": peer.email if peer else None, "role": peer.role if peer else None,
            "active": peer.is_active if peer else True, "unread": unread,
            "last": _message(last, actor, emails) if last is not None else None,
        }

    # A colleague who can no longer have messages is listed while there is
    # something to read.
    peers = [entry(person) for person in people
             if person.id != actor.user_id and (person.role in _WRITERS and person.is_active
                                                or _talked(db, actor, person.id))]
    peers.sort(key=lambda each: each["email"])
    peers.sort(key=lambda each: each["last"]["created_at"].timestamp() if each["last"] else 0, reverse=True)
    return [entry(None), *peers]


def messages(db: Session, actor: WorkshopActor, thread: str) -> list[dict]:
    """The thread's latest messages, oldest first."""
    peer = _peer(db, actor, thread)
    rows = list(db.scalars(
        select(StaffMessageDB).where(_between(actor, peer.id if peer else None))
        .order_by(StaffMessageDB.created_at.desc(), StaffMessageDB.id).limit(SHOWN)
    ))
    senders = dict(db.execute(select(UserDB.id, UserDB.email).where(
        UserDB.tenant_id == actor.tenant_id, UserDB.id.in_({row.sender_id for row in rows}))).all()) if rows else {}
    return [_message(row, actor, senders) for row in reversed(rows)]


def send(db: Session, actor: WorkshopActor, thread: str, text: str) -> dict:
    peer = _peer(db, actor, thread)
    if peer is not None and (not peer.is_active or peer.role not in _WRITERS):
        raise conflict(RECIPIENT_INACTIVE)
    message = StaffMessageDB(tenant_id=actor.tenant_id, sender_id=actor.user_id,
                             recipient_id=peer.id if peer else None, text=text, created_at=now())
    db.add(message)
    commit(db)
    sender = db.scalar(select(UserDB.email).where(UserDB.id == actor.user_id))
    return _message(message, actor, {actor.user_id: sender})


def mark_read(db: Session, actor: WorkshopActor, thread: str, up_to: datetime | None) -> None:
    """The thread is read up to `up_to` (the last message shown), else now.
    The mark never moves back."""
    peer = _peer(db, actor, thread)
    read_at = min(up_to or now(), now())
    key = EVERYONE if peer is None else str(peer.id)
    statement = insert(StaffMessageReadDB).values(
        tenant_id=actor.tenant_id, user_id=actor.user_id, thread=key, read_at=read_at)
    db.execute(statement.on_conflict_do_update(
        index_elements=["tenant_id", "user_id", "thread"],
        set_={"read_at": func.greatest(StaffMessageReadDB.read_at, statement.excluded.read_at)},
    ))
    commit(db)
