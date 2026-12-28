"""Meddelanden: messages between the people in the company."""

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.workshop import schemas, staff_messages
from app.workshop.dependencies import WorkshopActor, message_writer
from app.workshop.price_access import WorkshopRoute


router = APIRouter(prefix="/staff-messages", route_class=WorkshopRoute)


@router.get("", response_model=list[schemas.StaffThread])
def get_threads(db: Session = Depends(get_db), actor: WorkshopActor = Depends(message_writer)):
    """The workshop's thread ("alla") and one per colleague, each with its
    last message and how many are unread."""
    return staff_messages.threads(db, actor)


@router.get("/{thread}", response_model=list[schemas.StaffMessage])
def get_messages(thread: str, db: Session = Depends(get_db), actor: WorkshopActor = Depends(message_writer)):
    """The latest messages of a thread: "alla" or a colleague's id."""
    return staff_messages.messages(db, actor, thread)


@router.post("/{thread}", response_model=schemas.StaffMessage, status_code=status.HTTP_201_CREATED)
def send_message(
    thread: str,
    data: schemas.StaffMessageCreate,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(message_writer),
):
    return staff_messages.send(db, actor, thread, data.text)


@router.post("/{thread}/read", status_code=status.HTTP_204_NO_CONTENT)
def mark_read(
    thread: str,
    data: schemas.StaffMessagesRead | None = None,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(message_writer),
):
    """The caller has read the thread, up to the last message shown."""
    staff_messages.mark_read(db, actor, thread, data.up_to if data else None)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
