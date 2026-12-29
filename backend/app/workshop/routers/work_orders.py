import uuid

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.workshop import backorders, documents, emailing, part_images, schemas
from app.workshop.downloads import attachment
from app.workshop.dependencies import (
    WorkshopActor,
    invoicer,
    job_editor,
    job_worker,
    price_viewer,
    viewer,
    work_order_manager,
)
from app.workshop.deviations import service as deviations
from app.workshop.field_service import field_service
from app.workshop.foresight import service_kit
from app.workshop.price_access import WorkshopRoute
from app.workshop.work_order_service import billing_check, price_history, work_order_service


router = APIRouter(prefix="/work-orders", route_class=WorkshopRoute)


@router.post(
    "",
    response_model=schemas.WorkOrderResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_work_order(
    data: schemas.WorkOrderCreate,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    return work_order_service.create_work_order(
        db=db, tenant_id=actor.tenant_id, data=data, user_id=actor.user_id)


@router.get("", response_model=list[schemas.WorkOrderResponse])
def get_work_orders(
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    return work_order_service.get_work_orders(db=db, tenant_id=actor.tenant_id)


@router.get("/invoice-holds", response_model=list[schemas.OpenInvoiceHold])
def get_open_invoice_holds(
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(price_viewer),
):
    """Every supplier's invoice an order still waits for, with its age."""
    return backorders.open_holds(db, actor.tenant_id)


@router.get("/{work_order_id}", response_model=schemas.WorkOrderDetail)
def get_work_order_detail(
    work_order_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    """Customer, machine card with history, material and invoice basis."""
    return work_order_service.detail(db, actor.tenant_id, work_order_id)


@router.get("/{work_order_id}/service-report.pdf", response_class=Response)
def get_service_report(
    work_order_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    """The service report for the customer: the job, the work done, time,
    parts with batches and serial numbers, travel and photos. No prices."""
    pdf, name = documents.service_report(db, actor.tenant_id, work_order_id)
    return attachment(pdf, documents.PDF_MEDIA_TYPE, name)


@router.get("/{work_order_id}/job-sheet.pdf", response_class=Response)
def get_job_sheet(
    work_order_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    """The job sheet for the technician: where, who to call, the machine,
    the task, the material planned and the machine's last jobs. No prices."""
    pdf, name = documents.job_sheet(db, actor.tenant_id, work_order_id)
    return attachment(pdf, documents.PDF_MEDIA_TYPE, name)


@router.post("/email-day-sheets")
def email_day_sheets(
    data: schemas.DaySheets,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    """Each technician with jobs planned on the day gets one e-mail with
    the job sheet of every one of them."""
    return emailing.email_day_sheets(db, actor, data.day)


@router.post("/{work_order_id}/email", response_model=schemas.EmailSent)
def email_document(
    work_order_id: uuid.UUID,
    data: schemas.EmailDocument,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    """Send the service report, the invoice basis or the job sheet as a PDF.
    Who may send which is checked per document; 503 when e-mail is off."""
    return emailing.email_document(db, actor, work_order_id, data.document, data.to, data.message)


@router.get("/{work_order_id}/billing-check")
def get_billing_check(
    work_order_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(invoicer),
):
    """Suspected invoice leakage for the office before invoicing: many
    hours without material, rows at 0 kr, low margin, hours under the clock.
    Internal: never on a customer document. Missing material comes with its
    deviation, where the office adds it or says why it is not to be there."""
    deviations.sync_order(db, actor.tenant_id, work_order_id)
    return {"warnings": billing_check(db, actor.tenant_id, work_order_id)}


@router.post("/{work_order_id}/material-check", response_model=list[schemas.MaterialGap])
def check_material(
    work_order_id: uuid.UUID,
    data: schemas.MaterialCheck,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_worker),
):
    """What the technician's text says was used and the job does not have,
    before the job is handed over. Only a question: nothing is saved, and
    the job can be handed over as it is."""
    return deviations.before_handover(db, actor, work_order_id, data.work_text)


@router.get("/{work_order_id}/price-history", response_model=list[schemas.PriceChange])
def get_price_history(
    work_order_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(invoicer),
):
    """Who changed the order's discount, prices or billed hours, from what
    to what, newest first."""
    return price_history(db, actor.tenant_id, work_order_id)


@router.get("/{work_order_id}/invoice-basis.pdf", response_class=Response)
def get_invoice_basis_pdf(
    work_order_id: uuid.UUID,
    version: int | None = None,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(price_viewer),
):
    """The invoice basis with the VAT specification: frozen once invoiced,
    marked preliminary before that. `version`: an earlier one of the order,
    or the credit of one."""
    pdf, name = documents.invoice_basis(db, actor.tenant_id, work_order_id, version)
    return attachment(pdf, documents.PDF_MEDIA_TYPE, name)


@router.patch("/{work_order_id}", response_model=schemas.WorkOrderResponse)
def update_work_order(
    work_order_id: uuid.UUID,
    data: schemas.WorkOrderUpdate,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    """Technicians write the work text; the office also plans, assigns and
    adjusts hours. What each field needs is checked in the service."""
    return work_order_service.update_work_order(
        db, actor.tenant_id, work_order_id, actor.user_id, actor.role, data,
    )


@router.post("/{work_order_id}/start", response_model=schemas.WorkOrderResponse)
def start_work_order(
    work_order_id: uuid.UUID,
    data: schemas.ClockAction | None = None,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_worker),
):
    """Påbörja. The body may give when it was pressed (`at`), for a press
    saved on a phone while offline."""
    return work_order_service.start(
        db, actor.tenant_id, work_order_id, actor.user_id, actor.role, data.at if data else None,
    )


@router.post("/{work_order_id}/pause", response_model=schemas.WorkOrderResponse)
def pause_work_order(
    work_order_id: uuid.UUID,
    data: schemas.ClockAction | None = None,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    """Pausa; `at` as for start. The office may stop anyone's clock."""
    return work_order_service.pause(
        db, actor.tenant_id, work_order_id, actor.user_id, actor.role, data.at if data else None,
    )


@router.patch("/{work_order_id}/sessions/{session_id}", response_model=schemas.WorkOrderResponse)
def adjust_session(
    work_order_id: uuid.UUID,
    session_id: uuid.UUID,
    data: schemas.WorkSessionUpdate,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    """Correct when a work session started and stopped, until the order is
    invoiced. Technicians correct their own, the office anyone's."""
    return work_order_service.adjust_session(
        db, actor.tenant_id, work_order_id, session_id, actor.user_id, actor.role, data,
    )


@router.post("/{work_order_id}/complete", response_model=schemas.WorkOrderResponse)
def complete_work_order(
    work_order_id: uuid.UUID,
    data: schemas.WorkOrderComplete,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_worker),
):
    """Stop the clock and send the job to invoicing."""
    return work_order_service.complete(
        db, actor.tenant_id, work_order_id, actor.user_id, actor.role, data,
    )


@router.post("/{work_order_id}/reopen", response_model=schemas.WorkOrderResponse)
def reopen_work_order(
    work_order_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    return work_order_service.reopen(db, actor.tenant_id, work_order_id, actor.user_id)


@router.post("/{work_order_id}/return", response_model=schemas.WorkOrderResponse)
def return_work_order(
    work_order_id: uuid.UUID,
    data: schemas.WorkOrderReturn,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    """Begär komplettering: back to the technician with what is missing."""
    return work_order_service.return_to_technician(
        db, actor.tenant_id, work_order_id, actor.user_id, data.comment,
    )


@router.post("/{work_order_id}/approve", response_model=schemas.WorkOrderResponse)
def approve_work_order(
    work_order_id: uuid.UUID,
    data: schemas.WorkOrderApprove | None = None,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    """The office has checked the completed order; it may be invoiced, at
    the prices it has now. 409 when a warning of billing-check must be
    corrected or confirmed first."""
    data = data or schemas.WorkOrderApprove()
    approved = work_order_service.approve(
        db, actor.tenant_id, work_order_id, actor.user_id, data.confirmed, data.expected_total,
    )
    if data.confirmed:
        deviations.settle_confirmed(db, actor.tenant_id, work_order_id, actor.user_id)
    return approved


@router.post("/{work_order_id}/withdraw-approval", response_model=schemas.WorkOrderResponse)
def withdraw_approval(
    work_order_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    """The order is back among those to review, at today's prices."""
    return work_order_service.withdraw_approval(db, actor.tenant_id, work_order_id, actor.user_id)


@router.post("/{work_order_id}/invoiced", response_model=schemas.WorkOrderResponse)
def mark_work_order_invoiced(
    work_order_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(invoicer),
):
    return work_order_service.mark_invoiced(db, actor.tenant_id, work_order_id, actor.user_id)


@router.post("/{work_order_id}/correct-invoice", response_model=schemas.WorkOrderResponse)
def correct_invoice(
    work_order_id: uuid.UUID,
    data: schemas.InvoiceCorrection,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(invoicer),
):
    """The invoice was wrong: it is voided, or credited when it was sent,
    booked or exported, and the order is open for the office again. The
    invoice and what took it back are both kept."""
    return work_order_service.correct_invoice(
        db, actor.tenant_id, work_order_id, actor.user_id, data.reason, data.already_sent,
    )


# -------------------------
# Travel and call-outs, photos
# -------------------------

@router.post(
    "/{work_order_id}/charges",
    response_model=schemas.WorkOrderChargeResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_charge(
    work_order_id: uuid.UUID,
    data: schemas.WorkOrderChargeCreate,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    """Travel time (hours), a call-out, mileage (kilometres), or a visit
    with the service van (service_trip, kilometres one way), which becomes
    a call-out or mileage by the company's rule."""
    return field_service.add_charge(db, actor.tenant_id, work_order_id, actor.user_id, actor.role, data)


@router.delete("/{work_order_id}/charges/{charge_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_charge(
    work_order_id: uuid.UUID,
    charge_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    field_service.remove_charge(db, actor.tenant_id, work_order_id, charge_id, actor.user_id, actor.role)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/{work_order_id}/charges/{charge_id}", response_model=schemas.WorkOrderChargeResponse)
def adjust_charge(
    work_order_id: uuid.UUID,
    charge_id: uuid.UUID,
    data: schemas.WorkOrderChargeUpdate,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    """The office corrects a travel row before invoicing: quantity, note or
    price (null for the company's price). Logged."""
    return field_service.adjust_charge(db, actor.tenant_id, work_order_id, charge_id, actor.user_id, data)


@router.put("/{work_order_id}/parts/{part_id}/price", response_model=schemas.WorkOrderDetail)
def set_part_price(
    work_order_id: uuid.UUID,
    part_id: uuid.UUID,
    data: schemas.PartPriceSet,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    """The office's price of a part on this order (null for the part's own
    price). Returns the work order with the new invoice basis. Logged."""
    return work_order_service.set_part_price(
        db, actor.tenant_id, work_order_id, part_id, actor.user_id, data.unit_price,
    )


@router.post(
    "/{work_order_id}/photos",
    response_model=schemas.WorkOrderPhotoResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_photo(
    work_order_id: uuid.UUID,
    file: UploadFile = File(description="A JPEG, PNG or WebP image, at most 15 MB"),
    kind: schemas.PhotoKind = Form(default="other"),
    caption: str | None = Form(default=None, max_length=500),
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    """A photo of the job. It is stored upright, at most 2048 pixels on the
    longest side, as WebP and without metadata (no GPS position)."""
    content = file.file.read(part_images.MAX_UPLOAD_BYTES + 1)
    return field_service.add_photo(
        db, actor.tenant_id, work_order_id, actor.user_id, actor.role, kind, caption, content,
    )


@router.get(
    "/{work_order_id}/photos/{photo_id}",
    response_class=FileResponse,
    responses={200: {"content": {part_images.CONTENT_TYPE: {}}}},
)
def get_photo(
    work_order_id: uuid.UUID,
    photo_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    path = field_service.photo_file(db, actor.tenant_id, work_order_id, photo_id)
    # A photo never changes; a new one gets a new id.
    return FileResponse(
        path,
        media_type=part_images.CONTENT_TYPE,
        headers={"Cache-Control": "private, max-age=31536000, immutable", "Content-Disposition": "inline"},
    )


@router.delete("/{work_order_id}/photos/{photo_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_photo(
    work_order_id: uuid.UUID,
    photo_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    field_service.remove_photo(db, actor.tenant_id, work_order_id, photo_id, actor.user_id, actor.role)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# -------------------------
# What the invoice waits for, and the service kit
# -------------------------

@router.post(
    "/{work_order_id}/invoice-holds",
    response_model=schemas.WorkOrderDetail,
    status_code=status.HTTP_201_CREATED,
)
def add_invoice_hold(
    work_order_id: uuid.UUID,
    data: schemas.InvoiceHoldCreate,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    """The invoice waits for another company's (lego, or a part without a
    price): the order cannot be marked invoiced until it is released."""
    backorders.add_hold(db, actor.tenant_id, work_order_id, actor.user_id, actor.role, data)
    return work_order_service.detail(db, actor.tenant_id, work_order_id)


@router.patch("/{work_order_id}/invoice-holds/{hold_id}", response_model=schemas.WorkOrderDetail)
def update_invoice_hold(
    work_order_id: uuid.UUID,
    hold_id: uuid.UUID,
    data: schemas.InvoiceHoldUpdate,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    """The expected amount and date, the note, and who follows it up."""
    backorders.update_hold(db, actor.tenant_id, work_order_id, hold_id, actor.user_id, data)
    return work_order_service.detail(db, actor.tenant_id, work_order_id)


@router.post("/{work_order_id}/invoice-holds/{hold_id}/release", response_model=schemas.WorkOrderDetail)
def release_invoice_hold(
    work_order_id: uuid.UUID,
    hold_id: uuid.UUID,
    data: schemas.InvoiceHoldRelease,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(work_order_manager),
):
    """The supplier's invoice has come; `price` adds a row the customer pays."""
    backorders.release_hold(db, actor.tenant_id, work_order_id, hold_id, actor.user_id, data)
    return work_order_service.detail(db, actor.tenant_id, work_order_id)


@router.post(
    "/{work_order_id}/backorders",
    response_model=schemas.WorkOrderDetail,
    status_code=status.HTTP_201_CREATED,
)
def add_backorder(
    work_order_id: uuid.UUID,
    data: schemas.BackorderCreate,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    """The job needs a part that must be ordered (orderlagd). It shows among
    the purchase suggestions and goes to the job when it is received."""
    backorders.add_backorder(db, actor.tenant_id, work_order_id, actor.user_id, actor.role, data)
    return work_order_service.detail(db, actor.tenant_id, work_order_id)


@router.delete("/{work_order_id}/backorders/{line_id}", response_model=schemas.WorkOrderDetail)
def cancel_backorder(
    work_order_id: uuid.UUID,
    line_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(job_editor),
):
    backorders.cancel_backorder(db, actor.tenant_id, work_order_id, line_id, actor.user_id, actor.role)
    return work_order_service.detail(db, actor.tenant_id, work_order_id)


@router.get("/{work_order_id}/service-kit", response_model=schemas.ServiceKit | None)
def get_service_kit(
    work_order_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: WorkshopActor = Depends(viewer),
):
    """The parts the last service of the same kind used on the machine, else
    on one of the same model; for other jobs the parts similar jobs on the
    model usually used. Null when there is nothing to go by."""
    return service_kit(db, actor.tenant_id, work_order_id)
