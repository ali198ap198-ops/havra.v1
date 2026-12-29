
import uuid

from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    LargeBinary,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Boolean,
    Integer,
    Numeric,
    String,
    Text,
    CheckConstraint,
    ForeignKeyConstraint,
    Identity,
    Index,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.schema import FetchedValue

from app.database import Base
from app.workshop.part_number_rules import FORBIDDEN_POSTGRES_CLASS


# Quantities in the part's unit: whole pieces, or litres, metres and
# kilograms with up to three decimals (see PartDB.whole_units).
QUANTITY = Numeric(12, 3)

WORK_ORDER_PRIORITIES = ("low", "normal", "high", "urgent")
# Time and travel on a work order besides the clock: hours of travel,
# call-outs, and kilometres driven; and work done by another company
# (legoarbete), which the office prices row by row.
CHARGE_KINDS = ("travel_time", "callout", "mileage", "external")
PHOTO_KINDS = ("damage", "nameplate", "finished", "other")
# Rows of a frozen invoice basis: the labour, each travel row, each part.
INVOICE_LINE_KINDS = ("labor",) + CHARGE_KINDS + ("part",)


# "job": an ordinary work order. "phone_support": started by a call from a
# customer; a short one is closed without an invoice.
WORK_ORDER_KINDS = ("job", "phone_support")


def _in(column: str, values: tuple[str, ...]) -> str:
    return "{} IN ({})".format(column, ", ".join(f"'{value}'" for value in values))

BARCODE_SYMBOLOGIES = (
    "ean13", "ean8", "upca", "code128", "code39", "qr", "datamatrix", "other",
)

# Kinds of stock location, from the top of the tree down. A vehicle is a
# location of its own (a technician's van) with no parent.
LOCATION_KINDS = ("warehouse", "zone", "shelf", "bin", "vehicle")

# Kinds of ledger row. Receipts, returns, incoming transfers and opening
# balances add stock; withdrawals and outgoing transfers take it; a count
# adjustment does either.
MOVEMENT_KINDS = (
    "opening_balance", "receipt", "withdrawal", "return",
    "transfer_out", "transfer_in", "count_adjustment", "tracking_change", "stock_count",
    "opening_reversal",
)

# How a part's stock is traced: not at all, per batch (lot number, e.g.
# oil or filters from one production run), or per serial number (one unit
# per number, e.g. a pump under warranty).
TRACKING_KINDS = ("none", "batch", "serial")


def document_lots(movements: list["StockMovementDB"], kind: str) -> list[dict]:
    """The lots of a stock document, from its ledger rows of `kind`:
    lot id, number, best-before date and quantity (positive), in ledger
    order. Empty for a part that is not tracked."""
    lots: dict[uuid.UUID, dict] = {}
    for movement in movements:
        if movement.kind != kind or movement.lot is None:
            continue
        entry = lots.setdefault(movement.lot.id, {
            "lot_id": movement.lot.id,
            "number": movement.lot.number,
            "best_before": movement.lot.best_before,
            "quantity": Decimal("0"),
        })
        entry["quantity"] += abs(movement.quantity)
    return list(lots.values())


class WorkOrderDB(Base):
    __tablename__ = "work_orders"

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "order_number",
            name="uq_work_orders_tenant_order_number",
        ),
        # Target for composite foreign keys that enforce same-tenant references.
        UniqueConstraint(
            "id",
            "tenant_id",
            name="uq_work_orders_id_tenant",
        ),
        CheckConstraint(
            "status IN ('open', 'in_progress', 'paused', 'completed', "
            "'invoiced', 'no_charge')",
            name="ck_work_orders_status",
        ),
        CheckConstraint(_in("kind", WORK_ORDER_KINDS), name="ck_work_orders_kind"),
        CheckConstraint(
            "priority IN ('low', 'normal', 'high', 'urgent')",
            name="ck_work_orders_priority",
        ),
        CheckConstraint(
            "billed_hours IS NULL OR billed_hours >= 0",
            name="ck_work_orders_billed_hours_nonnegative",
        ),
        CheckConstraint(
            "hourly_rate IS NULL OR hourly_rate >= 0",
            name="ck_work_orders_hourly_rate",
        ),
        CheckConstraint(
            "(approved_at IS NULL) = (approved_by IS NULL)"
            " AND (approved_at IS NULL OR status IN ('completed', 'invoiced'))",
            name="ck_work_orders_approved",
        ),
        CheckConstraint(
            "(returned_at IS NULL) = (returned_by IS NULL) AND (returned_at IS NULL) = (return_comment IS NULL)"
            " AND (returned_at IS NULL OR status IN ('open', 'in_progress', 'paused'))",
            name="ck_work_orders_returned",
        ),
        ForeignKeyConstraint(
            ["machine_id", "tenant_id"],
            ["machines.id", "machines.tenant_id"],
            name="fk_work_orders_machine_same_tenant",
        ),
        ForeignKeyConstraint(
            ["customer_id", "tenant_id"],
            ["customers.id", "customers.tenant_id"],
            name="fk_work_orders_customer_same_tenant",
        ),
        ForeignKeyConstraint(
            ["campaign_id", "tenant_id"],
            ["campaigns.id", "campaigns.tenant_id"],
            name="fk_work_orders_campaign_same_tenant",
        ),
        ForeignKeyConstraint(
            ["interrupted_order_id", "tenant_id"],
            ["work_orders.id", "work_orders.tenant_id"],
            name="fk_work_orders_interrupted_same_tenant",
        ),
        ForeignKeyConstraint(
            ["template_id", "tenant_id"],
            ["service_templates.id", "service_templates.tenant_id"],
            name="fk_work_orders_template_same_tenant",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )

    order_number: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="open",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # The machine being serviced; its owner is the work order's customer.
    # Enforced by the composite (id, tenant_id) foreign key above.
    machine_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
    )

    # The customer of an order without a machine (a support call). With a
    # machine, its owner is the customer.
    customer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="job", server_default="job")
    # The job whose clock a call paused, to go back to when it ends.
    interrupted_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # The campaign whose discount the order has. A campaign's terms never
    # change once made, so the order needs no copy of them.
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    # The service template the job follows: what it is expected to use.
    template_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    # The technician the job is assigned to.
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_work_orders_assigned_to_users"),
        nullable=True,
    )

    # What was done, in words for the customer's invoice.
    work_text: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # When the text was written (the phone's time for a text saved while
    # offline) and by whom: decides which of two concurrent texts wins.
    work_text_edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    work_text_edited_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_orders_work_text_edited_by_users"),
        nullable=True,
    )

    # How urgent the job is and the day it is planned for; the
    # technician's list is ordered by them.
    priority: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        default="normal",
        server_default="normal",
    )

    planned_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # The customer's "Er referens": a name, requisition or PO number.
    customer_reference: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Hours to invoice, set when the job is completed (rounded up to a
    # started quarter) and adjustable by the office before invoicing.
    billed_hours: Mapped[Decimal | None] = mapped_column(
        Numeric(6, 2),
        nullable=True,
    )

    # The office's hourly rate for this order. NULL: the customer's rate,
    # else the company's.
    hourly_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    completed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_work_orders_completed_by_users"),
        nullable=True,
    )

    invoiced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    invoiced_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_work_orders_invoiced_by_users"),
        nullable=True,
    )

    # The office's review. A completed order waits for it; approved_at says
    # that it may be invoiced. returned_at is set while the job is back with
    # the technician for what return_comment asks for, until it is
    # completed again. Every step is kept in work_order_reviews.
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_orders_approved_by_users"), nullable=True,
    )
    # What was approved: the priced basis, and the order's content that it
    # was made from (app/workshop/approval.py). Prices changed elsewhere do
    # not reach an approved order; a change of its content withdraws the
    # approval. Loaded only where it is used, since order lists are long.
    approved_basis: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True, deferred=True)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    returned_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_orders_returned_by_users"), nullable=True,
    )
    return_comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Every work session, oldest first; the time worked is their sum.
    sessions: Mapped[list["WorkSessionDB"]] = relationship(
        lazy="selectin",
        order_by="WorkSessionDB.started_at.asc().nulls_first()",
        primaryjoin="and_(WorkSessionDB.work_order_id == WorkOrderDB.id, "
                    "WorkSessionDB.tenant_id == WorkOrderDB.tenant_id)",
        foreign_keys="[WorkSessionDB.work_order_id, WorkSessionDB.tenant_id]",
        viewonly=True,
    )

    # What the invoice waits for: suppliers' invoices, and parts on order.
    invoice_holds: Mapped[list["WorkOrderInvoiceHoldDB"]] = relationship(
        lazy="selectin",
        order_by="WorkOrderInvoiceHoldDB.created_at",
        primaryjoin="and_(WorkOrderInvoiceHoldDB.work_order_id == WorkOrderDB.id, "
                    "WorkOrderInvoiceHoldDB.tenant_id == WorkOrderDB.tenant_id)",
        foreign_keys="[WorkOrderInvoiceHoldDB.work_order_id, WorkOrderInvoiceHoldDB.tenant_id]",
        viewonly=True,
    )
    backorders: Mapped[list["WorkOrderBackorderDB"]] = relationship(
        lazy="selectin",
        order_by="WorkOrderBackorderDB.created_at",
        primaryjoin="and_(WorkOrderBackorderDB.work_order_id == WorkOrderDB.id, "
                    "WorkOrderBackorderDB.tenant_id == WorkOrderDB.tenant_id)",
        foreign_keys="[WorkOrderBackorderDB.work_order_id, WorkOrderBackorderDB.tenant_id]",
        viewonly=True,
    )

    @property
    def open_holds(self) -> int:
        """Suppliers' invoices the order still waits for."""
        return sum(1 for hold in self.invoice_holds if hold.released_at is None)

    @property
    def open_backorders(self) -> int:
        """Parts on order that have not all arrived."""
        return sum(1 for line in self.backorders if line.outstanding > 0)

    @property
    def running_session(self) -> "WorkSessionDB | None":
        return next((session for session in self.sessions if session.running), None)

    @property
    def timer_started_at(self) -> datetime | None:
        """When the running session started; None while the clock is stopped."""
        running = self.running_session
        return running.started_at if running else None

    @property
    def worked_seconds(self) -> int:
        """Seconds of the finished sessions (the running one not included)."""
        return sum(session.seconds for session in self.sessions if not session.running)


class WorkSessionDB(Base):
    """One stretch of work on a work order, from Påbörja to Pausa or Klar.

    A running session has no end. Each user has at most one running
    session, and each work order at most one. A session with neither user
    nor start holds the time worked before sessions were recorded
    (migration e5c3a9d7b1f4).

    The times can be corrected until the order is invoiced. The first
    correction keeps what the clock said in original_*.
    """

    __tablename__ = "work_sessions"

    __table_args__ = (
        CheckConstraint("seconds >= 0", name="ck_work_sessions_seconds"),
        CheckConstraint(
            "(started_at IS NULL) = (user_id IS NULL)",
            name="ck_work_sessions_recorded",
        ),
        CheckConstraint(
            "started_at IS NOT NULL OR (ended_at IS NULL AND seconds > 0)",
            name="ck_work_sessions_before_recording",
        ),
        CheckConstraint(
            "ended_at IS NULL OR (started_at IS NOT NULL AND ended_at >= started_at)",
            name="ck_work_sessions_order",
        ),
        CheckConstraint(
            "started_at IS NULL OR ended_at IS NOT NULL OR seconds = 0",
            name="ck_work_sessions_running",
        ),
        CheckConstraint(
            "(adjusted_at IS NULL) = (adjusted_by IS NULL)"
            " AND (adjusted_at IS NULL) = (original_started_at IS NULL)"
            " AND (original_ended_at IS NULL OR original_started_at IS NOT NULL)",
            name="ck_work_sessions_adjusted",
        ),
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"],
            ["work_orders.id", "work_orders.tenant_id"],
            name="fk_work_sessions_work_order_same_tenant",
        ),
        Index(
            "uq_work_sessions_running_work_order", "work_order_id", unique=True,
            postgresql_where=text("started_at IS NOT NULL AND ended_at IS NULL"),
        ),
        Index(
            "uq_work_sessions_running_user", "tenant_id", "user_id", unique=True,
            postgresql_where=text("started_at IS NOT NULL AND ended_at IS NULL"),
        ),
        Index("ix_work_sessions_work_order", "work_order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_work_sessions_tenant_id_tenants"),
        nullable=False,
    )
    work_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_sessions_user_id_users"),
        nullable=True,
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Whole seconds from start to end, set when the session ends.
    seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # The clock's own times and who corrected them last; None when never
    # corrected. original_ended_at is None while the clock still runs.
    original_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    original_ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    adjusted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    adjusted_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_sessions_adjusted_by_users"),
        nullable=True,
    )
    # Why, in the corrector's words. None on corrections made before
    # reasons were asked for.
    adjust_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    @property
    def running(self) -> bool:
        return self.started_at is not None and self.ended_at is None


class CampaignDB(Base):
    """A discount for orders booked during a period, e.g. "Vinterkampanj"
    10 % until the end of February. Its terms never change once made; it is
    archived to end it early."""

    __tablename__ = "campaigns"

    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_campaigns_id_tenant"),
        CheckConstraint("percent > 0 AND percent <= 100", name="ck_campaigns_percent"),
        CheckConstraint("ends_on >= starts_on", name="ck_campaigns_period"),
        CheckConstraint("on_labor OR on_parts", name="ck_campaigns_applies"),
        CheckConstraint("btrim(name) <> ''", name="ck_campaigns_name"),
        Index("ix_campaigns_tenant", "tenant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_campaigns_tenant_id_tenants"), nullable=False,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    # Both days included; compared with the day the order was made.
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    on_labor: Mapped[bool] = mapped_column(Boolean, nullable=False)
    on_parts: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_campaigns_created_by_users"), nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkOrderInvoiceHoldDB(Base):
    """Something the invoice waits for: another company's invoice for work
    or parts on the order. While one is open the order cannot be marked
    invoiced."""

    __tablename__ = "work_order_invoice_holds"

    __table_args__ = (
        CheckConstraint("btrim(supplier) <> ''", name="ck_work_order_invoice_holds_supplier"),
        CheckConstraint(
            "(released_at IS NULL) = (released_by IS NULL)", name="ck_work_order_invoice_holds_released",
        ),
        CheckConstraint(
            "expected_amount IS NULL OR expected_amount >= 0", name="ck_work_order_invoice_holds_expected_amount",
        ),
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"],
            ["work_orders.id", "work_orders.tenant_id"],
            name="fk_work_order_invoice_holds_work_order_same_tenant",
        ),
        Index("ix_work_order_invoice_holds_work_order", "work_order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_work_order_invoice_holds_tenant_id_tenants"),
        nullable=False,
    )
    work_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    # Whose invoice, and what for: "AC-firman", "tömning av AC-system".
    supplier: Mapped[str] = mapped_column(String(255), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What the supplier is expected to charge (excluding VAT) and when the
    # invoice should come, when known, and who follows it up.
    expected_amount: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    expected_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    responsible_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_order_invoice_holds_responsible_id_users"),
        nullable=True,
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_order_invoice_holds_created_by_users"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    released_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_order_invoice_holds_released_by_users"),
        nullable=True,
    )


