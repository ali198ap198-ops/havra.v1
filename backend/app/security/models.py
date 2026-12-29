import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.security.permissions import UserRole
from app.tenants.db_models import TenantDB


# The roles the database accepts; the same list as UserRole.
USER_ROLE_CHECK = "role IN ({})".format(
    ", ".join(f"'{role.value}'" for role in UserRole)
)

class UserDB(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(USER_ROLE_CHECK, name="ck_users_role"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        nullable=False,
        index=True,
    )

    hashed_password: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    role: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )


    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id"),
        nullable=True,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # When the user finished or skipped the introduction; NULL for someone new.
    introduced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    tenant = relationship(TenantDB, back_populates="users")

    @property
    def is_new(self) -> bool:
        """Whether the app should greet them and offer to show them around."""
        return self.introduced_at is None

class RefreshTokenDB(Base):
    """A refresh token, stored only as a SHA-256 hash.

    Each use replaces it with a new one (rotation) and records the
    replacement in replaced_by_id. A replaced or revoked token that is
    presented again means it was copied: every token of the user is then
    revoked. The exception is a replaced token presented again within a few
    seconds while its replacement is still valid, which is two tabs or a
    retried request refreshing at the same time (see session_service).
    """

    __tablename__ = "refresh_tokens"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_refresh_tokens_token_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE", name="fk_refresh_tokens_user_id_users"),
        nullable=False,
        index=True,
    )

    # SHA-256 of the token, hex.
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # The token that replaced this one when it was used.
    replaced_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "refresh_tokens.id",
            ondelete="SET NULL",
            name="fk_refresh_tokens_replaced_by_id_refresh_tokens",
        ),
        nullable=True,
    )


class LoginAttemptDB(Base):
    """One login attempt, for throttling repeated failures.

    Only the normalized e-mail address and the client IP are kept, and
    rows older than a day are deleted.
    """

    __tablename__ = "login_attempts"
    __table_args__ = (
        Index("ix_login_attempts_email_created_at", "email", "created_at"),
        Index("ix_login_attempts_ip_created_at", "ip_address", "created_at"),
        Index("ix_login_attempts_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    email: Mapped[str] = mapped_column(String(255), nullable=False)

    ip_address: Mapped[str] = mapped_column(String(45), nullable=False)

    succeeded: Mapped[bool] = mapped_column(Boolean, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class VerificationCodeDB(Base):
    """A one-time code sent by e-mail (see verification_service).

    `email` is where it was sent: the account's address for a forgotten
    password, the new address for a change. user_id is empty when a
    password was asked for with an address without an account; the row is
    kept so that the limits work the same. Rows older than a day are
    deleted when the next code is asked for.
    """

    __tablename__ = "verification_codes"
    __table_args__ = (
        CheckConstraint("purpose IN ('password_reset', 'email_change')", name="ck_verification_codes_purpose"),
        Index("ix_verification_codes_email_created_at", "email", "created_at"),
        Index("ix_verification_codes_user_id_created_at", "user_id", "created_at"),
        Index("ix_verification_codes_ip_created_at", "ip_address", "created_at"),
        Index("ix_verification_codes_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    purpose: Mapped[str] = mapped_column(String(20), nullable=False)

    email: Mapped[str] = mapped_column(String(255), nullable=False)

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE", name="fk_verification_codes_user_id_users"),
        nullable=True,
    )

    # HMAC-SHA256 of the code, hex.
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    ip_address: Mapped[str] = mapped_column(String(45), nullable=False)

    # Wrong guesses so far.
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # Used, or replaced by a newer code.
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
