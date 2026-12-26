"""Account and atomic identifier sequence models."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Nullable, utc_now_iso


class AccountNumberSequence(Base):
    """Atomic 16-digit account number sequence (482916375028 + 0001..9999)."""

    __tablename__ = "account_number_sequences"
    __table_args__ = (
        CheckConstraint(
            "length(prefix) = 12 AND prefix GLOB '[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]'",
            name="ck_acct_seq_prefix",
        ),
        CheckConstraint("last_value >= 0 AND last_value <= max_value", name="ck_acct_seq_bounds"),
        CheckConstraint("max_value = 9999", name="ck_acct_seq_max"),
        CheckConstraint("is_exhausted IN (0, 1)", name="ck_acct_seq_exhausted"),
        CheckConstraint("is_active IN (0, 1)", name="ck_acct_seq_active"),
    )

    prefix: Mapped[str] = mapped_column(Text, primary_key=True)
    last_value: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_value: Mapped[int] = mapped_column(Integer, nullable=False, default=9999)
    is_exhausted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)


class MockIfscSequence(Base):
    """Atomic 11-char Mockstra routing code sequence (MOCK + '0' + 000001..999999)."""

    __tablename__ = "mock_ifsc_sequences"
    __table_args__ = (
        CheckConstraint(
            "length(prefix) = 4 AND prefix = upper(prefix) AND prefix GLOB '[A-Z][A-Z][A-Z][A-Z]'",
            name="ck_ifsc_seq_prefix",
        ),
        CheckConstraint("last_value >= 0 AND last_value <= max_value", name="ck_ifsc_seq_bounds"),
        CheckConstraint("max_value = 999999", name="ck_ifsc_seq_max"),
        CheckConstraint("is_exhausted IN (0, 1)", name="ck_ifsc_seq_exhausted"),
        CheckConstraint("is_active IN (0, 1)", name="ck_ifsc_seq_active"),
    )

    prefix: Mapped[str] = mapped_column(Text, primary_key=True)
    last_value: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_value: Mapped[int] = mapped_column(Integer, nullable=False, default=999999)
    is_exhausted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)


class CustomerAccount(Base):
    __tablename__ = "customer_accounts"
    __table_args__ = (
        CheckConstraint(
            "length(account_number) = 16 AND account_number GLOB '[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]'",
            name="ck_accounts_number_16_digits",
        ),
        CheckConstraint(
            "length(mock_ifsc_code) = 11 AND mock_ifsc_code = upper(mock_ifsc_code) AND mock_ifsc_code GLOB '[A-Z][A-Z][A-Z][A-Z]0[0-9][0-9][0-9][0-9][0-9][0-9]'",
            name="ck_accounts_ifsc_11_chars",
        ),
        CheckConstraint("account_type IN ('savings')", name="ck_accounts_type"),
        CheckConstraint("currency = 'INR'", name="ck_accounts_currency"),
        CheckConstraint("balance_paise >= 0", name="ck_accounts_balance_nonneg"),
        CheckConstraint("status IN ('active', 'deactivated')", name="ck_accounts_status"),
        CheckConstraint("daily_withdrawal_limit_paise > 0", name="ck_accounts_withdraw_limit"),
        CheckConstraint("daily_transfer_limit_paise > 0", name="ck_accounts_transfer_limit"),
        Index("idx_customer_accounts_customer", "customer_id"),
        Index("idx_customer_accounts_lookup", "account_number", "mock_ifsc_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    account_number: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    mock_ifsc_code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    account_type: Mapped[str] = mapped_column(Text, nullable=False, default="savings")
    currency: Mapped[str] = mapped_column(Text, nullable=False, default="INR")
    balance_paise: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    deactivated_at: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    deactivation_reason: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    daily_withdrawal_limit_paise: Mapped[int] = mapped_column(Integer, nullable=False, default=10_000_000)
    daily_transfer_limit_paise: Mapped[int] = mapped_column(Integer, nullable=False, default=25_000_000)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)