REVIEW_KINDS = ("submitted", "returned", "approved", "approval_withdrawn", "reopened", "invoice_corrected")
# "invoice": what the customer is billed. The other two take back an earlier
# one, with every amount negated: "void" one that never left the company,
# "credit" one that was sent, booked or exported.
INVOICE_KINDS = ("invoice", "void", "credit")


class WorkOrderReviewDB(Base):
    """One step of a work order between the technician and the office:
    submitted (Klar), returned with what is missing, approved for
    invoicing, the approval withdrawn since the technician changed
    something afterwards, or opened again. Rows are never changed."""

    __tablename__ = "work_order_reviews"

    __table_args__ = (
        CheckConstraint(_in("kind", REVIEW_KINDS), name="ck_work_order_reviews_kind"),
        CheckConstraint(
            "kind <> 'returned' OR btrim(coalesce(comment, '')) <> ''", name="ck_work_order_reviews_comment",
        ),
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"],
            ["work_orders.id", "work_orders.tenant_id"],
            name="fk_work_order_reviews_work_order_same_tenant",
        ),
        Index("ix_work_order_reviews_work_order", "work_order_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_work_order_reviews_tenant_id_tenants"),
        nullable=False,
    )
    work_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_order_reviews_user_id_users"), nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )


class WorkOrderBackorderDB(Base):
    """A part ordered home for a job (orderlagd): it is not in stock and not
    on the job yet. When the part is received it goes into stock and, in the
    same transaction, out to the job."""

    __tablename__ = "work_order_backorders"

    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_work_order_backorders_quantity"),
        CheckConstraint(
            "received_quantity >= 0 AND received_quantity <= quantity",
            name="ck_work_order_backorders_received",
        ),
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"],
            ["work_orders.id", "work_orders.tenant_id"],
            name="fk_work_order_backorders_work_order_same_tenant",
        ),
        ForeignKeyConstraint(
            ["part_id", "tenant_id"],
            ["parts.id", "parts.tenant_id"],
            name="fk_work_order_backorders_part_same_tenant",
        ),
        Index("ix_work_order_backorders_work_order", "work_order_id"),
        Index("ix_work_order_backorders_part", "part_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_work_order_backorders_tenant_id_tenants"),
        nullable=False,
    )
    work_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    received_quantity: Mapped[Decimal] = mapped_column(
        QUANTITY, nullable=False, default=Decimal("0"), server_default="0",
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_order_backorders_created_by_users"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )
    # Not needed any more; what had arrived stays on the job.
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def outstanding(self) -> Decimal:
        return Decimal("0") if self.cancelled_at is not None else self.quantity - self.received_quantity


class WorkOrderChargeDB(Base):
    """Travel and call-outs on a work order, besides the clock: hours of
    travel (travel_time), call-outs (callout) or kilometres (mileage); and
    another company's work billed on (external)."""

    __tablename__ = "work_order_charges"

    __table_args__ = (
        CheckConstraint(_in("kind", CHARGE_KINDS), name="ck_work_order_charges_kind"),
        CheckConstraint("quantity > 0", name="ck_work_order_charges_quantity"),
        CheckConstraint("unit_price IS NULL OR unit_price >= 0", name="ck_work_order_charges_unit_price"),
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"],
            ["work_orders.id", "work_orders.tenant_id"],
            name="fk_work_order_charges_work_order_same_tenant",
        ),
        Index("ix_work_order_charges_work_order", "work_order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_work_order_charges_tenant_id_tenants"),
        nullable=False,
    )
    work_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    # Hours, call-outs or kilometres, by kind.
    quantity: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The day of a call-out or a drive: one call-out fee per customer and day.
    trip_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # The office's price for this row. NULL: the company's price for the kind.
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_order_charges_user_id_users"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )


TEXT_VERSION_REASONS = ("replaced", "older_edit")


class WorkOrderTextVersionDB(Base):
    """A work text that two people wrote at the same time and that lost:
    the later edit wins, and the other is kept here so that nothing is lost.

    replaced: the job's text until a later edit, written from an older
    text, replaced it. older_edit: an edit that arrived after a later one
    had been saved (typically from a phone that was offline).
    """

    __tablename__ = "work_order_text_versions"

    __table_args__ = (
        CheckConstraint(_in("reason", TEXT_VERSION_REASONS), name="ck_work_order_text_versions_reason"),
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"],
            ["work_orders.id", "work_orders.tenant_id"],
            name="fk_work_order_text_versions_work_order_same_tenant",
        ),
        Index("ix_work_order_text_versions_work_order", "work_order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_work_order_text_versions_tenant_id_tenants"),
        nullable=False,
    )
    work_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(String(20), nullable=False)
    # Who wrote the text and when; unknown for a text written before
    # versions were kept.
    written_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_order_text_versions_written_by_users"),
        nullable=True,
    )
    written_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    saved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )


class WorkOrderPhotoDB(Base):
    """A photo taken on a job: damage, the nameplate, the finished work.
    It belongs to the work order and to the machine the order was for, so
    the machine card shows it too."""

    __tablename__ = "work_order_photos"

    __table_args__ = (
        CheckConstraint(_in("kind", PHOTO_KINDS), name="ck_work_order_photos_kind"),
        UniqueConstraint("tenant_id", "file_name", name="uq_work_order_photos_file"),
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"],
            ["work_orders.id", "work_orders.tenant_id"],
            name="fk_work_order_photos_work_order_same_tenant",
        ),
        ForeignKeyConstraint(
            ["machine_id", "tenant_id"],
            ["machines.id", "machines.tenant_id"],
            name="fk_work_order_photos_machine_same_tenant",
        ),
        Index("ix_work_order_photos_work_order", "work_order_id"),
        Index("ix_work_order_photos_machine", "machine_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_work_order_photos_tenant_id_tenants"),
        nullable=False,
    )
    work_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    machine_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Under STORAGE_DIR/work-order-photos/<tenant id>/.
    file_name: Mapped[str] = mapped_column(String(100), nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_order_photos_user_id_users"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )


class CustomerDB(Base):
    """A customer of the workshop: who to call, where to go, who to bill."""

    __tablename__ = "customers"

    __table_args__ = (
        UniqueConstraint(
            "id",
            "tenant_id",
            name="uq_customers_id_tenant",
        ),
        CheckConstraint("hourly_rate IS NULL OR hourly_rate >= 0", name="ck_customers_hourly_rate"),
        CheckConstraint(
            "parts_discount_percent >= 0 AND parts_discount_percent <= 100",
            name="ck_customers_parts_discount_percent",
        ),
        CheckConstraint("distance_km IS NULL OR distance_km > 0", name="ck_customers_distance_km"),
        CheckConstraint(
            "customer_number IS NULL OR (customer_number = btrim(customer_number) AND customer_number <> '')",
            name="ck_customers_customer_number",
        ),
        # One customer per number and company, without regard to case.
        Index(
            "uq_customers_tenant_customer_number",
            "tenant_id",
            "customer_number_key",
            unique=True,
            postgresql_where=text("customer_number IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )

    name: Mapped[str] = mapped_column(String(255), nullable=False)

    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)

    address: Mapped[str | None] = mapped_column(String(255), nullable=True)

    email: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Organisationsnummer, for the invoice.
    org_number: Mapped[str | None] = mapped_column(String(20), nullable=True)

    # The customer's number in the ERP (Pyramid): how imports find the
    # customer and how exported invoice bases name it.
    customer_number: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # Computed by the database, for the case-insensitive unique index.
    customer_number_key: Mapped[str | None] = mapped_column(
        String(50), Computed("upper(btrim(customer_number))", persisted=True),
    )

    # The customer's own hourly rate, excluding VAT. NULL: the company's.
    hourly_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)

    # Discount on parts, in percent of the sales price.
    parts_discount_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0"), server_default="0",
    )

    # One way from the workshop, for the service van's fee.
    distance_km: Mapped[Decimal | None] = mapped_column(Numeric(6, 1), nullable=True)

    # Agreed terms, e.g. a service agreement or payment terms, shown to the
    # office on the invoice basis.
    terms: Mapped[str | None] = mapped_column(Text, nullable=True)

    # An archived customer gets no new machines or work orders; its
    # history stays.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_customers_archived_by_users"), nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class MachineDB(Base):
    """A machine card (MK number): one machine, its owner and its history.

    The history is the machine's completed work orders.
    """

    __tablename__ = "machines"

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "machine_number",
            name="uq_machines_tenant_machine_number",
        ),
        UniqueConstraint(
            "id",
            "tenant_id",
            name="uq_machines_id_tenant",
        ),
        ForeignKeyConstraint(
            ["customer_id", "tenant_id"],
            ["customers.id", "customers.tenant_id"],
            name="fk_machines_customer_same_tenant",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )

    # The MK number, e.g. "MK-1042".
    machine_number: Mapped[str] = mapped_column(String(50), nullable=False)

    model: Mapped[str] = mapped_column(String(255), nullable=False)

    registration_number: Mapped[str | None] = mapped_column(
        String(30), nullable=True,
    )

    year: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # The owner. Enforced by the composite (id, tenant_id) foreign key above.
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
    )

    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # An archived machine gets no new work orders; its history stays.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_machines_archived_by_users"), nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class WorkshopSettingsDB(Base):
    """The company's prices for the invoice basis, excluding VAT, and the
    VAT rate. Without a row the defaults from the configuration apply."""

    __tablename__ = "workshop_settings"

    __table_args__ = (
        CheckConstraint("hourly_rate >= 0", name="ck_workshop_settings_hourly_rate"),
        CheckConstraint("travel_rate IS NULL OR travel_rate >= 0", name="ck_workshop_settings_travel_rate"),
        CheckConstraint("callout_fee IS NULL OR callout_fee >= 0", name="ck_workshop_settings_callout_fee"),
        CheckConstraint("mileage_rate IS NULL OR mileage_rate >= 0", name="ck_workshop_settings_mileage_rate"),
        CheckConstraint("vat_percent >= 0 AND vat_percent <= 100", name="ck_workshop_settings_vat_percent"),
        CheckConstraint("callout_radius_km >= 0", name="ck_workshop_settings_callout_radius_km"),
        CheckConstraint(
            "parts_markup_percent IS NULL OR parts_markup_percent >= 0",
            name="ck_workshop_settings_parts_markup_percent",
        ),
        CheckConstraint(
            "free_support_minutes >= 0 AND free_support_minutes <= 240",
            name="ck_workshop_settings_free_support_minutes",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_workshop_settings_tenant_id_tenants"),
        primary_key=True,
    )
    hourly_rate: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    # NULL: travel time at the hourly rate.
    travel_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    # NULL: not set; such rows wait for the office to price them.
    callout_fee: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    # Per kilometre.
    mileage_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    vat_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    # Within this distance one way a visit costs the call-out fee, once per
    # customer and day; beyond it, the kilometres there and back.
    callout_radius_km: Mapped[Decimal] = mapped_column(
        Numeric(6, 1), nullable=False, default=Decimal("50"), server_default="50",
    )
    # Added to the purchase price of a part that has no sales price when it
    # is received. NULL: the office prices it.
    parts_markup_percent: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    # A support call of at most this many minutes is not invoiced.
    free_support_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=10, server_default="10")
    # The clock starts when a technician opens a new job of their own.
    auto_start_clock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    # The report of how attendance and jobs compare, per person. Off until
    # whoever leads the company has informed the staff and turned it on.
    staff_report_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    # The seller on the customer documents: name, org.nr, VAT number,
    # F-skatt, address, bankgiro, contact and payment terms
    # (billing.COMPANY_FIELDS). NULL: not given; the PDFs then show
    # "[FYLL I: ...]" placeholders.
    company_details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # The company's logo on its documents: a PNG of at most 600 x 600
    # pixels written by the server (company_logo.py). NULL: no logo.
    logo_png: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    logo_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_workshop_settings_updated_by_users"),
        nullable=True,
    )


class WorkOrderPartPriceDB(Base):
    """The office's price of a part on one work order, in place of the
    part's sales price."""

    __tablename__ = "work_order_part_prices"

    __table_args__ = (
        UniqueConstraint("work_order_id", "part_id", name="uq_work_order_part_prices_part"),
        CheckConstraint("unit_price >= 0", name="ck_work_order_part_prices_unit_price"),
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"],
            ["work_orders.id", "work_orders.tenant_id"],
            name="fk_work_order_part_prices_work_order_same_tenant",
        ),
        ForeignKeyConstraint(
            ["part_id", "tenant_id"],
            ["parts.id", "parts.tenant_id"],
            name="fk_work_order_part_prices_part_same_tenant",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_work_order_part_prices_tenant_id_tenants"),
        nullable=False,
    )
    work_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    set_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_order_part_prices_set_by_users"),
        nullable=False,
    )
    set_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )


