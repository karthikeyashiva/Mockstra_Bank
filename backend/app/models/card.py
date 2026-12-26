"""Simulated cards, card security attempts, and card application models."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Nullable, utc_now_iso


class Card(Base):
    __tablename__ = "cards"
    __table_args__ = (
        CheckConstraint(
            "card_category IN ('debit', 'credit', 'shopping', 'prepaid')",
            name="ck_cards_category",
        ),
        CheckConstraint(
            "length(card_last4) = 4 AND card_last4 GLOB '[0-9][0-9][0-9][0-9]'",
            name="ck_cards_last4",
        ),
        CheckConstraint("expiry_month BETWEEN 1 AND 12", name="ck_cards_exp_month"),
        CheckConstraint("expiry_year >= 2026", name="ck_cards_exp_year"),
        CheckConstraint("daily_limit_paise > 0", name="ck_cards_daily_limit"),
        CheckConstraint("status IN ('active', 'deactivated', 'blocked_pin')", name="ck_cards_status"),
        CheckConstraint("consecutive_pin_failures >= 0", name="ck_cards_pin_failures"),
        Index("idx_cards_customer_status", "customer_id", "status"),
        Index("idx_cards_account_category", "account_id", "card_category"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    card_uid: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customer_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    card_category: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    card_number_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    card_last4: Mapped[str] = mapped_column(Text, nullable=False)
    masked_number: Mapped[str] = mapped_column(Text, nullable=False)
    card_network_label: Mapped[str] = mapped_column(Text, nullable=False, default="Mockstra Sim")
    expiry_month: Mapped[int] = mapped_column(Integer, nullable=False)
    expiry_year: Mapped[int] = mapped_column(Integer, nullable=False)
    pin_hash: Mapped[str] = mapped_column(Text, nullable=False)
    daily_limit_paise: Mapped[int] = mapped_column(Integer, nullable=False, default=5_000_000)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    consecutive_pin_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked_at: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    reactivated_at: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)


class CardSecurityAttempt(Base):
    __tablename__ = "card_security_attempts"
    __table_args__ = (
        CheckConstraint(
            "attempt_type IN ('atm_pin_verify', 'pin_reset', 'card_reactivate', 'card_deactivate')",
            name="ck_card_sec_attempt_type",
        ),
        CheckConstraint("success IN (0, 1)", name="ck_card_sec_success"),
        CheckConstraint("failure_count_after >= 0", name="ck_card_sec_failures"),
        Index("idx_card_security_attempts_card", "card_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    card_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("cards.id", ondelete="CASCADE"), nullable=False
    )
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    attempt_type: Mapped[str] = mapped_column(Text, nullable=False)
    success: Mapped[int] = mapped_column(Integer, nullable=False)
    failure_count_after: Mapped[int] = mapped_column(Integer, nullable=False)
    ip_address: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    user_agent: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class CardApplicationRecord(Base):
    __tablename__ = "card_application_records"
    __table_args__ = (
        CheckConstraint(
            "card_category IN ('debit', 'credit', 'shopping', 'prepaid')",
            name="ck_card_apps_category",
        ),
        CheckConstraint(
            "status IN ('draft', 'reviewed', 'approved', 'rejected')",
            name="ck_card_apps_status",
        ),
        Index("idx_card_apps_customer", "customer_id", "submitted_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_uid: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customer_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    card_category: Mapped[str] = mapped_column(Text, nullable=False)
    card_id: Mapped[Nullable[int]] = mapped_column(
        Integer, ForeignKey("cards.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, default="approved")
    submitted_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)
