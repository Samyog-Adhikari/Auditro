"""Authentication and user models."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from sqlalchemy import Boolean, CheckConstraint, Enum, String
from sqlalchemy.orm import Mapped, mapped_column

from gate.db_types import TimestampUUIDMixin, UtcDateTime
from gate.extensions import Base

UserRole = Literal["junior", "senior", "manager", "partner", "admin"]
USER_ROLES: tuple[str, ...] = ("junior", "senior", "manager", "partner", "admin")


class User(TimestampUUIDMixin, Base):
    """Staff user account for dashboard login, approvals, and intake trust."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="ck_users_email_lower"),
    )

    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    google_email: Mapped[str | None] = mapped_column(String(320), unique=True, nullable=True)
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[str] = mapped_column(
        Enum(*USER_ROLES, name="user_role_enum", native_enum=False),
        nullable=False,
        default="junior",
    )
    can_approve_rules: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(512), nullable=True)
    totp_secret_enc: Mapped[str | None] = mapped_column(String(256), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)

    @property
    def is_authenticated(self) -> bool:
        """Flask-Login compatibility property."""
        return self.is_active

    @property
    def is_anonymous(self) -> bool:
        """Flask-Login compatibility property."""
        return False

    def get_id(self) -> str:
        """Return string UUID for Flask-Login session storage."""
        return str(self.id)