class InvoiceBasisDB(Base):
    """The invoice basis of an invoiced work order, frozen when the office
    marks it invoiced: what the customer is billed, with prices and VAT as
    they were then. Rows are never changed or deleted (a trigger refuses).

    An invoice that was wrong is taken back by a row of its own that negates
    it (kind "void" or "credit", `corrects_id`, with a reason); the order is
    then corrected and invoiced again as the next version."""

    __tablename__ = "invoice_bases"

    __table_args__ = (
        UniqueConstraint("work_order_id", "version", name="uq_invoice_bases_work_order_version"),
        # An invoice is taken back at most once.
        UniqueConstraint("corrects_id", name="uq_invoice_bases_corrects"),
        CheckConstraint(_in("kind", INVOICE_KINDS), name="ck_invoice_bases_kind"),
        CheckConstraint(
            "(kind = 'invoice') = (corrects_id IS NULL)"
            " AND (kind = 'invoice' OR btrim(coalesce(reason, '')) <> '')",
            name="ck_invoice_bases_correction",
        ),
        ForeignKeyConstraint(
            ["corrects_id", "tenant_id"],
            ["invoice_bases.id", "invoice_bases.tenant_id"],
            name="fk_invoice_bases_corrects_same_tenant",
        ),
        UniqueConstraint("id", "tenant_id", name="uq_invoice_bases_id_tenant"),
        CheckConstraint("vat_percent >= 0 AND vat_percent <= 100", name="ck_invoice_bases_vat_percent"),
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"],
            ["work_orders.id", "work_orders.tenant_id"],
            name="fk_invoice_bases_work_order_same_tenant",
        ),
        ForeignKeyConstraint(
            ["customer_id", "tenant_id"],
            ["customers.id", "customers.tenant_id"],
            name="fk_invoice_bases_customer_same_tenant",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_invoice_bases_tenant_id_tenants"),
        nullable=False,
    )
    work_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    order_number: Mapped[str] = mapped_column(String(100), nullable=False)
    # 1 for the order's first basis, then one more for each.
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default="invoice", server_default="invoice")
    corrects_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The customer as it was billed; the id links to the register.
    customer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    customer_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    customer_org_number: Mapped[str | None] = mapped_column(String(20), nullable=True)
    customer_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    customer_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    customer_terms: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "MK-0877 Scania R450, KLM 482"
    machine: Mapped[str | None] = mapped_column(String(400), nullable=True)
    work_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    vat_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    net_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    vat_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_invoice_bases_created_by_users"),
        nullable=False,
    )

    lines: Mapped[list["InvoiceBasisLineDB"]] = relationship(
        lazy="selectin",
        order_by="InvoiceBasisLineDB.position",
        primaryjoin="and_(InvoiceBasisLineDB.basis_id == InvoiceBasisDB.id, "
                    "InvoiceBasisLineDB.tenant_id == InvoiceBasisDB.tenant_id)",
        foreign_keys="[InvoiceBasisLineDB.basis_id, InvoiceBasisLineDB.tenant_id]",
        viewonly=True,
    )


class InvoiceBasisLineDB(Base):
    """One row of a frozen invoice basis."""

    __tablename__ = "invoice_basis_lines"

    __table_args__ = (
        UniqueConstraint("basis_id", "position", name="uq_invoice_basis_lines_position"),
        CheckConstraint(_in("kind", INVOICE_LINE_KINDS), name="ck_invoice_basis_lines_kind"),
        CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_invoice_basis_lines_discount_percent",
        ),
        ForeignKeyConstraint(
            ["basis_id", "tenant_id"],
            ["invoice_bases.id", "invoice_bases.tenant_id"],
            name="fk_invoice_basis_lines_basis_same_tenant",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_invoice_basis_lines_tenant_id_tenants"),
        nullable=False,
    )
    basis_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    # The part or the travel row the line came from.
    ref_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    article_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    discount_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    # The office set the line's price on the order.
    price_adjusted: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")


class PartDB(Base):
    __tablename__ = "parts"

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "article_number",
            name="uq_parts_tenant_article_number",
        ),
        # Target for composite foreign keys that enforce same-tenant references.
        UniqueConstraint(
            "id",
            "tenant_id",
            name="uq_parts_id_tenant",
        ),
        ForeignKeyConstraint(
            ["default_location_id", "tenant_id"],
            ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_parts_default_location_same_tenant",
        ),
        ForeignKeyConstraint(
            ["supplier_id", "tenant_id"],
            ["suppliers.id", "suppliers.tenant_id"],
            name="fk_parts_supplier_same_tenant",
        ),
        CheckConstraint(
            "max_level IS NULL OR (max_level >= 0 AND (min_level IS NULL OR max_level >= min_level))",
            name="ck_parts_max_level",
        ),
        CheckConstraint(
            "lead_time_days IS NULL OR lead_time_days BETWEEN 0 AND 365",
            name="ck_parts_lead_time_days",
        ),
        CheckConstraint(
            "supplier_article_number IS NULL OR (supplier_article_number = btrim(supplier_article_number) "
            "AND supplier_article_number <> '')",
            name="ck_parts_supplier_article_number",
        ),
        CheckConstraint(
            "min_order_quantity IS NULL OR min_order_quantity > 0",
            name="ck_parts_min_order_quantity",
        ),
        CheckConstraint(
            "replacement_number IS NULL OR (replacement_number = btrim(replacement_number) "
            "AND replacement_number <> '')",
            name="ck_parts_replacement_number",
        ),
        CheckConstraint(
            "unit_price >= 0",
            name="ck_parts_unit_price_nonnegative",
        ),
        CheckConstraint(
            "purchase_price IS NULL OR purchase_price >= 0",
            name="ck_parts_purchase_price_nonnegative",
        ),
        CheckConstraint(
            "min_level IS NULL OR min_level >= 0",
            name="ck_parts_min_level_nonnegative",
        ),
        CheckConstraint(
            "unit <> '' AND unit = btrim(unit)",
            name="ck_parts_unit_trimmed",
        ),
        CheckConstraint(
            "tracking IN ({})".format(", ".join(f"'{kind}'" for kind in TRACKING_KINDS)),
            name="ck_parts_tracking",
        ),
        # One serial number is one unit.
        CheckConstraint(
            "tracking <> 'serial' OR whole_units",
            name="ck_parts_serial_whole_units",
        ),
        # A best-before date belongs to a batch or a serial number.
        CheckConstraint(
            "NOT tracks_best_before OR tracking <> 'none'",
            name="ck_parts_best_before_tracked",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )

    article_number: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # The unit stock is kept and sold in, e.g. "st", "l" or "m".
    unit: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        default="st",
        server_default="st",
    )

    # True: only whole units are taken, received and counted. False for
    # parts sold by the litre, metre or kilogram (three decimals).
    whole_units: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="true",
    )

    # Sales price per unit, excluding VAT, used on the invoice basis.
    unit_price: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )

    # Purchase price per unit, excluding VAT: the stock value and the value
    # of count differences. NULL when it is not known.
    purchase_price: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 2),
        nullable=True,
    )

    # Stock below this level is shown as a warning. NULL: no minimum.
    min_level: Mapped[Decimal | None] = mapped_column(
        QUANTITY,
        nullable=True,
    )

    # What a purchase suggestion fills the stock up to. NULL: twice the
    # minimum level.
    max_level: Mapped[Decimal | None] = mapped_column(QUANTITY, nullable=True)

    # Who the part is usually bought from, and the supplier's own number
    # for it (what goes on the purchase order).
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    supplier_article_number: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Days from ordering to delivery, as a note for the buyer.
    lead_time_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The smallest quantity the supplier sells.
    min_order_quantity: Mapped[Decimal | None] = mapped_column(QUANTITY, nullable=True)
    # The supplier no longer sells the article, and the number it names
    # instead. Another article: whether it fits is for a person to say.
    discontinued: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    replacement_number: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # File name of the part's image under STORAGE_DIR/part-images/<tenant>.
    # A new name for every upload, so a replaced image is never served
    # from a stale cache. NULL: no image.
    image_file: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    # Where the part is normally kept: receipts go here unless another
    # location is given, and it is shown as the part's shelf. NULL: the
    # tenant's default location.
    default_location_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        # Enforced by the composite (default_location_id, tenant_id) key.
        nullable=True,
    )

    # One of TRACKING_KINDS. For "batch" and "serial" every movement names
    # a lot (stock_lots), which the ledger trigger enforces; changed only
    # through PartsService.change_tracking, which moves the stock into or
    # out of lots.
    tracking: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        default="none",
        server_default="none",
    )

    # Every lot of the part has a best-before date, which receipts must
    # give for a new lot. Withdrawals then take the lot that expires
    # first (FEFO).
    tracks_best_before: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Read-only view of the number history. Rows are written explicitly by
    # the service; viewonly prevents ORM cascades from ever deleting or
    # rewriting history rows.
    numbers: Mapped[list["PartNumberDB"]] = relationship(
        viewonly=True,
        order_by="PartNumberDB.sequence",
    )

    barcodes: Mapped[list["PartBarcodeDB"]] = relationship(
        viewonly=True,
        order_by="PartBarcodeDB.created_at",
    )

    # Stock per location, written only by the ledger (stock_movements).
    balances: Mapped[list["StockBalanceDB"]] = relationship(
        viewonly=True,
        lazy="selectin",
        order_by="StockBalanceDB.location_id",
    )

    default_location: Mapped["StockLocationDB | None"] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="PartDB.default_location_id == StockLocationDB.id",
        foreign_keys="PartDB.default_location_id",
    )

    # Stock per lot and location, written only by the ledger.
    lot_balances: Mapped[list["StockLotBalanceDB"]] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="and_(PartDB.id == StockLotBalanceDB.part_id, "
                    "PartDB.tenant_id == StockLotBalanceDB.tenant_id)",
        foreign_keys="[StockLotBalanceDB.part_id, StockLotBalanceDB.tenant_id]",
    )

    @property
    def earliest_best_before(self) -> date | None:
        """The first best-before date among lots that are in stock."""
        totals: dict[uuid.UUID, Decimal] = {}
        dates: dict[uuid.UUID, date | None] = {}
        for balance in self.lot_balances:
            totals[balance.lot_id] = totals.get(balance.lot_id, Decimal("0")) + balance.quantity
            dates[balance.lot_id] = balance.lot.best_before
        in_stock = [
            dates[lot_id] for lot_id, total in totals.items()
            if total > 0 and dates[lot_id] is not None
        ]
        return min(in_stock, default=None)

    @property
    def stock_quantity(self) -> Decimal:
        """Total stock over all locations; may be negative."""
        return sum((balance.quantity for balance in self.balances), Decimal("0"))

    @property
    def needs_count(self) -> bool:
        """Some location of the part is flagged for a count."""
        return any(balance.needs_count for balance in self.balances)

    @property
    def stock_balances(self) -> list["StockBalanceDB"]:
        """Locations that hold stock of the part or are flagged."""
        return [b for b in self.balances if b.quantity != 0 or b.needs_count]

    @property
    def location(self) -> str | None:
        """Code of the default location, shown as the part's shelf."""
        return self.default_location.code if self.default_location else None

    @property
    def below_minimum(self) -> bool:
        return self.min_level is not None and self.stock_quantity < self.min_level

    @property
    def has_image(self) -> bool:
        return self.image_file is not None

    @property
    def aliases(self) -> list[str]:
        return [
            number.number
            for number in self.numbers
            if number.kind == "alias" and number.retired_at is None
        ]

    @property
    def retired_numbers(self) -> list["PartNumberDB"]:
        """Summary of retired numbers, for historical search matches.

        One entry per normalized number (its most recent retirement), and
        none for numbers that are active on this part again. The full
        history is available from GET /workshop/parts/{id}/numbers.
        """
        active = {
            number.normalized_number
            for number in self.numbers
            if number.retired_at is None
        }

        latest: dict[str, PartNumberDB] = {}
        for number in self.numbers:  # ordered by sequence
            if (
                number.retired_at is not None
                and number.normalized_number not in active
            ):
                latest.pop(number.normalized_number, None)
                latest[number.normalized_number] = number

        return list(latest.values())


class PartNumberDB(Base):
    """Primary numbers and aliases of a part, including retired ones.

    `parts.article_number` mirrors the active primary row. Rows are never
    deleted or rewritten: retiring a number only sets retired_at/retired_by.
    """

    __tablename__ = "part_numbers"

    __table_args__ = (
        ForeignKeyConstraint(
            ["part_id", "tenant_id"],
            ["parts.id", "parts.tenant_id"],
            name="fk_part_numbers_part_same_tenant",
        ),
        CheckConstraint(
            "kind IN ('primary', 'alias')",
            name="ck_part_numbers_kind",
        ),
        # See app/workshop/part_number_rules.py for the rule.
        CheckConstraint(
            "btrim(number) <> ''",
            name="ck_part_numbers_number_not_blank",
        ),
        CheckConstraint(
            "number = btrim(number)",
            name="ck_part_numbers_number_trimmed",
        ),
        CheckConstraint(
            f"number !~ '{FORBIDDEN_POSTGRES_CLASS}'",
            name="ck_part_numbers_allowed_characters",
        ),
        CheckConstraint(
            "retired_by IS NULL OR retired_at IS NOT NULL",
            name="ck_part_numbers_retired_by_requires_retired_at",
        ),
        # An active number (primary or alias) belongs to one part per
        # tenant. Retired numbers are excluded, so they may be reused.
        Index(
            "uq_part_numbers_active_number",
            "tenant_id",
            "normalized_number",
            unique=True,
            postgresql_where=text("retired_at IS NULL"),
        ),
        # At most one active primary number per part.
        Index(
            "uq_part_numbers_active_primary",
            "part_id",
            unique=True,
            postgresql_where=text("kind = 'primary' AND retired_at IS NULL"),
        ),
        Index(
            "ix_part_numbers_tenant_number",
            "tenant_id",
            "normalized_number",
        ),
        # History is ordered by sequence within a part.
        Index("ix_part_numbers_part_sequence", "part_id", "sequence"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    # Insertion order assigned by the database. created_at can tie for rows
    # written in the same transaction; sequence never does, so it is the
    # stable history order.
    sequence: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        nullable=False,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id"),
        nullable=False,
    )

    part_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        # Enforced by the composite (part_id, tenant_id) foreign key.
        nullable=False,
    )

    # As entered, trimmed.
    number: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    # The single definition of normalization: computed by the database so
    # application code and migrations can never disagree.
    normalized_number: Mapped[str] = mapped_column(
        String(100),
        Computed("upper(btrim(number))", persisted=True),
    )

    kind: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    note: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # NULL for rows created by the migration backfill.
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    retired_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    retired_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )


