"""Attendance: clocking in and out, breaks, corrections, and the report."""

import uuid

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.workshop import attendance_service, schemas
from app.workshop.dependencies import WorkshopActor, job_editor, staff_leader, work_order_manager
from app.workshop.downloads import attachment
from app.workshop.price_access import WorkshopRoute


router = APIRouter(prefix="/attendance", route_class=WorkshopRoute)


@router.get("/me", response_model=schemas.MyAttendance)
def get_my_attendance(db: Session = Depends(get_db), actor: WorkshopActor = Depends(job_editor)):
    return attendance_service.mine(db, actor)


@router.post("/clock", response_model=schemas.MyAttendance)
def press_clock(
    data: schemas.AttendancePress,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    """The caller's own clock. A break and clocking out pause the job they
    have running; coming back from the break goes on with it."""
    return attendance_service.press(db, actor, data.action, data.at)


@router.get("/days", response_model=schemas.AttendanceList)
def get_days(
    date_from: date = Query(alias="from"),
    date_to: date = Query(alias="to"),
    own: bool = False,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    """Everyone's days for the office, the caller's own for the rest (or
    with `own`)."""
    return attendance_service.listed(db, actor, date_from, date_to, own)


@router.post("/days", response_model=schemas.WorkDayResponse, status_code=status.HTTP_201_CREATED)
def add_day(
    data: schemas.WorkDayCreate,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    return attendance_service.add_day(db, actor, data)


@router.patch("/days/{day_id}", response_model=schemas.WorkDayResponse)
def adjust_day(
    day_id: uuid.UUID,
    data: schemas.WorkDayTimes,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    return attendance_service.adjust_day(db, actor, day_id, data)


@router.delete("/days/{day_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_day(
    day_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    attendance_service.remove_day(db, actor, day_id)


@router.get("/days.{file_format}", response_class=Response)
def get_days_file(
    file_format: Literal["csv", "xlsx"],
    date_from: date = Query(alias="from"),
    date_to: date = Query(alias="to"),
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    content, media_type, name = attendance_service.days_file(db, actor, date_from, date_to, file_format)
    return attachment(content, media_type, name)


@router.get("/report", response_model=schemas.StaffReport)
def get_report(
    date_from: date = Query(alias="from"),
    date_to: date = Query(alias="to"),
    own: bool = False,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    """Attendance beside work on jobs. Everyone sees their own row; whoever
    leads the staff sees all."""
    return attendance_service.report(db, actor, date_from, date_to, own)


@router.put("/report", response_model=schemas.StaffReportSwitch)
def switch_report(
    data: schemas.StaffReportSwitch,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(staff_leader),
):
    return attendance_service.switch_report(db, actor, data.enabled)
