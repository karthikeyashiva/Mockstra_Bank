"""Notification and security audit log models."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Nullable, utc_now_iso


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ("
            "'deposit_completed','withdrawal_completed','atm_withdrawal_completed','atm_deposit_completed',"
            "'transfer_sent','transfer_received','card_created','card_deactivated','card_reactivated',"
            "'card_pin_reset','account_status_changed','security_warning','password_updated')",
            name="ck_notifications_event_type",
        ),
        CheckConstraint("is_read IN (0, 1)", name="ck_notifications_is_read"),
        Index("idx_notifications_customer_unread", "customer_id", "is_read", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    related_entity_type: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    related_entity_id: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    is_read: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    read_at: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        CheckConstraint(
            "actor_type IN ('customer', 'admin', 'operator', 'system')",
            name="ck_audit_actor_type",
        ),
        Index("idx_audit_logs_customer_created", "customer_id", "created_at"),
        Index("idx_audit_logs_action_created", "action", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[Nullable[int]] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="SET NULL"), nullable=True
    )
    actor_type: Mapped[str] = mapped_column(Text, nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    ip_address: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    user_agent: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