class PartBarcodeDB(Base):
    """A barcode printed on a part or its package.

    Scanning it gives the part and `factor` units of it: a box barcode with
    factor 12 adds 12 pieces. A code identifies one thing in the tenant: it
    is never also an active article number or alias (checked by
    PartsService under an advisory lock on the code).
    """

    __tablename__ = "part_barcodes"

    __table_args__ = (
        ForeignKeyConstraint(
            ["part_id", "tenant_id"],
            ["parts.id", "parts.tenant_id"],
            name="fk_part_barcodes_part_same_tenant",
        ),
        CheckConstraint(
            "symbology IN ({})".format(
                ", ".join(f"'{name}'" for name in BARCODE_SYMBOLOGIES)
            ),
            name="ck_part_barcodes_symbology",
        ),
        CheckConstraint(
            "code <> '' AND code = btrim(code)",
            name="ck_part_barcodes_code_trimmed",
        ),
        CheckConstraint(
            f"code !~ '{FORBIDDEN_POSTGRES_CLASS}'",
            name="ck_part_barcodes_allowed_characters",
        ),
        CheckConstraint(
            "package IS NULL OR (package <> '' AND package = btrim(package))",
            name="ck_part_barcodes_package_trimmed",
        ),
        CheckConstraint(
            "factor > 0",
            name="ck_part_barcodes_factor_positive",
        ),
        Index(
            "uq_part_barcodes_tenant_code",
            "tenant_id",
            "normalized_code",
            unique=True,
        ),
        Index("ix_part_barcodes_part_id", "part_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", name="fk_part_barcodes_tenant_id_tenants"),
        nullable=False,
    )

    part_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        # Enforced by the composite (part_id, tenant_id) foreign key.
        nullable=False,
    )

    code: Mapped[str] = mapped_column(String(100), nullable=False)

    # Same normalization as part_numbers.normalized_number, so a scanned
    # code is compared the same way whichever table it is in.
    normalized_code: Mapped[str] = mapped_column(
        String(100),
        Computed("upper(btrim(code))", persisted=True),
    )

    symbology: Mapped[str] = mapped_column(String(20), nullable=False)

    # What the code is printed on, e.g. "kartong". NULL: a single unit.
    package: Mapped[str | None] = mapped_column(String(30), nullable=True)

    # Units of the part per scan.
    factor: Mapped[Decimal] = mapped_column(
        QUANTITY,
        nullable=False,
        default=Decimal("1"),
        server_default="1",
    )

    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_part_barcodes_created_by_users"),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class PartWithdrawalDB(Base):
    __tablename__ = "part_withdrawals"

    __table_args__ = (
        CheckConstraint(
            "quantity > 0",
            name="ck_part_withdrawals_quantity_positive",
        ),
        ForeignKeyConstraint(
            ["part_id", "tenant_id"],
            ["parts.id", "parts.tenant_id"],
            name="fk_part_withdrawals_part_same_tenant",
        ),
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"],
            ["work_orders.id", "work_orders.tenant_id"],
            name="fk_part_withdrawals_work_order_same_tenant",
        ),
        ForeignKeyConstraint(
            ["location_id", "tenant_id"],
            ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_part_withdrawals_location_same_tenant",
        ),
        UniqueConstraint("id", "tenant_id", name="uq_part_withdrawals_id_tenant"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )

    part_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        # References are enforced by the composite (id, tenant_id) foreign keys
        # in __table_args__, which also guarantee the same tenant.
        nullable=False,
    )

    work_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        # References are enforced by the composite (id, tenant_id) foreign keys
        # in __table_args__, which also guarantee the same tenant.
        nullable=False,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
    )

    quantity: Mapped[Decimal] = mapped_column(
        QUANTITY,
        nullable=False,
    )

    # Where the material was taken from.
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        # Enforced by the composite (location_id, tenant_id) foreign key.
        nullable=False,
    )

    # How much of `quantity` the location's recorded stock did not cover.
    # The part was there but not in the system; the withdrawal is still
    # registered so the technician is never blocked, the location's
    # balance goes below zero and it is flagged for a count.
    shortfall: Mapped[Decimal] = mapped_column(
        QUANTITY,
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # The document's ledger rows: one per lot for a tracked part.
    movements: Mapped[list["StockMovementDB"]] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="PartWithdrawalDB.id == StockMovementDB.withdrawal_id",
        foreign_keys="StockMovementDB.withdrawal_id",
        order_by="StockMovementDB.sequence",
    )

    @property
    def lots(self) -> list[dict]:
        return document_lots(self.movements, "withdrawal")


class PartReturnDB(Base):
    """Unused material returned from a work order to stock.

    The counterpart of a withdrawal. Never changed or deleted; the net
    quantity of a part on a work order is withdrawals minus returns.
    """

    __tablename__ = "part_returns"

    __table_args__ = (
        CheckConstraint(
            "quantity > 0",
            name="ck_part_returns_quantity_positive",
        ),
        ForeignKeyConstraint(
            ["part_id", "tenant_id"],
            ["parts.id", "parts.tenant_id"],
            name="fk_part_returns_part_same_tenant",
        ),
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"],
            ["work_orders.id", "work_orders.tenant_id"],
            name="fk_part_returns_work_order_same_tenant",
        ),
        ForeignKeyConstraint(
            ["location_id", "tenant_id"],
            ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_part_returns_location_same_tenant",
        ),
        UniqueConstraint("id", "tenant_id", name="uq_part_returns_id_tenant"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )

    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    work_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
    )

    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)

    # Where the material was put back.
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        # Enforced by the composite (location_id, tenant_id) foreign key.
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # The document's ledger rows: one per lot for a tracked part.
    movements: Mapped[list["StockMovementDB"]] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="PartReturnDB.id == StockMovementDB.return_id",
        foreign_keys="StockMovementDB.return_id",
        order_by="StockMovementDB.sequence",
    )

    @property
    def lots(self) -> list[dict]:
        return document_lots(self.movements, "return")


class StockReceiptDB(Base):
    """Material received into stock (goods receipt).

    Each receipt increases the part's stock in the same transaction, under
    the same row lock as withdrawals and reconciliations. Receipts are never
    changed or deleted, so they form the audit record of every increase.

    idempotency_key identifies one logical receipt, chosen by the client.
    The unique constraint guarantees that a repeated request (e.g. a retry
    after a network error) cannot register the same receipt twice.
    """

    __tablename__ = "stock_receipts"

    __table_args__ = (
        CheckConstraint(
            "quantity > 0",
            name="ck_stock_receipts_quantity_positive",
        ),
        CheckConstraint(
            "reference IS NULL OR (btrim(reference) <> '' "
            "AND reference = btrim(reference))",
            name="ck_stock_receipts_reference_trimmed",
        ),
        ForeignKeyConstraint(
            ["part_id", "tenant_id"],
            ["parts.id", "parts.tenant_id"],
            name="fk_stock_receipts_part_same_tenant",
        ),
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"],
            ["work_orders.id", "work_orders.tenant_id"],
            name="fk_stock_receipts_work_order_same_tenant",
        ),
        UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_stock_receipts_tenant_idempotency_key",
        ),
        ForeignKeyConstraint(
            ["location_id", "tenant_id"],
            ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_stock_receipts_location_same_tenant",
        ),
        UniqueConstraint("id", "tenant_id", name="uq_stock_receipts_id_tenant"),
        ForeignKeyConstraint(
            ["purchase_order_line_id", "tenant_id"],
            ["purchase_order_lines.id", "purchase_order_lines.tenant_id"],
            name="fk_stock_receipts_purchase_order_line_same_tenant",
        ),
        Index("ix_stock_receipts_purchase_order_line", "purchase_order_line_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )

    part_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        # References are enforced by the composite (id, tenant_id) foreign key
        # in __table_args__, which also guarantees the same tenant.
        nullable=False,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
    )

    quantity: Mapped[Decimal] = mapped_column(
        QUANTITY,
        nullable=False,
    )

    # Free-text reference such as a delivery note or purchase order number.
    reference: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    # The purchase order line this delivery is for; its received quantity
    # grows by the receipt's. NULL: goods received without an order.
    purchase_order_line_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
    )

    # Where the goods were put. Goods received straight onto a work order
    # pass through this location (in and out in the same transaction).
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        # Enforced by the composite (location_id, tenant_id) foreign key.
        nullable=False,
    )

    # From the Idempotency-Key request header; unique per tenant.
    # Goods ordered for a specific repair: received and put straight on
    # this work order (a withdrawal is registered in the same transaction).
    work_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
    )

    idempotency_key: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # The document's ledger rows: one per lot for a tracked part.
    movements: Mapped[list["StockMovementDB"]] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="StockReceiptDB.id == StockMovementDB.receipt_id",
        foreign_keys="StockMovementDB.receipt_id",
        order_by="StockMovementDB.sequence",
    )

    @property
    def lots(self) -> list[dict]:
        return document_lots(self.movements, "receipt")


class ReconciliationDB(Base):
    __tablename__ = "reconciliations"

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_reconciliations_status",
        ),
        CheckConstraint(
            "actual_quantity >= 0",
            name="ck_reconciliations_actual_nonnegative",
        ),
        ForeignKeyConstraint(
            ["part_id", "tenant_id"],
            ["parts.id", "parts.tenant_id"],
            name="fk_reconciliations_part_same_tenant",
        ),
        ForeignKeyConstraint(
            ["location_id", "tenant_id"],
            ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_reconciliations_location_same_tenant",
        ),
        ForeignKeyConstraint(
            ["lot_id", "tenant_id", "part_id"],
            ["stock_lots.id", "stock_lots.tenant_id", "stock_lots.part_id"],
            name="fk_reconciliations_lot_same_part",
        ),
        UniqueConstraint("id", "tenant_id", name="uq_reconciliations_id_tenant"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )

    part_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        # References are enforced by the composite (id, tenant_id) foreign keys
        # in __table_args__, which also guarantee the same tenant.
        nullable=False,
    )

    # The counted location.
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        # Enforced by the composite (location_id, tenant_id) foreign key.
        nullable=False,
    )

    # The counted lot, for a part tracked per batch or serial number:
    # the count is then of that lot at the location.
    lot_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        # Enforced by the composite (lot_id, tenant_id, part_id) key.
        nullable=True,
    )

    # The recorded stock of the location (of the lot, if any) when the
    # count was registered; below zero when more was taken than the
    # system knew of.
    expected_quantity: Mapped[Decimal] = mapped_column(
        QUANTITY,
        nullable=False,
    )

    actual_quantity: Mapped[Decimal] = mapped_column(
        QUANTITY,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="pending",
    )

    notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # Who registered the count. NULL for reconciliations created before
    # this was recorded (migration b5e2d8c4f1a9); always set by the API.
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_reconciliations_created_by_users",
        ),
        nullable=True,
    )

    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )

    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    lot: Mapped["StockLotDB | None"] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="ReconciliationDB.lot_id == StockLotDB.id",
        foreign_keys="ReconciliationDB.lot_id",
    )

    @property
    def lot_number(self) -> str | None:
        return self.lot.number if self.lot else None

    @property
    def lot_best_before(self) -> date | None:
        return self.lot.best_before if self.lot else None


class StockLocationDB(Base):
    """A place where stock is kept: warehouse, zone, shelf, bin or vehicle.

    The tree is warehouse -> zone -> shelf -> bin; a shelf may also sit
    directly in a warehouse. A vehicle is a technician's van, a location
    of its own without a parent. The database trigger
    stock_locations_check_parent enforces the tree (see the migration).

    Locations are archived, never deleted: documents and the ledger point
    at them. An archived location takes no new stock, and its code can be
    used again.
    """

    __tablename__ = "stock_locations"

    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_stock_locations_id_tenant"),
        ForeignKeyConstraint(
            ["parent_id", "tenant_id"],
            ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_stock_locations_parent_same_tenant",
        ),
        CheckConstraint(
            "kind IN ({})".format(", ".join(f"'{kind}'" for kind in LOCATION_KINDS)),
            name="ck_stock_locations_kind",
        ),
        CheckConstraint(
            "code <> '' AND code = btrim(code) AND code = upper(code)",
            name="ck_stock_locations_code_trimmed",
        ),
        CheckConstraint(
            "name <> '' AND name = btrim(name)",
            name="ck_stock_locations_name_trimmed",
        ),
        # Only a vehicle belongs to a technician, and it always does.
        CheckConstraint(
            "(kind = 'vehicle') = (technician_id IS NOT NULL)",
            name="ck_stock_locations_vehicle_technician",
        ),
        CheckConstraint(
            "NOT is_default OR (kind <> 'vehicle' AND archived_at IS NULL)",
            name="ck_stock_locations_default_kind",
        ),
        Index(
            "uq_stock_locations_tenant_code_active",
            "tenant_id",
            "code",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
        Index(
            "uq_stock_locations_tenant_default",
            "tenant_id",
            unique=True,
            postgresql_where=text("is_default"),
        ),
        Index(
            "uq_stock_locations_tenant_vehicle_technician",
            "tenant_id",
            "technician_id",
            unique=True,
            postgresql_where=text("technician_id IS NOT NULL AND archived_at IS NULL"),
        ),
        Index("ix_stock_locations_parent_id", "parent_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", name="fk_stock_locations_tenant_id_tenants"),
        nullable=False,
    )

    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        # Enforced by the composite (parent_id, tenant_id) foreign key.
        nullable=True,
    )

    kind: Mapped[str] = mapped_column(String(20), nullable=False)

    # Short code on the label, unique among the tenant's active locations,
    # e.g. "HL", "A", "14B" or "BIL-3". Stored in upper case.
    code: Mapped[str] = mapped_column(String(30), nullable=False)

    name: Mapped[str] = mapped_column(String(100), nullable=False)

    # The van's technician (vehicles only).
    technician_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_stock_locations_technician_id_users"),
        nullable=True,
    )

    # Where stock goes when nothing else is given: exactly one per tenant.
    is_default: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )

    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_stock_locations_created_by_users"),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    archived_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_stock_locations_archived_by_users"),
        nullable=True,
    )


