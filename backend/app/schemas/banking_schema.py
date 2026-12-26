"""Pydantic schemas for customer profile, account status, cards, and transactions."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.auth_schema import AddressPayload, RecoveryAnswerPayload

CardCategory = Literal["debit", "credit", "shopping", "prepaid"]


class UpdateProfilePayload(BaseModel):
    firstName: str | None = Field(default=None, min_length=1, max_length=80)
    middleName: str | None = Field(default=None, max_length=80)
    lastName: str | None = Field(default=None, min_length=1, max_length=80)

    @field_validator("firstName", "lastName")
    @classmethod
    def non_blank_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("First and last name cannot be blank.")
        return cleaned
    mobileNumber: str | None = Field(default=None, max_length=20)
    currentAddress: AddressPayload | None = None
    sameAsCurrentAddress: bool | None = None
    permanentAddress: AddressPayload | None = None

    @field_validator("mobileNumber")
    @classmethod
    def check_mobile(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if not s:
            return None
        if len(s) < 7 or len(s) > 20 or not re.fullmatch(r"[+\d\s()-]{7,20}", s):
            raise ValueError("Mobile number must be 7–20 digits/phone characters.")
        return s


class AccountStatusPayload(BaseModel):
    action: Literal["deactivate", "reactivate"]
    reason: str | None = Field(default=None, max_length=250)
    verificationMode: Literal["otp", "recovery_questions"] | None = None
    otp: str | None = None
    recoveryAnswers: list[RecoveryAnswerPayload] | None = None


class ApplyCardPayload(BaseModel):
    cardCategory: CardCategory
    pin: str = Field(pattern=r"^\d{4}$")
    confirmPin: str = Field(pattern=r"^\d{4}$")
    dailyLimitPaise: int = Field(default=5_000_000, gt=0, le=50_000_000)

    @model_validator(mode="after")
    def match_pins(self) -> "ApplyCardPayload":
        if self.pin != self.confirmPin:
            raise ValueError("Card PIN and Confirm PIN do not match.")
        return self


class CardLimitPayload(BaseModel):
    cardId: int = Field(gt=0)
    dailyLimitPaise: int = Field(gt=0, le=50_000_000)


class CardDeactivatePayload(BaseModel):
    cardId: int = Field(gt=0)
    reason: str | None = Field(default=None, max_length=200)


class CardRecoveryVerifyPayload(BaseModel):
    cardId: int = Field(gt=0)
    verificationMode: Literal["otp", "recovery_questions"]
    purpose: Literal["reactivate", "reset_pin"] = "reactivate"
    otp: str | None = None
    recoveryAnswers: list[RecoveryAnswerPayload] | None = None

    @model_validator(mode="after")
    def validate_verify(self) -> "CardRecoveryVerifyPayload":
        if self.verificationMode == "otp":
            if not self.otp or not re.fullmatch(r"\d{6}", self.otp.strip()):
                raise ValueError("A 6-digit email OTP is required.")
        else:
            if not self.recoveryAnswers or {q.questionNumber for q in self.recoveryAnswers} != {1, 2, 3}:
                raise ValueError("Answers to all 3 recovery questions are required.")
        return self


class CardRecoveryInvalidatePayload(BaseModel):
    cardId: int | None = Field(default=None, gt=0)
    recoveryToken: str | None = Field(default=None, max_length=256)


class CardReactivatePayload(BaseModel):
    cardId: int = Field(gt=0)
    verificationMode: Literal["otp", "recovery_questions"]
    recoveryToken: str | None = Field(default=None, min_length=16, max_length=256)
    otp: str | None = None
    recoveryAnswers: list[RecoveryAnswerPayload] | None = None
    newPin: str = Field(pattern=r"^\d{4}$")
    confirmNewPin: str = Field(pattern=r"^\d{4}$")

    @model_validator(mode="after")
    def validate_reactivation(self) -> "CardReactivatePayload":
        if self.newPin != self.confirmNewPin:
            raise ValueError("PINs do not match. Please enter the same PIN in both fields.")
        if self.recoveryToken and self.recoveryToken.strip():
            return self
        if self.verificationMode == "otp":
            if not self.otp or not re.fullmatch(r"\d{6}", self.otp):
                raise ValueError("A 6-digit email OTP is required.")
        else:
            if not self.recoveryAnswers or {q.questionNumber for q in self.recoveryAnswers} != {1, 2, 3}:
                raise ValueError("Answers to all 3 recovery questions are required.")
        return self


class CardResetPinPayload(BaseModel):
    cardId: int = Field(gt=0)
    verificationMode: Literal["current_pin", "otp", "recovery_questions"] = "current_pin"
    currentPin: str | None = None
    recoveryToken: str | None = Field(default=None, min_length=16, max_length=256)
    otp: str | None = None
    recoveryAnswers: list[RecoveryAnswerPayload] | None = None
    newPin: str = Field(pattern=r"^\d{4}$")
    confirmNewPin: str = Field(pattern=r"^\d{4}$")

    @model_validator(mode="after")
    def validate_pin_reset(self) -> "CardResetPinPayload":
        if self.newPin != self.confirmNewPin:
            raise ValueError("PINs do not match. Please enter the same PIN in both fields.")
        if self.verificationMode == "current_pin":
            if not self.currentPin or not re.fullmatch(r"\d{4}", self.currentPin):
                raise ValueError("Current 4-digit card PIN is required.")
        elif self.recoveryToken and self.recoveryToken.strip():
            return self
        elif self.verificationMode == "otp":
            if not self.otp or not re.fullmatch(r"\d{6}", self.otp):
                raise ValueError("A 6-digit email OTP is required.")
        else:
            if not self.recoveryAnswers or {q.questionNumber for q in self.recoveryAnswers} != {1, 2, 3}:
                raise ValueError("Answers to all 3 recovery questions are required.")
        return self


class DepositPayload(BaseModel):
    valueDate: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    entryMode: Literal["auto", "manual"] = "auto"
    targetAccountNumber: str = Field(pattern=r"^\d{16}$")
    targetIfscCode: str = Field(pattern=r"^[A-Z]{4}0\d{6}$")
    denominations: dict[str, Any]
    description: str = Field(default="", max_length=200)

    @field_validator("description", mode="before")
    @classmethod
    def clean_optional_description(cls, v: Any) -> Any:
        if v is None:
            return ""
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("targetIfscCode")
    @classmethod
    def upper_ifsc(cls, v: str) -> str:
        return v.strip().upper()

    @field_validator("valueDate")
    @classmethod
    def valid_date(cls, v: str) -> str:
        y, m, d = (int(x) for x in v.split("-"))
        dt = date(y, m, d)
        if dt.year < 2020 or dt.year > 2100:
            raise ValueError("Transaction date out of supported range.")
        return v


class WithdrawalPayload(BaseModel):
    valueDate: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    entryMode: Literal["auto", "manual"] = "auto"
    accountNumber: str = Field(pattern=r"^\d{16}$")
    mockIfscCode: str = Field(pattern=r"^[A-Z]{4}0\d{6}$")
    denominations: dict[str, Any]
    description: str = Field(default="", max_length=200)

    @field_validator("description", mode="before")
    @classmethod
    def clean_optional_description(cls, v: Any) -> Any:
        if v is None:
            return ""
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("mockIfscCode")
    @classmethod
    def upper_ifsc(cls, v: str) -> str:
        return v.strip().upper()

    @field_validator("valueDate")
    @classmethod
    def valid_date(cls, v: str) -> str:
        y, m, d = (int(x) for x in v.split("-"))
        dt = date(y, m, d)
        if dt.year < 2020 or dt.year > 2100:
            raise ValueError("Transaction date out of supported range.")
        return v


class AtmVerifyPinPayload(BaseModel):
    cardId: int = Field(gt=0)
    pin: str = Field(pattern=r"^\d{4}$")


class AtmTransactionPayload(BaseModel):
    cardId: int = Field(gt=0)
    atmSessionToken: str = Field(min_length=8)
    transactionType: Literal["deposit", "withdrawal", "balance_enquiry"]
    amountPaise: int | None = Field(default=None, gt=0)
    denominations: dict[str, Any] | None = None


def _parse_rupees_to_paise(raw_value: Any) -> int:
    """Strictly convert a rupee amount (str/int/float) to positive integer paise via Decimal."""
    if isinstance(raw_value, bool):
        raise ValueError("Transfer amount must be a valid positive INR number.")
    raw_str = str(raw_value).strip()
    if not raw_str:
        raise ValueError("Transfer amount is required.")
    try:
        dec = Decimal(raw_str)
    except InvalidOperation as exc:
        raise ValueError("Transfer amount must be a valid numeric INR value.") from exc
    if not dec.is_finite():
        raise ValueError("Transfer amount must be a finite number.")
    if dec <= 0:
        raise ValueError("Transfer amount must be greater than ₹0.00.")
    exp = dec.as_tuple().exponent
    if isinstance(exp, int) and exp < -2:
        raise ValueError("Transfer amount cannot have more than 2 decimal places (paise).")
    paise = int((dec * Decimal("100")).to_integral_exact())
    if paise <= 0:
        raise ValueError("Transfer amount must be greater than ₹0.00.")
    return paise


class VerifyRecipientPayload(BaseModel):
    accountNumber: str = Field(pattern=r"^\d{16}$")
    mockIfscCode: str = Field(pattern=r"^[A-Z]{4}0\d{6}$")

    @field_validator("accountNumber", mode="before")
    @classmethod
    def clean_account(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else v

    @field_validator("mockIfscCode", mode="before")
    @classmethod
    def upper_ifsc(cls, v: Any) -> Any:
        return v.strip().upper() if isinstance(v, str) else v


class MoneyTransferPayload(BaseModel):
    valueDate: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    recipientAccountNumber: str = Field(pattern=r"^\d{16}$")
    recipientIfscCode: str = Field(pattern=r"^[A-Z]{4}0\d{6}$")
    amountPaise: int | None = Field(default=None)
    amountRupees: str | int | float | None = Field(default=None)
    denominations: dict[str, Any] | None = Field(default=None)
    description: str = Field(default="", max_length=200)

    @field_validator("recipientAccountNumber", mode="before")
    @classmethod
    def clean_recipient_account(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else v

    @field_validator("recipientIfscCode", mode="before")
    @classmethod
    def upper_ifsc(cls, v: Any) -> Any:
        return v.strip().upper() if isinstance(v, str) else v

    @field_validator("description", mode="before")
    @classmethod
    def normalize_description(cls, v: Any) -> str:
        if v is None:
            return ""
        if not isinstance(v, str):
            raise ValueError("Transaction description must be text.")
        return v.strip()

    @field_validator("valueDate")
    @classmethod
    def valid_date(cls, v: str) -> str:
        y, m, d = (int(x) for x in v.split("-"))
        dt = date(y, m, d)
        if dt.year < 2020 or dt.year > 2100:
            raise ValueError("Transaction date out of supported range.")
        return v

    @field_validator("amountPaise", mode="before")
    @classmethod
    def strict_amount_paise(cls, v: Any) -> Any:
        if v is None:
            return None
        if isinstance(v, bool) or isinstance(v, float) or not isinstance(v, int):
            raise ValueError("amountPaise must be a whole integer in paise.")
        if v <= 0:
            raise ValueError("Transfer amount must be greater than ₹0.00.")
        return v

    @model_validator(mode="after")
    def validate_amount_sources(self) -> "MoneyTransferPayload":
        parsed_rupees_paise: int | None = None
        if self.amountRupees is not None:
            parsed_rupees_paise = _parse_rupees_to_paise(self.amountRupees)

        if self.amountPaise is not None and parsed_rupees_paise is not None:
            if self.amountPaise != parsed_rupees_paise:
                raise ValueError("Conflicting amountPaise and amountRupees values provided.")

        if self.amountPaise is None and parsed_rupees_paise is not None:
            self.amountPaise = parsed_rupees_paise

        if self.amountPaise is None and self.denominations is None:
            raise ValueError("Transfer amount is required.")

        return self


class SupportRequestCreatePayload(BaseModel):
    category: Literal["account", "card", "transaction", "otp_security", "general"] = "general"
    subject: str = Field(min_length=3, max_length=140)
    description: str = Field(min_length=10, max_length=2000)


class SupportRequestClosePayload(BaseModel):
    note: str | None = Field(default=None, max_length=500)
