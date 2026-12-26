"""Customer, profile, address, document, signature, recovery, OTP, and session models."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Nullable, utc_now_iso


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (
        CheckConstraint("email = lower(email) AND instr(email, '@') > 1", name="ck_customers_email_lower"),
        CheckConstraint("role IN ('customer', 'admin', 'operator')", name="ck_customers_role"),
        CheckConstraint("is_active IN (0, 1)", name="ck_customers_is_active"),
        CheckConstraint("email_verified IN (0, 1)", name="ck_customers_email_verified"),
        CheckConstraint("failed_login_count >= 0", name="ck_customers_failed_login"),
        Index("idx_customers_email", "email"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False, default="customer")
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    email_verified: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    email_verified_at: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    failed_login_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    login_locked_until: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    last_login_at: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)

    profile: Mapped[Nullable["CustomerProfile"]] = relationship(
        back_populates="customer", uselist=False, cascade="all, delete-orphan"
    )
    addresses: Mapped[list["CustomerAddress"]] = relationship(
        back_populates="customer", cascade="all, delete-orphan"
    )
    documents: Mapped[list["CustomerDocument"]] = relationship(
        back_populates="customer", cascade="all, delete-orphan"
    )
    signature: Mapped[Nullable["CustomerSignature"]] = relationship(
        back_populates="customer", uselist=False, cascade="all, delete-orphan"
    )
    recovery_questions: Mapped[list["CustomerRecoveryQuestion"]] = relationship(
        back_populates="customer", cascade="all, delete-orphan"
    )


class CustomerProfile(Base):
    __tablename__ = "customer_profiles"
    __table_args__ = (
        CheckConstraint("length(trim(first_name)) > 0", name="ck_profiles_first_name"),
        CheckConstraint("length(trim(last_name)) > 0", name="ck_profiles_last_name"),
        CheckConstraint(
            "gender IN ('Male', 'Female', 'Prefer not to say', 'Not specified', 'Prefer not to say / Not specified')",
            name="ck_profiles_gender",
        ),
        CheckConstraint(
            "length(date_of_birth) = 10 AND date_of_birth GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'",
            name="ck_profiles_dob_iso",
        ),
        CheckConstraint(
            "mobile_number IS NULL OR length(trim(mobile_number)) BETWEEN 7 AND 20",
            name="ck_profiles_mobile_len",
        ),
    )

    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), primary_key=True
    )
    first_name: Mapped[str] = mapped_column(Text, nullable=False)
    middle_name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_name: Mapped[str] = mapped_column(Text, nullable=False)
    gender: Mapped[str] = mapped_column(Text, nullable=False)
    date_of_birth: Mapped[str] = mapped_column(Text, nullable=False)
    mobile_number: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)

    customer: Mapped["Customer"] = relationship(back_populates="profile")


class CustomerAddress(Base):
    __tablename__ = "customer_addresses"
    __table_args__ = (
        UniqueConstraint("customer_id", "address_type", name="uq_customer_address_type"),
        CheckConstraint("address_type IN ('current', 'permanent')", name="ck_addresses_type"),
        CheckConstraint("same_as_current IN (0, 1)", name="ck_addresses_same"),
        Index("idx_customer_addresses_customer", "customer_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    address_type: Mapped[str] = mapped_column(Text, nullable=False)
    house_number: Mapped[str] = mapped_column(Text, nullable=False)
    street_area: Mapped[str] = mapped_column(Text, nullable=False)
    city: Mapped[str] = mapped_column(Text, nullable=False)
    district: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    same_as_current: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)

    customer: Mapped["Customer"] = relationship(back_populates="addresses")


class CustomerDocument(Base):
    __tablename__ = "customer_documents"
    __table_args__ = (
        CheckConstraint(
            "doc_category IN ('profile_photo', 'pdf_attachment', 'signature_upload', 'kyc_document')",
            name="ck_customer_docs_category",
        ),
        CheckConstraint("byte_size > 0", name="ck_customer_docs_size"),
        CheckConstraint("length(sha256_hex) = 64", name="ck_customer_docs_sha256"),
        CheckConstraint("is_active IN (0, 1)", name="ck_customer_docs_active"),
        Index("idx_customer_documents_lookup", "customer_id", "doc_category", "is_active"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    doc_category: Mapped[str] = mapped_column(Text, nullable=False)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256_hex: Mapped[str] = mapped_column(Text, nullable=False)
    content_blob: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    uploaded_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)

    customer: Mapped["Customer"] = relationship(back_populates="documents")


class CustomerSignature(Base):
    __tablename__ = "customer_signatures"
    __table_args__ = (
        CheckConstraint("signature_type IN ('type', 'draw', 'upload')", name="ck_signatures_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    signature_type: Mapped[str] = mapped_column(Text, nullable=False)
    typed_text: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    font_family: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    image_blob: Mapped[Nullable[bytes]] = mapped_column(LargeBinary, nullable=True)
    image_mime_type: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    document_id: Mapped[Nullable[int]] = mapped_column(
        Integer, ForeignKey("customer_documents.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)

    customer: Mapped["Customer"] = relationship(back_populates="signature")


class CustomerRecoveryQuestion(Base):
    __tablename__ = "customer_recovery_questions"
    __table_args__ = (
        UniqueConstraint("customer_id", "question_number", name="uq_customer_recovery_qnum"),
        CheckConstraint("question_number IN (1, 2, 3)", name="ck_recovery_qnum"),
        CheckConstraint("failed_attempts >= 0", name="ck_recovery_failed_attempts"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    question_number: Mapped[int] = mapped_column(Integer, nullable=False)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    answer_hash: Mapped[str] = mapped_column(Text, nullable=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)

    customer: Mapped["Customer"] = relationship(back_populates="recovery_questions")


class RegistrationSession(Base):
    """Temporary server-side registration draft; never stores plaintext passwords/PINs."""

    __tablename__ = "registration_sessions"
    __table_args__ = (
        CheckConstraint("email IS NULL OR email = lower(email)", name="ck_reg_sess_email_lower"),
        CheckConstraint("email_verified IN (0, 1)", name="ck_reg_sess_verified"),
        CheckConstraint(
            "temp_signature_type IS NULL OR temp_signature_type IN ('type', 'draw', 'upload')",
            name="ck_reg_sess_sig_type",
        ),
        CheckConstraint(
            "status IN ('active', 'completed', 'expired', 'abandoned')",
            name="ck_reg_sess_status",
        ),
        Index("idx_registration_sessions_email", "email", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    email: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    email_verified: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    verified_otp_id: Mapped[Nullable[int]] = mapped_column(Integer, nullable=True)
    draft_payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    temp_photo_blob: Mapped[Nullable[bytes]] = mapped_column(LargeBinary, nullable=True)
    temp_photo_mime: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    temp_photo_name: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    temp_pdf_blob: Mapped[Nullable[bytes]] = mapped_column(LargeBinary, nullable=True)
    temp_pdf_mime: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    temp_pdf_name: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    temp_signature_type: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    temp_signature_text: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    temp_signature_blob: Mapped[Nullable[bytes]] = mapped_column(LargeBinary, nullable=True)
    temp_signature_mime: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)


class EmailVerificationOtp(Base):
    __tablename__ = "email_verification_otps"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="ck_otps_email_lower"),
        CheckConstraint(
            "purpose IN ('registration', 'forgot_password', 'account_reactivation', 'card_reactivation', 'owner_verification')",
            name="ck_otps_purpose",
        ),
        CheckConstraint("attempts >= 0", name="ck_otps_attempts"),
        CheckConstraint("max_attempts > 0", name="ck_otps_max_attempts"),
        CheckConstraint(
            "status IN ('pending', 'verified', 'expired', 'invalidated', 'exhausted')",
            name="ck_otps_status",
        ),
        CheckConstraint(
            "delivery_status IN ('queued', 'smtp_accepted', 'failed')",
            name="ck_otps_delivery_status",
        ),
        Index("idx_otps_email_purpose_created", "email", "purpose", "created_at"),
        Index("idx_otps_ip_created", "request_ip", "created_at"),
        Index("idx_otps_session_status", "registration_session_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    registration_session_id: Mapped[Nullable[int]] = mapped_column(
        Integer, ForeignKey("registration_sessions.id", ondelete="SET NULL"), nullable=True
    )
    customer_id: Mapped[Nullable[int]] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=True
    )
    otp_hash: Mapped[str] = mapped_column(Text, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    resend_available_at: Mapped[str] = mapped_column(Text, nullable=False)
    verified_at: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    delivery_status: Mapped[str] = mapped_column(Text, nullable=False, default="queued")
    smtp_error_code: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    request_ip: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class AuthSession(Base):
    """Revocable server-side session for authenticated customers (supporting table)."""

    __tablename__ = "auth_sessions"
    __table_args__ = (
        Index("idx_auth_sessions_customer_active", "customer_id", "revoked_at", "expires_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    session_token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    csrf_token_hash: Mapped[str] = mapped_column(Text, nullable=False)
    ip_address: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    user_agent: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    revoked_at: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class SecurityRateLimit(Base):
    """Persistent SQLite rate-limiting bucket replacing external caches (supporting table)."""

    __tablename__ = "security_rate_limits"
    __table_args__ = (CheckConstraint("attempt_count >= 0", name="ck_rate_limits_count"),)

    bucket_key: Mapped[str] = mapped_column(Text, primary_key=True)
    window_start: Mapped[str] = mapped_column(Text, nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)