class StockBalanceDB(Base):
    """Stock of one part at one location.

    Written only by the ledger: the trigger on stock_movements adds every
    movement to its balance in the same statement, and the trigger
    stock_balances_guard refuses any other change of the quantity. The
    quantity may go below zero (more was taken than the system knew of);
    the balance is then flagged for a count until a count is approved.
    """

    __tablename__ = "stock_balances"

    __table_args__ = (
        ForeignKeyConstraint(
            ["part_id", "tenant_id"],
            ["parts.id", "parts.tenant_id"],
            name="fk_stock_balances_part_same_tenant",
        ),
        ForeignKeyConstraint(
            ["location_id", "tenant_id"],
            ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_stock_balances_location_same_tenant",
        ),
        Index("ix_stock_balances_location_id", "location_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", name="fk_stock_balances_tenant_id_tenants"),
        primary_key=True,
    )

    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)

    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)

    quantity: Mapped[Decimal] = mapped_column(
        QUANTITY,
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )

    # Set by the ledger when the balance goes below zero, and by the
    # migration for parts that were flagged; cleared by an approved count.
    needs_count: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )

    location: Mapped["StockLocationDB"] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="StockBalanceDB.location_id == StockLocationDB.id",
        foreign_keys="StockBalanceDB.location_id",
    )

    @property
    def location_code(self) -> str:
        return self.location.code


class StockTransferDB(Base):
    """Stock moved from one location to another, e.g. to a van.

    Recorded as two ledger rows (transfer_out and transfer_in). Never
    changed or deleted. idempotency_key works as for receipts: a repeated
    request returns the first transfer instead of moving stock twice.
    """

    __tablename__ = "stock_transfers"

    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_stock_transfers_quantity_positive"),
        CheckConstraint(
            "from_location_id <> to_location_id",
            name="ck_stock_transfers_different_locations",
        ),
        ForeignKeyConstraint(
            ["part_id", "tenant_id"],
            ["parts.id", "parts.tenant_id"],
            name="fk_stock_transfers_part_same_tenant",
        ),
        ForeignKeyConstraint(
            ["from_location_id", "tenant_id"],
            ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_stock_transfers_from_location_same_tenant",
        ),
        ForeignKeyConstraint(
            ["to_location_id", "tenant_id"],
            ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_stock_transfers_to_location_same_tenant",
        ),
        UniqueConstraint("id", "tenant_id", name="uq_stock_transfers_id_tenant"),
        UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_stock_transfers_tenant_idempotency_key",
        ),
        Index("ix_stock_transfers_tenant_id_created_at", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", name="fk_stock_transfers_tenant_id_tenants"),
        nullable=False,
    )

    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    from_location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    to_location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_stock_transfers_user_id_users"),
        nullable=False,
    )

    idempotency_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # The document's ledger rows: one per lot for a tracked part.
    movements: Mapped[list["StockMovementDB"]] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="StockTransferDB.id == StockMovementDB.transfer_id",
        foreign_keys="StockMovementDB.transfer_id",
        order_by="StockMovementDB.sequence",
    )

    @property
    def lots(self) -> list[dict]:
        return document_lots(self.movements, "transfer_out")


class StockLotDB(Base):
    """A batch or a serial number of a part.

    Created when a lot first appears: at a receipt, a count, a change of
    the part's tracking, or a withdrawal or transfer of a lot the system
    did not know of. Never deleted; its history is the ledger rows that
    name it. A serial number is a lot of at most one unit per location
    (enforced by the ledger trigger).
    """

    __tablename__ = "stock_lots"

    __table_args__ = (
        ForeignKeyConstraint(
            ["part_id", "tenant_id"],
            ["parts.id", "parts.tenant_id"],
            name="fk_stock_lots_part_same_tenant",
        ),
        # The same rule as article numbers (part_number_rules.py).
        CheckConstraint(
            "btrim(number) <> '' AND number = btrim(number)",
            name="ck_stock_lots_number_trimmed",
        ),
        CheckConstraint(
            f"number !~ '{FORBIDDEN_POSTGRES_CLASS}'",
            name="ck_stock_lots_allowed_characters",
        ),
        UniqueConstraint(
            "tenant_id", "part_id", "normalized_number",
            name="uq_stock_lots_part_number",
        ),
        # Target for the composite foreign keys that keep a lot on its part.
        UniqueConstraint("id", "tenant_id", "part_id", name="uq_stock_lots_id_tenant_part"),
        # Scanning a serial number finds its lot whatever the part.
        Index("ix_stock_lots_tenant_number", "tenant_id", "normalized_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", name="fk_stock_lots_tenant_id_tenants"),
        nullable=False,
    )

    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    # The batch or serial number as printed on the goods.
    number: Mapped[str] = mapped_column(String(100), nullable=False)

    # Same normalization as part numbers and barcodes.
    normalized_number: Mapped[str] = mapped_column(
        String(100),
        Computed("upper(btrim(number))", persisted=True),
    )

    # NULL when not known (a part without best-before dates, or a lot that
    # first appeared at a withdrawal). Can be corrected afterwards.
    best_before: Mapped[date | None] = mapped_column(Date, nullable=True)

    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_stock_lots_created_by_users"),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class StockLotBalanceDB(Base):
    """Stock of one lot of a part at one location.

    Written only by the ledger trigger, like stock_balances; for a tracked
    part the lots at a location add up to the location's balance. May go
    below zero, and the location's balance is then flagged for a count.
    """

    __tablename__ = "stock_lot_balances"

    __table_args__ = (
        ForeignKeyConstraint(
            ["lot_id", "tenant_id", "part_id"],
            ["stock_lots.id", "stock_lots.tenant_id", "stock_lots.part_id"],
            name="fk_stock_lot_balances_lot_same_part",
        ),
        ForeignKeyConstraint(
            ["location_id", "tenant_id"],
            ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_stock_lot_balances_location_same_tenant",
        ),
        Index("ix_stock_lot_balances_lot_id", "lot_id"),
        Index("ix_stock_lot_balances_location_id", "location_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", name="fk_stock_lot_balances_tenant_id_tenants"),
        primary_key=True,
    )

    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)

    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)

    lot_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)

    quantity: Mapped[Decimal] = mapped_column(
        QUANTITY,
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )

    lot: Mapped["StockLotDB"] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="StockLotBalanceDB.lot_id == StockLotDB.id",
        foreign_keys="StockLotBalanceDB.lot_id",
    )

    location: Mapped["StockLocationDB"] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="StockLotBalanceDB.location_id == StockLocationDB.id",
        foreign_keys="StockLotBalanceDB.location_id",
    )

    @property
    def location_code(self) -> str:
        return self.location.code


class PartTrackingChangeDB(Base):
    """A change of how a part is traced (none, batch or serial).

    The document of the tracking_change rows in the ledger that move the
    part's stock into lots (or out of them) at every location; the
    balances of the locations do not change. Never changed or deleted.
    """

    __tablename__ = "part_tracking_changes"

    __table_args__ = (
        CheckConstraint(
            "from_tracking IN ({0}) AND to_tracking IN ({0}) AND from_tracking <> to_tracking".format(
                ", ".join(f"'{kind}'" for kind in TRACKING_KINDS)
            ),
            name="ck_part_tracking_changes_tracking",
        ),
        ForeignKeyConstraint(
            ["part_id", "tenant_id"],
            ["parts.id", "parts.tenant_id"],
            name="fk_part_tracking_changes_part_same_tenant",
        ),
        UniqueConstraint("id", "tenant_id", name="uq_part_tracking_changes_id_tenant"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", name="fk_part_tracking_changes_tenant_id_tenants"),
        nullable=False,
    )

    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    from_tracking: Mapped[str] = mapped_column(String(10), nullable=False)

    to_tracking: Mapped[str] = mapped_column(String(10), nullable=False)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_part_tracking_changes_user_id_users"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


# Stock counts (inventeringar): a count of many balances at once, by any
# number of people, reviewed and approved as a whole.

# full: everything in stock under a location (or everywhere); rolling: the
# parts counted longest ago; flagged: the balances flagged for a count.
STOCK_COUNT_KINDS = ("full", "rolling", "flagged")

# counting -> review -> approved; cancelled from either of the first two.
# A recount sends a count in review back to counting.
STOCK_COUNT_STATUSES = ("counting", "review", "approved", "cancelled")

# Why a counted quantity differs from the expected one.
COUNT_REASONS = (
    "damaged", "expired", "shrinkage", "misplaced", "registration_error", "found", "other",
)


class StockCountDB(Base):
    """One count (inventering) of many balances.

    Its lines are the balances to count, chosen when it is created. While
    it is counting, anyone who may count adds entries; the sum of a line's
    entries in its current round is the counted quantity. Approval posts
    the differences to the ledger (kind stock_count) in one transaction
    and locks the count.
    """

    __tablename__ = "stock_counts"

    __table_args__ = (
        CheckConstraint(_in("kind", STOCK_COUNT_KINDS), name="ck_stock_counts_kind"),
        CheckConstraint(_in("status", STOCK_COUNT_STATUSES), name="ck_stock_counts_status"),
        CheckConstraint(
            "(status = 'approved') = (approved_by IS NOT NULL)"
            " AND (status = 'approved') = (approved_at IS NOT NULL)",
            name="ck_stock_counts_approved",
        ),
        CheckConstraint(
            "(status = 'cancelled') = (cancelled_by IS NOT NULL)"
            " AND (status = 'cancelled') = (cancelled_at IS NOT NULL)",
            name="ck_stock_counts_cancelled",
        ),
        CheckConstraint(
            "(submitted_by IS NULL) = (submitted_at IS NULL)"
            " AND (status <> 'approved' OR submitted_at IS NOT NULL)",
            name="ck_stock_counts_submitted",
        ),
        ForeignKeyConstraint(
            ["location_id", "tenant_id"],
            ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_stock_counts_location_same_tenant",
        ),
        UniqueConstraint("id", "tenant_id", name="uq_stock_counts_id_tenant"),
        Index("ix_stock_counts_tenant_created_at", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", name="fk_stock_counts_tenant_id_tenants"),
        nullable=False,
    )

    name: Mapped[str] = mapped_column(String(100), nullable=False)

    kind: Mapped[str] = mapped_column(String(10), nullable=False)

    # Counters do not see the expected quantities.
    blind: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # The location counted, with every location in it; NULL for all.
    location_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    status: Mapped[str] = mapped_column(String(10), nullable=False, default="counting")

    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_stock_counts_created_by_users"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )

    # The last time it was sent for review.
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_stock_counts_submitted_by_users"),
        nullable=True,
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_stock_counts_approved_by_users"),
        nullable=True,
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_stock_counts_cancelled_by_users"),
        nullable=True,
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    lines: Mapped[list["StockCountLineDB"]] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="StockCountDB.id == StockCountLineDB.count_id",
        foreign_keys="StockCountLineDB.count_id",
    )

    unknowns: Mapped[list["StockCountUnknownDB"]] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="StockCountDB.id == StockCountUnknownDB.count_id",
        foreign_keys="StockCountUnknownDB.count_id",
        order_by="StockCountUnknownDB.created_at",
    )


class StockCountLineDB(Base):
    """One balance to count: a part at a location (a lot of it, for a part
    with batch or serial numbers).

    `expected_quantity` is the balance when the first entry of the round
    was registered, NULL until then. A recount starts a new round: the
    entries of earlier rounds are kept but no longer counted.
    """

    __tablename__ = "stock_count_lines"

    __table_args__ = (
        CheckConstraint("round >= 1", name="ck_stock_count_lines_round"),
        CheckConstraint(
            "(expected_quantity IS NULL) = (expected_sequence IS NULL)",
            name="ck_stock_count_lines_snapshot",
        ),
        CheckConstraint(
            f"reason IS NULL OR {_in('reason', COUNT_REASONS)}",
            name="ck_stock_count_lines_reason",
        ),
        ForeignKeyConstraint(
            ["count_id", "tenant_id"],
            ["stock_counts.id", "stock_counts.tenant_id"],
            name="fk_stock_count_lines_count_same_tenant",
        ),
        ForeignKeyConstraint(
            ["part_id", "tenant_id"],
            ["parts.id", "parts.tenant_id"],
            name="fk_stock_count_lines_part_same_tenant",
        ),
        ForeignKeyConstraint(
            ["location_id", "tenant_id"],
            ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_stock_count_lines_location_same_tenant",
        ),
        ForeignKeyConstraint(
            ["lot_id", "tenant_id", "part_id"],
            ["stock_lots.id", "stock_lots.tenant_id", "stock_lots.part_id"],
            name="fk_stock_count_lines_lot_same_part",
        ),
        # One line per balance in a count; no lot counts as one value.
        UniqueConstraint(
            "count_id", "part_id", "location_id", "lot_id",
            name="uq_stock_count_lines_balance",
            postgresql_nulls_not_distinct=True,
        ),
        UniqueConstraint("id", "tenant_id", "count_id", name="uq_stock_count_lines_id_tenant_count"),
        Index("ix_stock_count_lines_tenant_part_location", "tenant_id", "part_id", "location_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", name="fk_stock_count_lines_tenant_id_tenants"),
        nullable=False,
    )

    count_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    lot_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    expected_quantity: Mapped[Decimal | None] = mapped_column(QUANTITY, nullable=True)

    # The ledger position of that snapshot: the sequence of the balance's
    # last movement then (0 if it had none). Movements after it happened
    # while the line was being counted.
    expected_sequence: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    round: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    # Added while counting: found where the count did not expect it.
    found: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Sent back for a recount and not counted again yet.
    recount: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )

    part: Mapped["PartDB"] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="StockCountLineDB.part_id == PartDB.id",
        foreign_keys="StockCountLineDB.part_id",
    )

    location: Mapped["StockLocationDB"] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="StockCountLineDB.location_id == StockLocationDB.id",
        foreign_keys="StockCountLineDB.location_id",
    )

    lot: Mapped["StockLotDB | None"] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="StockCountLineDB.lot_id == StockLotDB.id",
        foreign_keys="StockCountLineDB.lot_id",
    )

    entries: Mapped[list["StockCountEntryDB"]] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="StockCountLineDB.id == StockCountEntryDB.line_id",
        foreign_keys="StockCountEntryDB.line_id",
        order_by="StockCountEntryDB.created_at",
    )


