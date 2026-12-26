"""Immutable transaction ledger, denomination breakdown, idempotency, and balance enquiry models."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Nullable, utc_now_iso


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint(
            "tx_type IN ('deposit','withdrawal','atm_deposit','atm_withdrawal','transfer_sent','transfer_received','adjustment','reversal')",
            name="ck_tx_type",
        ),
        CheckConstraint("direction IN ('credit', 'debit')", name="ck_tx_direction"),
        CheckConstraint("amount_paise > 0", name="ck_tx_amount_pos"),
        CheckConstraint("balance_before_paise >= 0", name="ck_tx_bal_before"),
        CheckConstraint("balance_after_paise >= 0", name="ck_tx_bal_after"),
        CheckConstraint(
            "(direction = 'credit' AND balance_after_paise = balance_before_paise + amount_paise) OR "
            "(direction = 'debit' AND balance_after_paise = balance_before_paise - amount_paise)",
            name="ck_tx_balance_math",
        ),
        CheckConstraint(
            "channel IN ('branch_sim', 'atm', 'online_transfer', 'system')",
            name="ck_tx_channel",
        ),
        CheckConstraint("entry_mode IN ('auto', 'manual', 'atm')", name="ck_tx_entry_mode"),
        CheckConstraint(
            "length(value_date) = 10 AND value_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'",
            name="ck_tx_value_date",
        ),
        CheckConstraint("status IN ('completed', 'reversed')", name="ck_tx_status"),
        Index("idx_tx_account_date", "account_id", "value_date", "created_at"),
        Index("idx_tx_customer_type", "customer_id", "tx_type", "created_at"),
        Index("idx_tx_transfer_pair", "transfer_pair_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_uid: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customer_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    card_id: Mapped[Nullable[int]] = mapped_column(
        Integer, ForeignKey("cards.id", ondelete="RESTRICT"), nullable=True
    )
    counterparty_account_id: Mapped[Nullable[int]] = mapped_column(
        Integer, ForeignKey("customer_accounts.id", ondelete="RESTRICT"), nullable=True
    )
    counterparty_account_number: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    counterparty_ifsc: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    counterparty_name: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    transfer_pair_id: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    reversal_of_transaction_id: Mapped[Nullable[int]] = mapped_column(
        Integer, ForeignKey("transactions.id", ondelete="RESTRICT"), nullable=True
    )
    tx_type: Mapped[str] = mapped_column(Text, nullable=False)
    direction: Mapped[str] = mapped_column(Text, nullable=False)
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_before_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_after_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_in_words: Mapped[str] = mapped_column(Text, nullable=False)
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    entry_mode: Mapped[str] = mapped_column(Text, nullable=False)
    value_date: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(Text, nullable=False, default="completed")
    idempotency_key: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class TransactionDenomination(Base):
    __tablename__ = "transaction_denominations"
    __table_args__ = (
        UniqueConstraint("transaction_id", "denomination_paise", name="uq_tx_denom_value"),
        CheckConstraint(
            "denomination_paise IN (200000, 50000, 20000, 10000, 5000, 2000, 1000, 500, 100)",
            name="ck_tx_denom_value",
        ),
        CheckConstraint("note_count >= 0", name="ck_tx_denom_count"),
        CheckConstraint("line_total_paise = denomination_paise * note_count", name="ck_tx_denom_math"),
        Index("idx_tx_denoms_tx", "transaction_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("transactions.id", ondelete="RESTRICT"), nullable=False
    )
    denomination_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    note_count: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total_paise: Mapped[int] = mapped_column(Integer, nullable=False)


class TransactionIdempotency(Base):
    __tablename__ = "transaction_idempotency"
    __table_args__ = (
        UniqueConstraint("customer_id", "endpoint", "idempotency_key", name="uq_tx_idempotency_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    request_hash: Mapped[str] = mapped_column(Text, nullable=False)
    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_json: Mapped[str] = mapped_column(Text, nullable=False)
    transaction_id: Mapped[Nullable[int]] = mapped_column(
        Integer, ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)


class CustomerBalanceEnquiry(Base):
    """Audit trail for ATM balance enquiries without modifying financial ledger."""

    __tablename__ = "customer_balance_enquiries"
    __table_args__ = (
        CheckConstraint("balance_snapshot_paise >= 0", name="ck_bal_enq_nonneg"),
        Index("idx_balance_enquiries_customer", "customer_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    enquiry_uid: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customer_accounts.id", ondelete="CASCADE"), nullable=False
    )
    card_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("cards.id", ondelete="CASCADE"), nullable=False
    )
    balance_snapshot_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
