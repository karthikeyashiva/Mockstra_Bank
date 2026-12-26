"""Pydantic validation schemas for auth, registration, OTP, and password recovery."""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.security.hashing import normalize_recovery_answer

AllowedGender = Literal["Male", "Female", "Prefer not to say", "Not specified", "Prefer not to say / Not specified"]
AllowedOtpPurpose = Literal[
    "registration", "forgot_password", "account_reactivation", "card_reactivation", "owner_verification"
]

RECOVERY_QUESTION_TEXTS: dict[int, str] = {
    1: "What is your school name?",
    2: "What is your favourite hero or heroine name?",
    3: "Who is your best friend?",
}

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validate_strong_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("Password must be at least 12 characters.")
    if not re.search(r"[A-Z]", password):
        raise ValueError("Password must include an uppercase letter.")
    if not re.search(r"[a-z]", password):
        raise ValueError("Password must include a lowercase letter.")
    if not re.search(r"\d", password):
        raise ValueError("Password must include a number.")
    if not re.search(r"[^A-Za-z0-9]", password):
        raise ValueError("Password must include a special character.")
    return password


class AddressPayload(BaseModel):
    houseNumber: str = Field(min_length=1, max_length=60)
    streetArea: str = Field(min_length=1, max_length=120)
    city: str = Field(min_length=1, max_length=80)
    district: str = Field(min_length=1, max_length=80)
    state: str = Field(min_length=1, max_length=80)

    @field_validator("houseNumber", "streetArea", "city", "district", "state")
    @classmethod
    def strip_nonempty(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Address field is required.")
        return cleaned


class RecoveryAnswerPayload(BaseModel):
    questionNumber: Literal[1, 2, 3]
    answer: str = Field(min_length=1, max_length=200)


class SendOtpPayload(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    purpose: AllowedOtpPurpose
    registrationSessionToken: str | None = None

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        norm = v.strip().lower()
        if not _EMAIL_RE.match(norm):
            raise ValueError("Enter a valid email address.")
        return norm


class VerifyOtpPayload(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    otp: str = Field(pattern=r"^\d{6}$")
    purpose: AllowedOtpPurpose
    registrationSessionToken: str | None = None

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        norm = v.strip().lower()
        if not _EMAIL_RE.match(norm):
            raise ValueError("Enter a valid email address.")
        return norm


class RegisterCustomerPayload(BaseModel):
    registrationSessionToken: str = Field(min_length=8)
    firstName: str = Field(min_length=1, max_length=80)
    middleName: str = Field(default="", max_length=80)
    lastName: str = Field(min_length=1, max_length=80)
    gender: AllowedGender
    dateOfBirth: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    mobileNumber: str | None = Field(default=None, max_length=20)
    email: str = Field(min_length=3, max_length=200)
    currentAddress: AddressPayload
    sameAsCurrentAddress: bool = False
    permanentAddress: AddressPayload | None = None
    signatureType: Literal["type", "draw", "upload"]
    signatureTypedText: str | None = Field(default=None, max_length=120)
    password: str
    confirmPassword: str
    recoveryAnswers: list[RecoveryAnswerPayload] = Field(min_length=3, max_length=3)

    @field_validator("firstName", "lastName")
    @classmethod
    def validate_names(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Name cannot be blank.")
        return s

    @field_validator("middleName")
    @classmethod
    def clean_middle(cls, v: str) -> str:
        return v.strip()

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        norm = v.strip().lower()
        if not _EMAIL_RE.match(norm):
            raise ValueError("Enter a valid email address.")
        return norm

    @field_validator("dateOfBirth")
    @classmethod
    def check_calendar_dob(cls, v: str) -> str:
        y, m, d = (int(x) for x in v.split("-"))
        dob = date(y, m, d)
        today = date.today()
        if dob > today or dob.year < 1900:
            raise ValueError("Date of birth is out of valid range.")
        return v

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

    @field_validator("password")
    @classmethod
    def check_password(cls, v: str) -> str:
        return validate_strong_password(v)

    @model_validator(mode="after")
    def cross_check(self) -> "RegisterCustomerPayload":
        if self.password != self.confirmPassword:
            raise ValueError("Password and confirmation password do not match.")
        if not self.sameAsCurrentAddress and self.permanentAddress is None:
            raise ValueError("Permanent address is required unless Same as Current Address is checked.")
        qnums = {q.questionNumber for q in self.recoveryAnswers}
        if qnums != {1, 2, 3}:
            raise ValueError("All three recovery questions (Q1, Q2, Q3) must be answered.")
        for item in self.recoveryAnswers:
            if not normalize_recovery_answer(item.answer):
                raise ValueError(f"Answer for recovery question {item.questionNumber} cannot be empty.")
        if self.signatureType == "type" and not (self.signatureTypedText or "").strip():
            raise ValueError("Typed signature text is required for typed signatures.")
        return self


class LoginPayload(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=200)

    @field_validator("email")
    @classmethod
    def norm_email(cls, v: str) -> str:
        norm = v.strip().lower()
        if not _EMAIL_RE.match(norm):
            raise ValueError("Enter a valid email address.")
        return norm


class ForgotPasswordStatusPayload(BaseModel):
    email: str = Field(min_length=3, max_length=200)

    @field_validator("email")
    @classmethod
    def norm_email(cls, v: str) -> str:
        norm = v.strip().lower()
        if not _EMAIL_RE.match(norm):
            raise ValueError("Enter a valid email address.")
        return norm


class ResetPasswordPayload(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    verificationMode: Literal["otp", "recovery_questions"]
    otp: str | None = None
    resetToken: str | None = None
    recoveryAnswers: list[RecoveryAnswerPayload] | None = None
    newPassword: str
    confirmPassword: str

    @field_validator("email")
    @classmethod
    def norm_email(cls, v: str) -> str:
        norm = v.strip().lower()
        if not _EMAIL_RE.match(norm):
            raise ValueError("Enter a valid email address.")
        return norm

    @field_validator("newPassword")
    @classmethod
    def check_pw(cls, v: str) -> str:
        return validate_strong_password(v)

    @model_validator(mode="after")
    def validate_mode(self) -> "ResetPasswordPayload":
        if self.newPassword != self.confirmPassword:
            raise ValueError("Create Password and Confirm Password do not match.")
        if self.verificationMode == "recovery_questions":
            if not self.recoveryAnswers or {q.questionNumber for q in self.recoveryAnswers} != {1, 2, 3}:
                raise ValueError("Answers for all three recovery questions are required.")
        return self


class UpdateRecoveryQuestionsPayload(BaseModel):
    currentPassword: str = Field(min_length=1, max_length=200)
    otp: str = Field(pattern=r"^\d{6}$")
    recoveryAnswers: list[RecoveryAnswerPayload] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def validate_questions(self) -> "UpdateRecoveryQuestionsPayload":
        if not self.currentPassword:
            raise ValueError("Current account password is required.")
        qnums = {q.questionNumber for q in self.recoveryAnswers}
        if qnums != {1, 2, 3}:
            raise ValueError("All three recovery questions (Q1, Q2, Q3) must be answered.")
        for item in self.recoveryAnswers:
            if not normalize_recovery_answer(item.answer):
                raise ValueError(f"Answer for recovery question {item.questionNumber} cannot be empty.")
        return self