class StockCountEntryDB(Base):
    """What one person counted of a line, at one time: added to the line
    (negative to correct an earlier entry). Never changed or deleted
    (trigger stock_count_entries_append_only)."""

    __tablename__ = "stock_count_entries"

    __table_args__ = (
        CheckConstraint("round >= 1", name="ck_stock_count_entries_round"),
        ForeignKeyConstraint(
            ["line_id", "tenant_id", "count_id"],
            ["stock_count_lines.id", "stock_count_lines.tenant_id", "stock_count_lines.count_id"],
            name="fk_stock_count_entries_line_same_count",
        ),
        Index("ix_stock_count_entries_line", "line_id", "round"),
        Index("ix_stock_count_entries_count_user", "count_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", name="fk_stock_count_entries_tenant_id_tenants"),
        nullable=False,
    )

    count_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    line_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    round: Mapped[int] = mapped_column(Integer, nullable=False)

    # Signed; zero means "counted, none there".
    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)

    comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_stock_count_entries_user_id_users"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )


class StockCountUnknownDB(Base):
    """Something found while counting that is not in the article register.

    It changes no stock. Before the count can be approved it is either
    linked to a part (its quantity then becomes an entry on that part's
    line) or dismissed.
    """

    __tablename__ = "stock_count_unknowns"

    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_stock_count_unknowns_quantity"),
        CheckConstraint(
            "resolution IS NULL OR resolution IN ('linked', 'dismissed')",
            name="ck_stock_count_unknowns_resolution",
        ),
        CheckConstraint(
            "(resolution IS NULL) = (resolved_by IS NULL)"
            " AND (resolution IS NULL) = (resolved_at IS NULL)"
            " AND COALESCE(resolution = 'linked', false) = (line_id IS NOT NULL)",
            name="ck_stock_count_unknowns_resolved",
        ),
        ForeignKeyConstraint(
            ["count_id", "tenant_id"],
            ["stock_counts.id", "stock_counts.tenant_id"],
            name="fk_stock_count_unknowns_count_same_tenant",
        ),
        ForeignKeyConstraint(
            ["location_id", "tenant_id"],
            ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_stock_count_unknowns_location_same_tenant",
        ),
        ForeignKeyConstraint(
            ["line_id", "tenant_id", "count_id"],
            ["stock_count_lines.id", "stock_count_lines.tenant_id", "stock_count_lines.count_id"],
            name="fk_stock_count_unknowns_line_same_count",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", name="fk_stock_count_unknowns_tenant_id_tenants"),
        nullable=False,
    )

    count_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    description: Mapped[str] = mapped_column(String(255), nullable=False)
    # A code read from it (barcode, number on the label), if any.
    code: Mapped[str | None] = mapped_column(String(100), nullable=True)

    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_stock_count_unknowns_user_id_users"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )

    resolution: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # The line its quantity was counted on, when linked to a part.
    line_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_stock_count_unknowns_resolved_by_users"),
        nullable=True,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_comment: Mapped[str | None] = mapped_column(Text, nullable=True)


# The document column each movement kind must point at (opening balances
# point at none).
MOVEMENT_DOCUMENTS = {
    "opening_balance": None,
    # Takes back an opening balance when the import that gave it is undone.
    "opening_reversal": None,
    "receipt": "receipt_id",
    "withdrawal": "withdrawal_id",
    "return": "return_id",
    "transfer_out": "transfer_id",
    "transfer_in": "transfer_id",
    "count_adjustment": "reconciliation_id",
    "tracking_change": "tracking_change_id",
    "stock_count": "stock_count_id",
}


def _movement_document_check() -> str:
    columns = sorted({column for column in MOVEMENT_DOCUMENTS.values() if column})
    rules = [
        f"(kind IN ({', '.join(repr(k) for k, c in MOVEMENT_DOCUMENTS.items() if c == column)}))"
        f" = ({column} IS NOT NULL)"
        for column in columns
    ]
    return " AND ".join(rules)


class StockMovementDB(Base):
    """The stock ledger: one row per change of a balance, never changed.

    `quantity` is signed: positive in, negative out. The BEFORE INSERT
    trigger stock_movements_apply adds it to the balance of the part at
    the location, writes the result to `balance_after`, and refuses an
    archived location. UPDATE and DELETE are refused by
    stock_movements_append_only.
    """

    __tablename__ = "stock_movements"

    __table_args__ = (
        CheckConstraint(
            "kind IN ({})".format(", ".join(f"'{kind}'" for kind in MOVEMENT_KINDS)),
            name="ck_stock_movements_kind",
        ),
        CheckConstraint(
            "(kind IN ('opening_balance', 'receipt', 'return', 'transfer_in') AND quantity > 0)"
            " OR (kind IN ('withdrawal', 'transfer_out', 'opening_reversal') AND quantity < 0)"
            " OR (kind IN ('count_adjustment', 'tracking_change', 'stock_count') AND quantity <> 0)",
            name="ck_stock_movements_quantity_sign",
        ),
        CheckConstraint(
            _movement_document_check(),
            name="ck_stock_movements_document",
        ),
        CheckConstraint(
            "user_id IS NOT NULL OR kind = 'opening_balance'",
            name="ck_stock_movements_user",
        ),
        ForeignKeyConstraint(
            ["part_id", "tenant_id"],
            ["parts.id", "parts.tenant_id"],
            name="fk_stock_movements_part_same_tenant",
        ),
        ForeignKeyConstraint(
            ["location_id", "tenant_id"],
            ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_stock_movements_location_same_tenant",
        ),
        ForeignKeyConstraint(
            ["receipt_id", "tenant_id"],
            ["stock_receipts.id", "stock_receipts.tenant_id"],
            name="fk_stock_movements_receipt_same_tenant",
        ),
        ForeignKeyConstraint(
            ["withdrawal_id", "tenant_id"],
            ["part_withdrawals.id", "part_withdrawals.tenant_id"],
            name="fk_stock_movements_withdrawal_same_tenant",
        ),
        ForeignKeyConstraint(
            ["return_id", "tenant_id"],
            ["part_returns.id", "part_returns.tenant_id"],
            name="fk_stock_movements_return_same_tenant",
        ),
        ForeignKeyConstraint(
            ["transfer_id", "tenant_id"],
            ["stock_transfers.id", "stock_transfers.tenant_id"],
            name="fk_stock_movements_transfer_same_tenant",
        ),
        ForeignKeyConstraint(
            ["reconciliation_id", "tenant_id"],
            ["reconciliations.id", "reconciliations.tenant_id"],
            name="fk_stock_movements_reconciliation_same_tenant",
        ),
        ForeignKeyConstraint(
            ["tracking_change_id", "tenant_id"],
            ["part_tracking_changes.id", "part_tracking_changes.tenant_id"],
            name="fk_stock_movements_tracking_change_same_tenant",
        ),
        ForeignKeyConstraint(
            ["stock_count_id", "tenant_id"],
            ["stock_counts.id", "stock_counts.tenant_id"],
            name="fk_stock_movements_stock_count_same_tenant",
        ),
        # The lot belongs to the movement's part.
        ForeignKeyConstraint(
            ["lot_id", "tenant_id", "part_id"],
            ["stock_lots.id", "stock_lots.tenant_id", "stock_lots.part_id"],
            name="fk_stock_movements_lot_same_part",
        ),
        Index("ix_stock_movements_part_sequence", "tenant_id", "part_id", "sequence"),
        Index("ix_stock_movements_location_sequence", "tenant_id", "location_id", "sequence"),
        # The history of a batch or serial number: where it went.
        Index(
            "ix_stock_movements_lot_sequence", "tenant_id", "lot_id", "sequence",
            postgresql_where=text("lot_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    # Ledger order assigned by the database. A transfer writes two rows in
    # one transaction with the same created_at; sequence never ties, so it
    # orders the ledger and pages it.
    sequence: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        nullable=False,
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", name="fk_stock_movements_tenant_id_tenants"),
        nullable=False,
    )

    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    kind: Mapped[str] = mapped_column(String(20), nullable=False)

    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)

    # The location's balance after this movement, set by the trigger.
    balance_after: Mapped[Decimal] = mapped_column(
        QUANTITY,
        nullable=False,
        server_default=FetchedValue(),
    )

    # NULL only for opening balances written by the migration.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_stock_movements_user_id_users"),
        nullable=True,
    )

    receipt_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    withdrawal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    return_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    transfer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    reconciliation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    tracking_change_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    stock_count_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    # The batch or serial number moved. Required for a part tracked per
    # lot, and absent otherwise, except on tracking_change rows (enforced
    # by the trigger).
    lot_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    lot: Mapped["StockLotDB | None"] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="StockMovementDB.lot_id == StockLotDB.id",
        foreign_keys="StockMovementDB.lot_id",
    )

    withdrawal: Mapped["PartWithdrawalDB | None"] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="StockMovementDB.withdrawal_id == PartWithdrawalDB.id",
        foreign_keys="StockMovementDB.withdrawal_id",
    )

    part_return: Mapped["PartReturnDB | None"] = relationship(
        viewonly=True,
        lazy="selectin",
        primaryjoin="StockMovementDB.return_id == PartReturnDB.id",
        foreign_keys="StockMovementDB.return_id",
    )

    @property
    def lot_number(self) -> str | None:
        return self.lot.number if self.lot else None

    @property
    def work_order_id(self) -> uuid.UUID | None:
        """The work order the material went to or came back from."""
        if self.withdrawal is not None:
            return self.withdrawal.work_order_id
        if self.part_return is not None:
            return self.part_return.work_order_id
        return None


# -------------------------
# ERP integration (Pyramid)
# -------------------------

INTEGRATION_SYSTEMS = ("pyramid",)
INTEGRATION_DIRECTIONS = ("import", "export")
INTEGRATION_ENTITIES = ("customers", "parts", "invoices", "stock")
INTEGRATION_FILE_FORMATS = ("csv", "xml")
INTEGRATION_STATUSES = ("succeeded", "failed")


class IntegrationSettingsDB(Base):
    """How the company's files to and from the ERP look: the format and
    the field mapping (`config`, checked by app/workshop/integration), and
    from which invoicing date orders are exported. Without a row the
    defaults apply."""

    __tablename__ = "integration_settings"

    __table_args__ = (
        CheckConstraint(_in("system", INTEGRATION_SYSTEMS), name="ck_integration_settings_system"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_integration_settings_tenant_id_tenants"),
        primary_key=True,
    )
    system: Mapped[str] = mapped_column(String(20), nullable=False, server_default="pyramid")
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    # Orders invoiced before this day were invoiced without Fältkoll and
    # are never exported. NULL: no export of invoice bases yet.
    export_invoices_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_integration_settings_updated_by_users"),
        nullable=True,
    )


class IntegrationRunDB(Base):
    """One import or export: who, when, the file, the outcome, every row
    error and every change. An export keeps its file, so that the same
    file can be downloaded again."""

    __tablename__ = "integration_runs"

    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_integration_runs_id_tenant"),
        ForeignKeyConstraint(
            ["repeat_of", "tenant_id"], ["integration_runs.id", "integration_runs.tenant_id"],
            name="fk_integration_runs_repeat_of_same_tenant",
        ),
        CheckConstraint(_in("system", INTEGRATION_SYSTEMS), name="ck_integration_runs_system"),
        CheckConstraint(_in("direction", INTEGRATION_DIRECTIONS), name="ck_integration_runs_direction"),
        CheckConstraint(_in("entity", INTEGRATION_ENTITIES), name="ck_integration_runs_entity"),
        CheckConstraint(_in("file_format", INTEGRATION_FILE_FORMATS), name="ck_integration_runs_file_format"),
        CheckConstraint(_in("status", INTEGRATION_STATUSES), name="ck_integration_runs_status"),
        CheckConstraint("file_size >= 0", name="ck_integration_runs_file_size"),
        CheckConstraint("direction = 'import' OR NOT dry_run", name="ck_integration_runs_dry_run"),
        CheckConstraint("(content IS NULL) = (media_type IS NULL)", name="ck_integration_runs_content_media_type"),
        CheckConstraint(
            "content IS NULL OR status = 'succeeded'",
            name="ck_integration_runs_content",
        ),
        CheckConstraint("entity <> 'invoices' OR direction = 'export'", name="ck_integration_runs_invoices"),
        Index("ix_integration_runs_tenant_created_at", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_integration_runs_tenant_id_tenants"), nullable=False,
    )
    system: Mapped[str] = mapped_column(String(20), nullable=False)
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    entity: Mapped[str] = mapped_column(String(20), nullable=False)
    file_format: Mapped[str] = mapped_column(String(10), nullable=False)
    # A trial import: checked and counted, nothing saved.
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # Counts, e.g. {"rows": 12, "created": 2, "updated": 3, "unchanged": 7}.
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    # [{"row": 5, "field": "unit_price", "code": "invalid_number", "value": "12,3x"}, ...]
    errors: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # [{"action": "updated", "key": "K100", "fields": {"phone": {"from": .., "to": ..}}}, ...]
    changes: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    content: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    media_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # A new file for the orders of an earlier export.
    repeat_of: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_integration_runs_created_by_users"), nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )


ECONOMY_SYSTEMS = ("fortnox",)
ECONOMY_INVOICE_STATES = ("sending", "uncertain", "draft", "booked", "paid", "cancelled")


