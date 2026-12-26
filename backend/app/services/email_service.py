"""Brevo SMTP ONLY email delivery service (Port 587 + STARTTLS + EmailMessage)."""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

from flask import current_app

from app.utils.errors import ApiError


def build_otp_email_message(
    *,
    recipient_email: str,
    otp_code: str,
    purpose: str,
    sender_email: str,
    sender_name: str,
    expiry_minutes: int = 5,
) -> EmailMessage:
    """Construct the exact mandatory Mockstra Bank OTP email."""
    msg = EmailMessage()
    msg["From"] = formataddr((sender_name, sender_email))
    msg["To"] = recipient_email

    if purpose == "registration":
        msg["Subject"] = "Mockstra Bank — Your Email Verification OTP"
        context_lines = (
            "You have initiated a new customer account registration.\n\n"
            "You are currently requesting to verify your email address for your Mockstra Bank customer account.\n\n"
            "Your Email Verification OTP is:\n\n"
            f"{otp_code}\n\n"
            f"This OTP is valid for {expiry_minutes} minutes and can be used only once.\n\n"
            "Please enter this OTP on the Mockstra Bank registration form.\n\n"
            "Never share your OTP with anyone.\n\n"
            "If you did not initiate this registration, please ignore this email.\n"
        )
    else:
        purpose_title = {
            "forgot_password": "Password Recovery Verification",
            "account_reactivation": "Account Reactivation Verification",
            "card_reactivation": "Card Recovery Verification",
            "owner_verification": "Owner Identity Verification",
        }.get(purpose, "Security Verification")
        msg["Subject"] = f"Mockstra Bank — {purpose_title} OTP"
        context_lines = (
            f"You have initiated a {purpose_title.lower()} request for your Mockstra Bank account.\n\n"
            "Your Security Verification OTP is:\n\n"
            f"{otp_code}\n\n"
            f"This OTP is valid for {expiry_minutes} minutes and can be used only once.\n\n"
            "Never share your OTP with anyone.\n\n"
            "If you did not request this verification, please review your Mockstra Bank security settings.\n"
        )

    body = (
        "Dear Customer,\n\n"
        "Welcome to Mockstra Bank!\n\n"
        f"{context_lines}\n"
        "Regards,\n"
        "Mockstra Bank Team.\n"
    )
    msg.set_content(body)
    return msg


def _build_smtp_api_error(exc: Exception) -> ApiError:
    """Map SMTP/network exceptions into sanitized ApiError without exposing secrets, emails, or OTPs."""
    if isinstance(exc, smtplib.SMTPResponseException):
        smtp_code = exc.smtp_code if isinstance(getattr(exc, "smtp_code", None), int) else None
        if smtp_code == 525:
            return ApiError(
                "EMAIL_DELIVERY_FAILED",
                "Email Delivery Failed: Brevo SMTP authorized IP restriction (SMTP 525).",
                502,
                details={
                    "smtpCode": 525,
                    "smtpErrorCode": "SMTP_AUTHORIZED_IP_RESTRICTION",
                    "reason": "authorized_ip_restriction",
                },
            )
        if isinstance(exc, smtplib.SMTPAuthenticationError):
            code_suffix = f" (SMTP {smtp_code})" if smtp_code is not None else ""
            details: dict[str, int | str] = {
                "smtpErrorCode": "SMTP_AUTHENTICATION_FAILED",
                "reason": "authentication_failed",
            }
            if smtp_code is not None:
                details["smtpCode"] = smtp_code
            return ApiError(
                "EMAIL_DELIVERY_FAILED",
                f"Email Delivery Failed: Brevo SMTP authentication failed{code_suffix}.",
                502,
                details=details,
            )
        code_suffix = f", SMTP {smtp_code}" if smtp_code is not None else ""
        details = {
            "smtpErrorCode": "SMTP_TRANSMISSION_ERROR",
            "reason": "transmission_failed",
        }
        if smtp_code is not None:
            details["smtpCode"] = smtp_code
        return ApiError(
            "EMAIL_DELIVERY_FAILED",
            f"Email Delivery Failed: Brevo SMTP transmission error ({type(exc).__name__}{code_suffix}).",
            502,
            details=details,
        )

    return ApiError(
        "EMAIL_DELIVERY_FAILED",
        f"Email Delivery Failed: Brevo SMTP transmission error ({type(exc).__name__}).",
        502,
        details={
            "smtpErrorCode": "SMTP_TRANSMISSION_ERROR",
            "reason": "transmission_failed",
        },
    )


def send_otp_via_brevo_smtp(
    *,
    recipient_email: str,
    otp_code: str,
    purpose: str,
) -> None:
    """Transmit OTP email strictly through Brevo SMTP on port 587 using STARTTLS.

    Raises ``ApiError`` if Brevo SMTP credentials are missing, host is invalid, or
    SMTP submission fails — never simulates email delivery success.
    """
    cfg = current_app.config
    host = str(cfg.get("SMTP_HOST", "")).strip()
    port = int(cfg.get("SMTP_PORT", 587))
    username = str(cfg.get("SMTP_USERNAME", "")).strip()
    password = str(cfg.get("SMTP_PASSWORD", "")).strip()
    sender_email = str(cfg.get("SMTP_SENDER_EMAIL", "")).strip()
    sender_name = str(cfg.get("SMTP_SENDER_NAME", "Mockstra Bank")).strip()
    use_tls = bool(cfg.get("SMTP_USE_TLS", True))
    expiry_minutes = int(cfg.get("OTP_EXPIRY_MINUTES", 5))

    if host.lower() != "smtp-relay.brevo.com" or port != 587 or not use_tls:
        raise ApiError(
            "EMAIL_DELIVERY_MISCONFIGURED",
            "Brevo SMTP requires smtp-relay.brevo.com on port 587 with STARTTLS enabled.",
            500,
        )

    placeholder_values = {
        "",
        "YOUR_BREVO_SMTP_LOGIN",
        "YOUR_BREVO_SMTP_KEY",
        "YOUR_VERIFIED_SENDER",
    }
    if username in placeholder_values or password in placeholder_values or sender_email in placeholder_values:
        raise ApiError(
            "EMAIL_DELIVERY_UNCONFIGURED",
            "Email Delivery Failed: Brevo SMTP credentials are not configured on the backend.",
            503,
        )

    msg = build_otp_email_message(
        recipient_email=recipient_email,
        otp_code=otp_code,
        purpose=purpose,
        sender_email=sender_email,
        sender_name=sender_name,
        expiry_minutes=expiry_minutes,
    )

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP(host, port, timeout=15) as smtp:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
            smtp.login(username, password)
            refused = smtp.send_message(msg)
            if refused:
                raise ApiError(
                    "EMAIL_DELIVERY_FAILED",
                    "Email Delivery Failed: Brevo SMTP refused recipient address.",
                    502,
                    details={
                        "smtpErrorCode": "SMTP_RECIPIENT_REFUSED",
                        "reason": "recipient_refused",
                    },
                )
    except ApiError:
        raise
    except (smtplib.SMTPException, OSError) as exc:
        raise _build_smtp_api_error(exc) from exc