class EconomyConnectionDB(Base):
    """A company's connection to its economy system. The tokens are
    encrypted (economy/secrets.py); `verified_at` is set only when the
    system has answered with the company's own name."""

    __tablename__ = "economy_connections"

    __table_args__ = (
        CheckConstraint(_in("system", ECONOMY_SYSTEMS), name="ck_economy_connections_system"),
        CheckConstraint("(access_token IS NULL) = (refresh_token IS NULL)", name="ck_economy_connections_tokens"),
        CheckConstraint("verified_at IS NULL OR access_token IS NOT NULL", name="ck_economy_connections_verified"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_economy_connections_tenant_id_tenants"),
        primary_key=True,
    )
    system: Mapped[str] = mapped_column(String(20), primary_key=True)
    # A connection being made: the state sent along (hashed), the PKCE
    # verifier (encrypted) and until when it holds.
    pending_state: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pending_verifier: Mapped[str | None] = mapped_column(Text, nullable=True)
    pending_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    access_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    company_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    company_org_number: Mapped[str | None] = mapped_column(String(30), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    connected_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_economy_connections_connected_by_users"), nullable=True,
    )
    last_error: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EconomyInvoiceDB(Base):
    """An invoice basis given to the economy system. One row per basis,
    written before it is sent: the same basis can never be sent twice."""

    __tablename__ = "economy_invoices"

    __table_args__ = (
        UniqueConstraint("basis_id", name="uq_economy_invoices_basis_id"),
        ForeignKeyConstraint(
            ["basis_id", "tenant_id"], ["invoice_bases.id", "invoice_bases.tenant_id"],
            name="fk_economy_invoices_basis_same_tenant",
        ),
        CheckConstraint(_in("system", ECONOMY_SYSTEMS), name="ck_economy_invoices_system"),
        CheckConstraint(_in("state", ECONOMY_INVOICE_STATES), name="ck_economy_invoices_state"),
        CheckConstraint("(state IN ('sending', 'uncertain')) = (number IS NULL)", name="ck_economy_invoices_number"),
        Index("ix_economy_invoices_tenant_created_at", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_economy_invoices_tenant_id_tenants"), nullable=False,
    )
    system: Mapped[str] = mapped_column(String(20), nullable=False)
    basis_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    order_number: Mapped[str] = mapped_column(String(100), nullable=False)
    state: Mapped[str] = mapped_column(String(15), nullable=False)
    number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_economy_invoices_created_by_users"), nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EconomyEventDB(Base):
    """The history of a connection: what was done, by whom and how it went.
    Never a token or a secret."""

    __tablename__ = "economy_events"

    __table_args__ = (
        CheckConstraint(_in("system", ECONOMY_SYSTEMS), name="ck_economy_events_system"),
        Index("ix_economy_events_tenant_created_at", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_economy_events_tenant_id_tenants"), nullable=False,
    )
    system: Mapped[str] = mapped_column(String(20), nullable=False)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    # Empty when it went well, else the error's code and the system's words.
    error: Mapped[str | None] = mapped_column(String(20), nullable=True)
    detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_economy_events_created_by_users"), nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )


SETUP_IMPORT_ENTITIES = ("parts", "customers", "machines", "prices")
SETUP_IMPORT_SYSTEMS = ("pyramid", "winbas", "fortnox", "other")
SETUP_IMPORT_STATUSES = ("done", "partly_undone", "undone")
SETUP_IMPORT_OBJECTS = ("part", "customer", "machine", "supplier", "location", "barcode", "alias")
SETUP_IMPORT_OUTCOMES = ("undone", "zeroed", "kept")


class SetupImportRunDB(Base):
    """One list read in on "Import och integrationer": who, when, which file and
    columns, what it did and what the stock was before and after. The file
    itself is not kept, only the rows the user chose to leave out."""

    __tablename__ = "setup_import_runs"

    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_setup_import_runs_id_tenant"),
        CheckConstraint(_in("entity", SETUP_IMPORT_ENTITIES), name="ck_setup_import_runs_entity"),
        CheckConstraint(_in("system", SETUP_IMPORT_SYSTEMS), name="ck_setup_import_runs_system"),
        CheckConstraint(_in("status", SETUP_IMPORT_STATUSES), name="ck_setup_import_runs_status"),
        CheckConstraint("(status = 'done') = (undone_at IS NULL)", name="ck_setup_import_runs_undone"),
        Index("ix_setup_import_runs_tenant_created_at", "tenant_id", "created_at"),
        Index("ix_setup_import_runs_tenant_sha256", "tenant_id", "file_sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_setup_import_runs_tenant_id_tenants"), nullable=False,
    )
    entity: Mapped[str] = mapped_column(String(20), nullable=False)
    # The system the file came from, as the user chose or the titles told.
    system: Mapped[str] = mapped_column(String(20), nullable=False)
    # Whose price file it was.
    supplier_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # {"field": "column title"}
    mapping: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # {"rows", "created", "updated", "unchanged", "skipped", "corrected", ...}
    counts: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # {"before": {...}, "after": {...}, "expected": {...}, "unexplained": bool}
    control: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # {"headers": [...], "rows": [[line, cell, ...], ...]}
    skipped: Mapped[dict | None] = mapped_column(JSONB, nullable=True, deferred=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="done")
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_setup_import_runs_created_by_users"), nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )
    undone_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_setup_import_runs_undone_by_users"), nullable=True,
    )
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SetupImportChangeDB(Base):
    """One thing an import created or changed, with the values before and
    after: what an undo goes by. `object_id` has no foreign key, since an
    undo removes what the import created."""

    __tablename__ = "setup_import_changes"

    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "tenant_id"], ["setup_import_runs.id", "setup_import_runs.tenant_id"],
            name="fk_setup_import_changes_run_same_tenant", ondelete="CASCADE",
        ),
        CheckConstraint(_in("object_type", SETUP_IMPORT_OBJECTS), name="ck_setup_import_changes_object_type"),
        CheckConstraint(
            f"outcome IS NULL OR {_in('outcome', SETUP_IMPORT_OUTCOMES)}", name="ck_setup_import_changes_outcome",
        ),
        Index("ix_setup_import_changes_run_id", "run_id", "position"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_setup_import_changes_tenant_id_tenants"),
        nullable=False,
    )
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    object_type: Mapped[str] = mapped_column(String(10), nullable=False)
    object_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    label: Mapped[str] = mapped_column(String(400), nullable=False)
    created: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # {"unit_price": {"from": "100.00", "to": "120.00"}}
    fields: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # What an undo did with it, and why it was kept.
    outcome: Mapped[str | None] = mapped_column(String(10), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(40), nullable=True)


class IntegrationRunOrderDB(Base):
    """An invoice basis in an export, and the work order it belongs to."""

    __tablename__ = "integration_run_orders"

    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "tenant_id"], ["integration_runs.id", "integration_runs.tenant_id"],
            name="fk_integration_run_orders_run_same_tenant", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"], ["work_orders.id", "work_orders.tenant_id"],
            name="fk_integration_run_orders_work_order_same_tenant",
        ),
        ForeignKeyConstraint(
            ["basis_id", "tenant_id"], ["invoice_bases.id", "invoice_bases.tenant_id"],
            name="fk_integration_run_orders_basis_same_tenant",
        ),
        Index("ix_integration_run_orders_basis", "basis_id"),
        Index("ix_integration_run_orders_tenant_work_order", "tenant_id", "work_order_id"),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    basis_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    work_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)


# -------------------------
# Purchasing (inköp)
# -------------------------

PURCHASE_ORDER_STATUSES = ("draft", "ordered", "received", "cancelled")


class SupplierDB(Base):
    """A company parts are bought from."""

    __tablename__ = "suppliers"

    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_suppliers_id_tenant"),
        CheckConstraint("btrim(name) <> '' AND name = btrim(name)", name="ck_suppliers_name_trimmed"),
        # One supplier per name and company, without regard to case.
        Index("uq_suppliers_tenant_name", "tenant_id", "name_key", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False, index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Computed by the database, for the case-insensitive unique index.
    name_key: Mapped[str] = mapped_column(String(255), Computed("upper(btrim(name))", persisted=True))
    # The company's customer number at the supplier, for the order.
    customer_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Where purchase orders are sent.
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )


class PurchaseOrderDB(Base):
    """An order to a supplier. Drafted (often from the purchase
    suggestions), sent ("ordered"), and received with receipts that name
    its lines; "received" once every line has arrived or the rest is
    written off, "cancelled" before anything arrived."""

    __tablename__ = "purchase_orders"

    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_purchase_orders_id_tenant"),
        UniqueConstraint("tenant_id", "number", name="uq_purchase_orders_tenant_number"),
        ForeignKeyConstraint(
            ["supplier_id", "tenant_id"], ["suppliers.id", "suppliers.tenant_id"],
            name="fk_purchase_orders_supplier_same_tenant",
        ),
        CheckConstraint(
            "status IN ({})".format(", ".join(f"'{status}'" for status in PURCHASE_ORDER_STATUSES)),
            name="ck_purchase_orders_status",
        ),
        CheckConstraint("number > 0", name="ck_purchase_orders_number_positive"),
        CheckConstraint("status = 'draft' OR ordered_at IS NOT NULL OR status = 'cancelled'",
                        name="ck_purchase_orders_ordered_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False, index=True,
    )
    # 1, 2, 3 ... per company; shown as "IO-1".
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    supplier_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_purchase_orders_created_by_users"), nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )
    ordered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ordered_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_purchase_orders_ordered_by_users"), nullable=True,
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_purchase_orders_closed_by_users"), nullable=True,
    )

    lines: Mapped[list["PurchaseOrderLineDB"]] = relationship(
        primaryjoin="and_(PurchaseOrderLineDB.purchase_order_id == PurchaseOrderDB.id, "
                    "PurchaseOrderLineDB.tenant_id == PurchaseOrderDB.tenant_id)",
        foreign_keys="[PurchaseOrderLineDB.purchase_order_id, PurchaseOrderLineDB.tenant_id]",
        order_by="PurchaseOrderLineDB.position",
        cascade="all, delete-orphan",
    )


class PurchaseOrderLineDB(Base):
    """One part on a purchase order: how much was ordered and how much has
    arrived so far (the sum of the receipts that name the line)."""

    __tablename__ = "purchase_order_lines"

    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_purchase_order_lines_id_tenant"),
        UniqueConstraint("purchase_order_id", "part_id", name="uq_purchase_order_lines_order_part"),
        ForeignKeyConstraint(
            ["purchase_order_id", "tenant_id"], ["purchase_orders.id", "purchase_orders.tenant_id"],
            name="fk_purchase_order_lines_order_same_tenant", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["part_id", "tenant_id"], ["parts.id", "parts.tenant_id"],
            name="fk_purchase_order_lines_part_same_tenant",
        ),
        CheckConstraint("quantity > 0", name="ck_purchase_order_lines_quantity_positive"),
        CheckConstraint("received_quantity >= 0", name="ck_purchase_order_lines_received_nonnegative"),
        CheckConstraint("unit_price IS NULL OR unit_price >= 0", name="ck_purchase_order_lines_unit_price"),
        Index("ix_purchase_order_lines_part", "part_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    received_quantity: Mapped[Decimal] = mapped_column(
        QUANTITY, nullable=False, default=Decimal("0"), server_default="0",
    )
    # Purchase price per unit excluding VAT, when known.
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)


class LocationPartLevelDB(Base):
    """How much of a part a location should hold, typically a service van:
    below `min_level` it is refilled up to `max_level` from the part's own
    location. Only a target: the stock itself is in stock_balances."""

    __tablename__ = "location_part_levels"

    __table_args__ = (
        ForeignKeyConstraint(
            ["location_id", "tenant_id"], ["stock_locations.id", "stock_locations.tenant_id"],
            name="fk_location_part_levels_location_same_tenant", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["part_id", "tenant_id"], ["parts.id", "parts.tenant_id"],
            name="fk_location_part_levels_part_same_tenant", ondelete="CASCADE",
        ),
        CheckConstraint("min_level >= 0", name="ck_location_part_levels_min"),
        CheckConstraint("max_level >= min_level AND max_level > 0", name="ck_location_part_levels_max"),
        Index("ix_location_part_levels_part", "part_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_location_part_levels_tenant_id_tenants"),
        primary_key=True,
    )
    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    min_level: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    max_level: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    updated_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_location_part_levels_updated_by_users"), nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class WorkOrderPlannedPartDB(Base):
    """A part the office expects a job to need, so the warehouse can pick
    it the day before. Planning only: what is used is still withdrawn on
    the job."""

    __tablename__ = "work_order_planned_parts"

    __table_args__ = (
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"], ["work_orders.id", "work_orders.tenant_id"],
            name="fk_work_order_planned_parts_order_same_tenant", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["part_id", "tenant_id"], ["parts.id", "parts.tenant_id"],
            name="fk_work_order_planned_parts_part_same_tenant",
        ),
        CheckConstraint("quantity > 0", name="ck_work_order_planned_parts_quantity_positive"),
        Index("ix_work_order_planned_parts_part", "part_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_work_order_planned_parts_tenant_id_tenants"),
        primary_key=True,
    )
    work_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_order_planned_parts_created_by_users"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class WorkDayDB(Base):
    """A person's day at work, from Stämpla in to Stämpla ut. Attendance
    only: the time billed on work orders is in work_sessions.

    Each user has at most one open day. `clocked` keeps what the clock said
    (start, stop and breaks) from the first correction; `added_by` is set
    on a day nobody clocked, written in afterwards."""

    __tablename__ = "work_days"

    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_work_days_id_tenant_id"),
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ck_work_days_order"),
        CheckConstraint("(adjusted_at IS NULL) = (adjusted_by IS NULL)", name="ck_work_days_adjusted"),
        Index("uq_work_days_open_user", "tenant_id", "user_id", unique=True, postgresql_where=text("ended_at IS NULL")),
        Index("ix_work_days_tenant_started", "tenant_id", "started_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_work_days_tenant_id_tenants"), nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_days_user_id_users"), nullable=False,
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    clocked: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    adjusted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    adjusted_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_days_adjusted_by_users"), nullable=True,
    )
    added_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_days_added_by_users"), nullable=True,
    )
    # Why the day was corrected or written in; None before reasons were asked for.
    adjust_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    breaks: Mapped[list["WorkBreakDB"]] = relationship(
        order_by="WorkBreakDB.started_at", cascade="all, delete-orphan", lazy="selectin",
        primaryjoin="and_(WorkBreakDB.work_day_id == WorkDayDB.id, WorkBreakDB.tenant_id == WorkDayDB.tenant_id)",
        foreign_keys="[WorkBreakDB.work_day_id, WorkBreakDB.tenant_id]",
    )

    @property
    def open_break(self) -> "WorkBreakDB | None":
        return next((each for each in self.breaks if each.ended_at is None), None)


class WorkBreakDB(Base):
    """A break (rast) in a day at work; not working time."""

    __tablename__ = "work_breaks"

    __table_args__ = (
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ck_work_breaks_order"),
        ForeignKeyConstraint(
            ["work_day_id", "tenant_id"], ["work_days.id", "work_days.tenant_id"],
            name="fk_work_breaks_work_day_same_tenant", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["paused_order_id", "tenant_id"], ["work_orders.id", "work_orders.tenant_id"],
            name="fk_work_breaks_paused_order_same_tenant",
        ),
        Index("uq_work_breaks_open_day", "work_day_id", unique=True, postgresql_where=text("ended_at IS NULL")),
        Index("ix_work_breaks_work_day", "work_day_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_work_breaks_tenant_id_tenants"), nullable=False,
    )
    work_day_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The job whose clock the break paused, to go on with afterwards.
    paused_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)


class StaffMessageDB(Base):
    """A message between people in the company (Meddelanden): to one
    person, or to everyone at the workshop (recipient_id NULL). Messages are
    never changed."""

    __tablename__ = "staff_messages"

    __table_args__ = (
        CheckConstraint("btrim(text) <> ''", name="ck_staff_messages_text"),
        CheckConstraint("recipient_id IS NULL OR recipient_id <> sender_id", name="ck_staff_messages_recipient"),
        Index("ix_staff_messages_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_staff_messages_tenant_id_tenants"), nullable=False,
    )
    sender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_staff_messages_sender_id_users"), nullable=False,
    )
    recipient_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_staff_messages_recipient_id_users"), nullable=True,
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )


class StaffMessageReadDB(Base):
    """How far a user has read a thread: "alla", or the other person's id.
    Messages from others after read_at are unread."""

    __tablename__ = "staff_message_reads"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_staff_message_reads_tenant_id_tenants"),
        primary_key=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_staff_message_reads_user_id_users"), primary_key=True,
    )
    thread: Mapped[str] = mapped_column(String(36), primary_key=True)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# -------------------------
# Service templates
# -------------------------

# How work after a template is charged. "normal": hours and material as on
# any order. "fixed_price" and "agreement": the material is part of a price
# agreed beforehand, so it is booked but never missing from the invoice.
TEMPLATE_BILLING = ("normal", "fixed_price", "agreement")


class ServiceTemplateDB(Base):
    """What a kind of job normally takes: an oil change, a 1000-hour
    service. Used when the job is planned (material and check points) and
    after it (what is missing on the order)."""

    __tablename__ = "service_templates"

    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_service_templates_id_tenant"),
        CheckConstraint("btrim(name) <> ''", name="ck_service_templates_name"),
        CheckConstraint(_in("billing", TEMPLATE_BILLING), name="ck_service_templates_billing"),
        CheckConstraint("interval_hours IS NULL OR interval_hours > 0", name="ck_service_templates_interval"),
        CheckConstraint("expected_hours IS NULL OR expected_hours > 0", name="ck_service_templates_hours"),
        Index("uq_service_templates_active_name", "tenant_id", text("lower(name)"), unique=True,
              postgresql_where=text("archived_at IS NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_service_templates_tenant_id_tenants"), nullable=False,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Suggested for an order that names this interval, or one of the words.
    interval_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    keywords: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # Makes, models or types it is for; found in the machine's model.
    # Empty: every machine.
    machines: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    expected_hours: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    billing: Mapped[str] = mapped_column(String(20), nullable=False, default="normal", server_default="normal")
    checkpoints: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_service_templates_created_by_users"), nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    parts: Mapped[list["ServiceTemplatePartDB"]] = relationship(
        viewonly=True, lazy="selectin", order_by="ServiceTemplatePartDB.position",
        primaryjoin="and_(ServiceTemplatePartDB.template_id == ServiceTemplateDB.id, "
                    "ServiceTemplatePartDB.tenant_id == ServiceTemplateDB.tenant_id)",
        foreign_keys="[ServiceTemplatePartDB.template_id, ServiceTemplatePartDB.tenant_id]",
    )


class ServiceTemplatePartDB(Base):
    """A part a template expects, or one that may be used instead of it
    (`replaces_id`: the expected part's row)."""

    __tablename__ = "service_template_parts"

    __table_args__ = (
        UniqueConstraint("id", "tenant_id", "template_id", name="uq_service_template_parts_id_tenant_template"),
        UniqueConstraint("template_id", "part_id", name="uq_service_template_parts_part"),
        ForeignKeyConstraint(
            ["template_id", "tenant_id"], ["service_templates.id", "service_templates.tenant_id"],
            name="fk_service_template_parts_template_same_tenant", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["part_id", "tenant_id"], ["parts.id", "parts.tenant_id"],
            name="fk_service_template_parts_part_same_tenant",
        ),
        ForeignKeyConstraint(
            ["replaces_id", "tenant_id", "template_id"],
            ["service_template_parts.id", "service_template_parts.tenant_id", "service_template_parts.template_id"],
            name="fk_service_template_parts_replaces_same_template", ondelete="CASCADE",
        ),
        CheckConstraint("quantity > 0", name="ck_service_template_parts_quantity"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    template_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    replaces_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)


class WorkOrderCheckDB(Base):
    """A check point on a job, from its template: ticked off by whoever
    does the job."""

    __tablename__ = "work_order_checks"

    __table_args__ = (
        ForeignKeyConstraint(
            ["work_order_id", "tenant_id"], ["work_orders.id", "work_orders.tenant_id"],
            name="fk_work_order_checks_order_same_tenant",
        ),
        CheckConstraint("btrim(text) <> ''", name="ck_work_order_checks_text"),
        CheckConstraint("(done_at IS NULL) = (done_by IS NULL)", name="ck_work_order_checks_done"),
        Index("ix_work_order_checks_order", "work_order_id", "position"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_work_order_checks_tenant_id_tenants"), nullable=False,
    )
    work_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(String(200), nullable=False)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    done_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_work_order_checks_done_by_users"), nullable=True,
    )


# -------------------------
# Deviations (avvikelser)
# -------------------------

DEVIATION_STATUSES = ("open", "investigating", "resolved", "dismissed")
DEVIATION_SEVERITIES = ("critical", "high", "medium", "low", "info")
DEVIATION_CONFIDENCES = ("high", "medium", "low")
# "found": first seen or reported. "changed": what it is about changed.
# "returned": it was gone, or settled, and is there again. "cleared": what
# it was about is no longer so, seen by the app.
DEVIATION_EVENTS = (
    "found", "changed", "returned", "cleared", "comment", "assigned", "cause", "investigating", "resolved",
    "dismissed", "reopened", "recount", "material_added",
)
# What was decided about material that seems to be missing on an order.
MATERIAL_DECISIONS = (
    "added", "not_used", "fixed_price", "agreement", "customer_supplied", "other_order", "rejected",
)


class DeviationDB(Base):
    """Something in the stock or on an order that does not add up.

    Found by app/workshop/deviations, which computes everything from the
    workshop's own records, or reported by a person. `key` says what it is
    about and is the same every time it is found, so one thing is one row
    however often it is looked for. `signature` is what it looked like:
    a settled one opens again only when that has changed."""

    __tablename__ = "deviations"

    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_deviations_id_tenant"),
        UniqueConstraint("tenant_id", "key", name="uq_deviations_tenant_key"),
        CheckConstraint(_in("status", DEVIATION_STATUSES), name="ck_deviations_status"),
        CheckConstraint(_in("severity", DEVIATION_SEVERITIES), name="ck_deviations_severity"),
        CheckConstraint(f"confidence IS NULL OR {_in('confidence', DEVIATION_CONFIDENCES)}",
                        name="ck_deviations_confidence"),
        CheckConstraint(f"decision IS NULL OR {_in('decision', MATERIAL_DECISIONS)}", name="ck_deviations_decision"),
        CheckConstraint(f"cause IS NULL OR {_in('cause', COUNT_REASONS)}", name="ck_deviations_cause"),
        CheckConstraint("occurrences >= 1", name="ck_deviations_occurrences"),
        ForeignKeyConstraint(["part_id", "tenant_id"], ["parts.id", "parts.tenant_id"],
                             name="fk_deviations_part_same_tenant"),
        ForeignKeyConstraint(["work_order_id", "tenant_id"], ["work_orders.id", "work_orders.tenant_id"],
                             name="fk_deviations_work_order_same_tenant"),
        ForeignKeyConstraint(["machine_id", "tenant_id"], ["machines.id", "machines.tenant_id"],
                             name="fk_deviations_machine_same_tenant"),
        ForeignKeyConstraint(["location_id", "tenant_id"], ["stock_locations.id", "stock_locations.tenant_id"],
                             name="fk_deviations_location_same_tenant"),
        Index("ix_deviations_tenant_status", "tenant_id", "status"),
        Index("ix_deviations_work_order", "work_order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_deviations_tenant_id_tenants"), nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    key: Mapped[str] = mapped_column(String(200), nullable=False)
    signature: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    severity: Mapped[str] = mapped_column(String(10), nullable=False)
    # Why it has that severity, in words.
    reasons: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(15), nullable=False, default="open")
    part_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    work_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    machine_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    location_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(QUANTITY, nullable=True)
    # What it may be worth, and what that is counted at: "purchase" or
    # "sales" (the part's prices). Possible money, never money earned.
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    amount_basis: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # What the order's invoice grew by when missing material was added.
    confirmed_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    confidence: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # The records it was made from, the causes it can have and what to do.
    sources: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    causes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    action: Mapped[str | None] = mapped_column(Text, nullable=True)
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_deviations_assigned_to_users"), nullable=True,
    )
    # The cause somebody found, one of the stock count's reasons.
    cause: Mapped[str | None] = mapped_column(String(20), nullable=True)
    decision: Mapped[str | None] = mapped_column(String(20), nullable=True)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_deviations_decided_by_users"), nullable=True,
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Reported by a person; those the app found have nobody.
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_deviations_created_by_users"), nullable=True,
    )
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )
    # Set while what it was about is no longer so.
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # How many times it has come back, with the first.
    occurrences: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")


class DeviationEventDB(Base):
    """What happened to a deviation. Rows are never changed."""

    __tablename__ = "deviation_events"

    __table_args__ = (
        CheckConstraint(_in("kind", DEVIATION_EVENTS), name="ck_deviation_events_kind"),
        ForeignKeyConstraint(["deviation_id", "tenant_id"], ["deviations.id", "deviations.tenant_id"],
                             name="fk_deviation_events_deviation_same_tenant"),
        Index("ix_deviation_events_deviation", "deviation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_deviation_events_tenant_id_tenants"), nullable=False,
    )
    deviation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # Nobody: seen by the app.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_deviation_events_user_id_users"), nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )


# The nine hazard pictograms of the CLP regulation, by their codes.
HAZARD_PICTOGRAMS = ("GHS01", "GHS02", "GHS03", "GHS04", "GHS05", "GHS06", "GHS07", "GHS08", "GHS09")


class ChemicalDB(Base):
    """An article that is a chemical product. Where it is, how much, its
    batches and their dates are the article's own.

    What is said about hazards, storage and protection is what a person
    has read in one safety data sheet, `verified_sheet_id`: never without
    a sheet, and out of date when a newer sheet has come."""

    __tablename__ = "chemicals"

    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_chemicals_id_tenant"),
        UniqueConstraint("tenant_id", "part_id", name="uq_chemicals_tenant_part"),
        ForeignKeyConstraint(["part_id", "tenant_id"], ["parts.id", "parts.tenant_id"], name="fk_chemicals_part_same_tenant"),
        CheckConstraint(
            "(verified_sheet_id IS NULL) = (verified_by IS NULL) AND (verified_sheet_id IS NULL) = (verified_at IS NULL)",
            name="ck_chemicals_verified",
        ),
        CheckConstraint(
            "verified_sheet_id IS NOT NULL"
            " OR (pictograms = '[]'::jsonb AND storage_info IS NULL AND protective_equipment IS NULL)",
            name="ck_chemicals_safety_from_sheet",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_chemicals_tenant_id_tenants"), nullable=False,
    )
    part_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    manufacturer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When somebody should check that the sheet is still the latest.
    review_due: Mapped[date | None] = mapped_column(Date, nullable=True)

    # As written in the sheet.
    pictograms: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    storage_info: Mapped[str | None] = mapped_column(Text, nullable=True)
    protective_equipment: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Kept on the same chemical by the service; the two tables point at
    # each other, so the key is added after both exist.
    verified_sheet_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("chemical_sheets.id", name="fk_chemicals_verified_sheet_id_chemical_sheets", use_alter=True),
        nullable=True,
    )
    verified_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_chemicals_verified_by_users"), nullable=True,
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_chemicals_created_by_users"), nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )


class ChemicalSheetDB(Base):
    """A safety data sheet as it was given. Rows and files are never
    changed or removed: older sheets are the history."""

    __tablename__ = "chemical_sheets"

    __table_args__ = (
        ForeignKeyConstraint(["chemical_id", "tenant_id"], ["chemicals.id", "chemicals.tenant_id"],
                             name="fk_chemical_sheets_chemical_same_tenant"),
        UniqueConstraint("chemical_id", "sha256", name="uq_chemical_sheets_chemical_file"),
        CheckConstraint("btrim(source) <> ''", name="ck_chemical_sheets_source"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", name="fk_chemical_sheets_tenant_id_tenants"), nullable=False,
    )
    chemical_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    # As the sheet itself says.
    version_date: Mapped[date] = mapped_column(Date, nullable=False)
    # Where it was fetched: the supplier's or the manufacturer's page.
    source: Mapped[str] = mapped_column(String(300), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Under STORAGE_DIR/chemical-sheets/<tenant id>/.
    stored_name: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", name="fk_chemical_sheets_uploaded_by_users"), nullable=False,
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )
