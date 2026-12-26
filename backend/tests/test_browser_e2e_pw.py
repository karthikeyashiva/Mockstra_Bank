"""Isolated Playwright Browser E2E Suite for Mockstra Bank (Desktop 1440x900 & Mobile 390x844).

Runs Flask + Vite preview server (built into tmp_path) on ephemeral ports strictly backed by
isolated tmp_path DB1 & DB2 SQLite files. Never touches live backend/instance/*.db.

Usage:
    pytest tests/test_browser_e2e_pw.py -v
    python tests/test_browser_e2e_pw.py
"""

from __future__ import annotations

import contextlib
import csv
import glob
import io
import os
import pathlib
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Iterator

import pytest
import requests
from playwright.sync_api import BrowserContext, Page, expect, sync_playwright
from werkzeug.serving import make_server

BACKEND_ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
FRONTEND_ROOT = REPO_ROOT / "frontend"

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app import create_app
from app.extensions import get_admin_db_session, get_db_session
from app.services import otp_service, owner_service
from app.utils.dev_seed import seed_knowledge_base


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _discover_browser_launch_kwargs() -> dict[str, Any]:
    """Locate cached Playwright Chromium or local Edge/Chrome without downloading browsers."""
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    candidates: list[str] = []
    if local_app_data:
        pw_dir = pathlib.Path(local_app_data) / "ms-playwright"
        if pw_dir.exists():
            candidates.extend(
                sorted(glob.glob(str(pw_dir / "chromium-*" / "chrome-win64" / "chrome.exe")), reverse=True)
            )
            candidates.extend(
                sorted(
                    glob.glob(
                        str(
                            pw_dir
                            / "chromium_headless_shell-*"
                            / "chrome-headless-shell-win64"
                            / "chrome-headless-shell.exe"
                        )
                    ),
                    reverse=True,
                )
            )
    for sys_path in (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ):
        if pathlib.Path(sys_path).exists():
            candidates.append(sys_path)

    for cand in candidates:
        if pathlib.Path(cand).exists():
            return {"executable_path": cand, "headless": True}
    return {"headless": True}


def _wait_http_ready(url: str, timeout_sec: float = 35.0) -> None:
    deadline = time.monotonic() + timeout_sec
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            resp = requests.get(url, timeout=1.5)
            if resp.status_code < 500:
                return
        except Exception as exc:
            last_err = exc
        time.sleep(0.2)
    raise RuntimeError(f"Server did not become ready at {url} within {timeout_sec}s: {last_err}")


def _terminate_process_tree(proc: subprocess.Popen[Any]) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


@contextlib.contextmanager
def isolated_e2e_servers(tmp_dir: pathlib.Path) -> Iterator[dict[str, Any]]:
    """Build frontend into tmp_dir and start Flask + Vite preview backed strictly by tmp_dir DB1 & DB2."""
    live_db1 = BACKEND_ROOT / "instance" / "mockstra_bank.db"
    live_db2 = BACKEND_ROOT / "instance" / "mockstra_admin_security.db"
    db1_path = (tmp_dir / "e2e_customer_banking.db").resolve()
    db2_path = (tmp_dir / "e2e_owner_admin_security.db").resolve()
    dist_dir = (tmp_dir / "vite_dist").resolve()

    assert db1_path != live_db1.resolve()
    assert db2_path != live_db2.resolve()

    vite_bin = FRONTEND_ROOT / "node_modules" / ".bin" / ("vite.cmd" if os.name == "nt" else "vite")
    build_res = subprocess.run(
        [str(vite_bin), "build", "--outDir", str(dist_dir)],
        cwd=str(FRONTEND_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    if build_res.returncode != 0:
        raise RuntimeError(
            f"Vite build failed (rc={build_res.returncode}):\n{build_res.stdout}\n{build_res.stderr}"
        )

    flask_port = _find_free_port()
    vite_port = _find_free_port()
    vite_origin = f"http://127.0.0.1:{vite_port}"

    otp_lock = threading.Lock()
    otp_inbox: dict[str, list[str]] = {}

    orig_cust_send = otp_service.send_otp_via_brevo_smtp
    orig_owner_send = owner_service.send_otp_via_brevo_smtp
    app = None
    flask_server = None
    flask_thread = None
    vite_proc = None

    def _capture_smtp(*, recipient_email: str, otp_code: str, purpose: str, **_kwargs: Any) -> None:
        with otp_lock:
            otp_inbox.setdefault(recipient_email.strip().lower(), []).append(otp_code)

    try:
        otp_service.send_otp_via_brevo_smtp = _capture_smtp
        owner_service.send_otp_via_brevo_smtp = _capture_smtp

        app = create_app(
            {
                "TESTING": True,
                "FLASK_ENV": "development",
                "SECRET_KEY": "e2e-isolated-secret-key-not-production",
                "OWNER_ENCRYPTION_KEY": "e2e-isolated-owner-encryption-key-only",
                "SQLITE_CUSTOMER_DB_PATH": str(db1_path),
                "SQLITE_ADMIN_DB_PATH": str(db2_path),
                "ALLOW_AUTO_DB_INIT": True,
                "CORS_ALLOWED_ORIGINS": [vite_origin, f"http://localhost:{vite_port}"],
                "SMTP_HOST": "smtp-relay.brevo.com",
                "SMTP_PORT": 587,
                "SMTP_USERNAME": "",
                "SMTP_PASSWORD": "",
                "SMTP_SENDER_EMAIL": "",
                "LLM_PROVIDER": "unconfigured",
                "LLM_API_KEY": "",
                "LLM_MODEL": "",
                "LLM_BASE_URL": "",
                "EMBEDDING_PROVIDER": "",
                "EMBEDDING_MODEL": "",
                "EMBEDDING_API_KEY": "",
                "OCR_PROVIDER": "local",
                "TESSERACT_CMD": "",
                "VOICE_STT_PROVIDER": "",
                "VOICE_STT_API_KEY": "",
                "VOICE_TTS_PROVIDER": "",
                "VOICE_TTS_API_KEY": "",
                "WEB_SEARCH_PROVIDER": "",
                "WEB_SEARCH_API_KEY": "",
            }
        )

        with app.app_context():
            seed_knowledge_base(get_db_session())

        flask_server = make_server("127.0.0.1", flask_port, app, threaded=True)
        flask_thread = threading.Thread(target=flask_server.serve_forever, daemon=True)
        flask_thread.start()

        vite_env = os.environ.copy()
        vite_env["VITE_API_PROXY_TARGET"] = f"http://127.0.0.1:{flask_port}"
        vite_proc = subprocess.Popen(
            [
                str(vite_bin),
                "preview",
                "--host",
                "127.0.0.1",
                "--port",
                str(vite_port),
                "--strictPort",
                "--outDir",
                str(dist_dir),
            ],
            cwd=str(FRONTEND_ROOT),
            env=vite_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        _wait_http_ready(f"http://127.0.0.1:{flask_port}/api/health", timeout_sec=25.0)
        _wait_http_ready(f"{vite_origin}/", timeout_sec=35.0)
        yield {
            "app": app,
            "base_url": vite_origin,
            "flask_url": f"http://127.0.0.1:{flask_port}",
            "db1_path": db1_path,
            "db2_path": db2_path,
            "otp_inbox": otp_inbox,
            "otp_lock": otp_lock,
        }
    finally:
        otp_service.send_otp_via_brevo_smtp = orig_cust_send
        owner_service.send_otp_via_brevo_smtp = orig_owner_send
        if vite_proc is not None:
            _terminate_process_tree(vite_proc)
        if flask_server is not None:
            flask_server.shutdown()
        if flask_thread is not None:
            flask_thread.join(timeout=5)
        if app is not None:
            app.extensions["db_engine"].dispose()
            app.extensions["admin_db_engine"].dispose()


def _pop_latest_otp(env_ctx: dict[str, Any], email: str, timeout_sec: float = 10.0) -> str:
    deadline = time.monotonic() + timeout_sec
    key = email.strip().lower()
    while time.monotonic() < deadline:
        with env_ctx["otp_lock"]:
            codes = env_ctx["otp_inbox"].get(key)
            if codes:
                return codes.pop()
        time.sleep(0.1)
    raise AssertionError(f"Timed out waiting for captured OTP for {email}")


def _configure_context_routes(ctx: BrowserContext) -> None:
    """Bypass external font CDN in headless tests so offline/slow DNS never stalls page load."""
    ctx.route("https://fonts.googleapis.com/**", lambda route: route.abort())
    ctx.route("https://fonts.gstatic.com/**", lambda route: route.abort())


def _goto(page: Page, url: str) -> None:
    page.goto(url, wait_until="domcontentloaded", timeout=20000)
    page.wait_for_selector("#root > *", timeout=15000)


def _assert_no_horizontal_overflow(page: Page, route_label: str) -> None:
    metrics = page.evaluate(
        "() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth })"
    )
    assert metrics["scrollWidth"] <= metrics["innerWidth"] + 1, (
        f"Horizontal overflow detected on {route_label}: "
        f"scrollWidth={metrics['scrollWidth']} > innerWidth={metrics['innerWidth']}"
    )


def _assert_basic_a11y(page: Page, route_label: str, *, require_heading: bool = True) -> None:
    if require_heading:
        page.wait_for_selector("h1, h2, h3", state="attached", timeout=10000)
    info = page.evaluate(
        """() => ({
            headings: document.querySelectorAll('h1, h2, h3').length,
            buttonsWithoutName: Array.from(document.querySelectorAll('button')).filter(b => {
                const txt = (b.innerText || '').trim();
                const aria = (b.getAttribute('aria-label') || '').trim();
                const title = (b.getAttribute('title') || '').trim();
                return !txt && !aria && !title;
            }).length,
            brokenImages: Array.from(document.querySelectorAll('img')).filter(img => img.complete && img.naturalWidth === 0).length
        })"""
    )
    if require_heading:
        assert info["headings"] >= 1, f"Expected at least 1 heading on {route_label}"
    assert info["buttonsWithoutName"] == 0, f"Found unlabeled buttons on {route_label}: {info}"
    assert info["brokenImages"] == 0, f"Found broken images on {route_label}: {info}"


def _fill_pin_boxes(page: Page, prefix: str, code: str) -> None:
    inputs = page.locator(f'input[aria-label^="{prefix}"]')
    count = inputs.count()
    assert count == len(code), f"Expected {len(code)} boxes for '{prefix}', found {count}"
    for idx, ch in enumerate(code):
        inputs.nth(idx).fill(ch)


def _register_second_customer_http(
    env_ctx: dict[str, Any], email: str, first_name: str, last_name: str
) -> dict[str, str]:
    """Create a second verified customer via the live Flask HTTP API on isolated DB1."""
    base = env_ctx["flask_url"]
    sess = requests.Session()
    d = sess.post(f"{base}/api/auth/session", json={}, timeout=5)
    assert d.status_code == 200
    reg_token = d.json()["data"]["registrationSessionToken"]

    s = sess.post(
        f"{base}/api/email/send-otp",
        json={"email": email, "purpose": "registration", "registrationSessionToken": reg_token},
        timeout=5,
    )
    assert s.status_code == 200
    otp = _pop_latest_otp(env_ctx, email)

    v = sess.post(
        f"{base}/api/email/verify-otp",
        json={
            "email": email,
            "otp": otp,
            "purpose": "registration",
            "registrationSessionToken": reg_token,
        },
        timeout=5,
    )
    assert v.status_code == 200

    reg = sess.post(
        f"{base}/api/auth/register",
        json={
            "registrationSessionToken": reg_token,
            "firstName": first_name,
            "middleName": "",
            "lastName": last_name,
            "gender": "Female",
            "dateOfBirth": "1996-05-12",
            "mobileNumber": "+919876501234",
            "email": email,
            "currentAddress": {
                "houseNumber": "22",
                "streetArea": "Indiranagar",
                "city": "Bengaluru",
                "district": "Bengaluru Urban",
                "state": "Karnataka",
            },
            "sameAsCurrentAddress": True,
            "permanentAddress": None,
            "signatureType": "type",
            "signatureTypedText": f"{first_name} {last_name}",
            "password": "RecipientPass!2026",
            "confirmPassword": "RecipientPass!2026",
            "recoveryAnswers": [
                {"questionNumber": 1, "answer": "National Public School"},
                {"questionNumber": 2, "answer": "Iron Man"},
                {"questionNumber": 3, "answer": "Ananya"},
            ],
        },
        timeout=5,
    )
    assert reg.status_code == 201, reg.text
    data = reg.json()["data"]
    return {
        "accountNumber": data["accountNumber"],
        "mockIfscCode": data["mockIfscCode"],
        "fullName": f"{first_name} {last_name}",
    }


def run_browser_e2e_suite(tmp_dir: pathlib.Path) -> dict[str, Any]:
    """Execute full Desktop (1440x900) and Mobile (390x844) browser E2E suite."""
    live_db1 = BACKEND_ROOT / "instance" / "mockstra_bank.db"
    live_db2 = BACKEND_ROOT / "instance" / "mockstra_admin_security.db"
    before_live = {
        str(p): (p.stat().st_size, p.stat().st_mtime_ns) if p.exists() else None
        for p in (live_db1, live_db2)
    }

    page_errors: list[str] = []
    server_5xx: list[str] = []
    routes_verified: list[str] = []

    with isolated_e2e_servers(tmp_dir) as env_ctx:
        base_url = env_ctx["base_url"]
        launch_kwargs = _discover_browser_launch_kwargs()

        recipient = _register_second_customer_http(
            env_ctx, email="e2e.priya@example.com", first_name="Priya", last_name="Kapoor"
        )

        primary_email = "e2e.aarav@example.com"
        primary_password = "MockstraE2E!2026"

        with sync_playwright() as pw:
            browser = pw.chromium.launch(**launch_kwargs)

            def _attach_listeners(page: Page) -> None:
                page.on("pageerror", lambda err: page_errors.append(f"{page.url}: {err}"))
                page.on(
                    "response",
                    lambda resp: (
                        server_5xx.append(f"{resp.status} {resp.url}")
                        if resp.status >= 500
                        else None
                    ),
                )

            # ==================================================================
            # 1. DESKTOP VIEWPORT (1440 x 900)
            # ==================================================================
            desktop_ctx = browser.new_context(
                viewport={"width": 1440, "height": 900},
                accept_downloads=True,
            )
            _configure_context_routes(desktop_ctx)
            page = desktop_ctx.new_page()
            _attach_listeners(page)

            # Onboarding Screens 1 -> 2 -> 3
            _goto(page, f"{base_url}/")
            expect(page.get_by_text("Karthikeyashivaputtha")).to_be_visible()
            _assert_no_horizontal_overflow(page, "desktop:/")
            _assert_basic_a11y(page, "desktop:/", require_heading=False)
            routes_verified.append("desktop:/")

            page.get_by_role("button", name="Continue to Choose Your Experience").click()
            expect(page.get_by_text("Choose your Experience")).to_be_visible()
            _assert_no_horizontal_overflow(page, "desktop:/experience")
            _assert_basic_a11y(page, "desktop:/experience")
            routes_verified.append("desktop:/experience")

            page.get_by_role("button", name="Enter Mockstra Bank").click()
            expect(page.get_by_text("Your Digital Banking Experience")).to_be_visible()
            _assert_no_horizontal_overflow(page, "desktop:/bank")
            routes_verified.append("desktop:/bank")

            # Protected route gating when unauthenticated
            _goto(page, f"{base_url}/dashboard")
            expect(page).to_have_url(f"{base_url}/sign-in", timeout=10000)
            _assert_no_horizontal_overflow(page, "desktop:/sign-in")

            # Registration Flow (/register -> /register/review -> /dashboard)
            _goto(page, f"{base_url}/register")
            expect(page.get_by_text("Create Account Form")).to_be_visible()
            _assert_no_horizontal_overflow(page, "desktop:/register")

            page.get_by_label("First Name", exact=True).fill("Aarav")
            page.get_by_label("Last Name", exact=True).fill("Mehta")
            page.get_by_label("Gender", exact=True).select_option("Male")
            page.get_by_label("Birth Day", exact=True).fill("15")
            page.get_by_label("Birth Month", exact=True).fill("08")
            page.get_by_label("Birth Year", exact=True).fill("1997")
            page.get_by_label("Mobile Number (Optional)", exact=True).fill("+919876543210")

            page.get_by_label("Email Address", exact=True).fill(primary_email)
            page.get_by_role("button", name="Verify Mail", exact=True).click()
            reg_otp = _pop_latest_otp(env_ctx, primary_email)
            _fill_pin_boxes(page, "Registration OTP digit", reg_otp)
            page.get_by_role("button", name="Confirm", exact=True).click()
            expect(page.get_by_text("Email Verified").first).to_be_visible(timeout=10000)

            page.get_by_label("Current House Number", exact=True).fill("12A")
            page.get_by_label("Current Street / Area", exact=True).fill("MG Road")
            page.get_by_label("Current City", exact=True).fill("Bengaluru")
            page.get_by_label("Current District", exact=True).fill("Bengaluru Urban")
            page.get_by_label("Current State", exact=True).fill("Karnataka")
            page.get_by_label("Same as Current Address", exact=True).check()

            page.get_by_label("Typed signature", exact=True).fill("Aarav Mehta")
            page.get_by_label("Create Password", exact=True).fill(primary_password)
            page.get_by_label("Confirm Password", exact=True).fill(primary_password)
            page.get_by_label("Answer for recovery question 1", exact=True).fill("St Xavier High")
            page.get_by_label("Answer for recovery question 2", exact=True).fill("Spider-Man")
            page.get_by_label("Answer for recovery question 3", exact=True).fill("Vikram")

            page.get_by_role("button", name="Review Details", exact=True).click()
            expect(page).to_have_url(f"{base_url}/register/review", timeout=10000)
            expect(
                page.get_by_role("button", name="Complete Registration", exact=True)
            ).to_be_visible(timeout=10000)
            expect(page.locator("input")).to_have_count(0, timeout=10000)
            assert primary_password not in page.content()
            _assert_no_horizontal_overflow(page, "desktop:/register/review")
            routes_verified.append("desktop:/register/review")

            page.get_by_role("button", name="Complete Registration", exact=True).click()
            expect(page).to_have_url(f"{base_url}/dashboard", timeout=15000)
            expect(page.get_by_text("Welcome to your Mockstra Bank Dashboard")).to_be_visible()
            expect(page.get_by_text("482916375028").first).to_be_visible()
            _assert_no_horizontal_overflow(page, "desktop:/dashboard")
            _assert_basic_a11y(page, "desktop:/dashboard")
            routes_verified.append("desktop:/dashboard")

            # Cash Deposit (/deposit)
            _goto(page, f"{base_url}/deposit")
            expect(page.get_by_text("Deposit Form")).to_be_visible()
            page.get_by_label("Count for ₹2000 notes").fill("1")
            page.get_by_label("Count for ₹500 notes").fill("2")
            expect(page.get_by_text("Three Thousand Rupees Only").first).to_be_visible()
            page.get_by_role("button", name="Complete Deposit Transaction").click()
            expect(page.get_by_text("Successfully Deposited")).to_be_visible(timeout=10000)
            _assert_no_horizontal_overflow(page, "desktop:/deposit")
            routes_verified.append("desktop:/deposit")

            # Cash Withdrawal (/withdraw) — error check + valid withdrawal
            _goto(page, f"{base_url}/withdraw")
            expect(page.get_by_text("Withdrawal Form")).to_be_visible()
            page.get_by_label("Count for ₹2000 notes").fill("2")
            page.get_by_role("button", name="Complete Withdrawal Transaction").click()
            expect(page.get_by_text("Insufficient balance")).to_be_visible()

            page.get_by_label("Count for ₹2000 notes").fill("")
            page.get_by_label("Count for ₹500 notes").fill("1")
            page.get_by_role("button", name="Complete Withdrawal Transaction").click()
            expect(page.get_by_text("Successfully Withdrawn")).to_be_visible(timeout=10000)
            _assert_no_horizontal_overflow(page, "desktop:/withdraw")
            routes_verified.append("desktop:/withdraw")

            # Cards Management & Card Application (/cards -> /cards/apply/debit -> /cards/review)
            _goto(page, f"{base_url}/cards")
            expect(page.get_by_text("Cards Management")).to_be_visible()
            page.get_by_role("button", name="+ Apply Debit Card").click()
            expect(page).to_have_url(f"{base_url}/cards/apply/debit", timeout=10000)
            expect(page.get_by_text("Applying Debit Card Form")).to_be_visible(timeout=10000)
            _fill_pin_boxes(page, "Create card PIN digit", "4829")
            _fill_pin_boxes(page, "Confirm card PIN digit", "4829")
            page.get_by_role("button", name="Review Details").click()
            expect(page).to_have_url(f"{base_url}/cards/review", timeout=10000)
            expect(
                page.get_by_role("button", name="Complete Debit Card Application")
            ).to_be_visible(timeout=10000)
            assert "4829" not in page.locator("form").inner_text()
            page.get_by_role("button", name="Complete Debit Card Application").click()
            expect(page).to_have_url(f"{base_url}/cards", timeout=10000)
            expect(page.get_by_text("Activated Cards: 1")).to_be_visible()
            _assert_no_horizontal_overflow(page, "desktop:/cards")
            routes_verified.append("desktop:/cards")

            # ATM Interface (/atm) — wrong PIN check + valid PIN + ATM deposit
            _goto(page, f"{base_url}/atm")
            expect(page.get_by_text("ATM Interface")).to_be_visible()
            expect(page.get_by_label("Card Select", exact=True)).to_contain_text("DEBIT", timeout=10000)
            _fill_pin_boxes(page, "ATM PIN digit", "1111")
            page.get_by_role("button", name="Continue", exact=True).click()
            expect(page.get_by_text("2 attempt(s) remaining")).to_be_visible(timeout=10000)

            _fill_pin_boxes(page, "ATM PIN digit", "4829")
            page.get_by_role("button", name="Continue", exact=True).click()
            expect(page.get_by_text("PIN Verified for")).to_be_visible(timeout=10000)

            page.get_by_label("Count for ₹500 notes", exact=True).fill("1")
            page.get_by_role("button", name="Complete Transaction", exact=True).click()
            expect(page.get_by_text("Successfully Processed").first).to_be_visible(timeout=10000)
            _assert_no_horizontal_overflow(page, "desktop:/atm")
            routes_verified.append("desktop:/atm")

            # Money Transfer (/transfer via Sidebar navigation & manual INR amount)
            page.get_by_role("button", name="Money Transfer", exact=True).click()
            expect(page).to_have_url(f"{base_url}/transfer", timeout=10000)
            expect(page.get_by_text("Money Transfer Form")).to_be_visible()
            expect(page.get_by_label("Count for ₹500 notes")).to_have_count(0)
            _fill_pin_boxes(page, "Account digit", recipient["accountNumber"])
            page.get_by_placeholder("MOCK0000001").fill(recipient["mockIfscCode"])
            page.get_by_role("button", name="Verify Recipient").click()
            expect(
                page.get_by_text(f"Verified Beneficiary: {recipient['fullName']}")
            ).to_be_visible(timeout=10000)
            verified_card_text = page.get_by_label("Verified Beneficiary Details").inner_text()
            assert recipient["accountNumber"] not in verified_card_text
            assert recipient["accountNumber"][-4:] in verified_card_text

            page.get_by_label("Transfer Amount (₹)", exact=False).fill("500")
            page.get_by_role("button", name="Complete Money Transfer").click()
            expect(page.get_by_text("Successfully Transferred")).to_be_visible(timeout=10000)
            expect(page.get_by_text("Transfer Receipt Preview")).to_be_visible(timeout=10000)
            page.get_by_role("button", name="View / Download Receipt").click()
            expect(page.get_by_text("Transaction Receipt")).to_be_visible(timeout=10000)
            page.get_by_role("button", name="Close modal").click()
            _assert_no_horizontal_overflow(page, "desktop:/transfer")
            routes_verified.append("desktop:/transfer")

            # Transaction History & Statement Export PDF + CSV (/transactions)
            _goto(page, f"{base_url}/transactions")
            expect(page.get_by_text("Transaction History & Receipts")).to_be_visible()
            _assert_no_horizontal_overflow(page, "desktop:/transactions")

            with page.expect_download() as pdf_dl_info:
                page.get_by_role("button", name="Download Statement PDF").click()
            pdf_dl = pdf_dl_info.value
            pdf_path = tmp_dir / pdf_dl.suggested_filename
            pdf_dl.save_as(str(pdf_path))
            assert pdf_path.read_bytes().startswith(b"%PDF-")

            with page.expect_download() as csv_dl_info:
                page.get_by_role("button", name="Export Statement CSV").click()
            csv_dl = csv_dl_info.value
            csv_path = tmp_dir / csv_dl.suggested_filename
            csv_dl.save_as(str(csv_path))
            csv_rows = list(csv.DictReader(io.StringIO(csv_path.read_text(encoding="utf-8"))))
            assert len(csv_rows) >= 4
            routes_verified.append("desktop:/transactions")

            # Transaction Analytics (/analytics)
            _goto(page, f"{base_url}/analytics")
            expect(page.get_by_text("Transaction Analytics").first).to_be_visible()
            expect(page.get_by_text("Credits vs Debits (INR)")).to_be_visible(timeout=10000)
            _assert_no_horizontal_overflow(page, "desktop:/analytics")
            routes_verified.append("desktop:/analytics")

            # Profile & Support Requests (/profile?tab=support)
            _goto(page, f"{base_url}/profile?tab=support")
            expect(page.get_by_text("New Support Request")).to_be_visible()
            page.get_by_placeholder("Briefly describe your request").fill("E2E Statement Check")
            page.get_by_placeholder(
                "Provide details without sharing passwords, PINs, or OTPs..."
            ).fill("Testing persistent support ticket submission in isolated E2E browser run.")
            page.get_by_role("button", name="Submit Support Request").click()
            expect(page.get_by_text("E2E Statement Check")).to_be_visible(timeout=10000)
            _assert_no_horizontal_overflow(page, "desktop:/profile")
            routes_verified.append("desktop:/profile")

            # AI Assistant (/ai)
            _goto(page, f"{base_url}/ai")
            expect(
                page.get_by_text("External LLM Provider Not Configured (BLOCKED)")
            ).to_be_visible(timeout=10000)
            expect(page.get_by_role("button", name="+ New Chat")).to_be_visible()
            _assert_no_horizontal_overflow(page, "desktop:/ai")
            routes_verified.append("desktop:/ai")

            # Admin Access Gating (unprovisioned/non-owner blocked) -> Isolated DB2 Owner Setup -> Admin Dashboard
            _goto(page, f"{base_url}/admin")
            expect(
                page.get_by_text(
                    re.compile(
                        r"not the authorized owner|immutable owner identity is configured",
                        re.I,
                    )
                )
            ).to_be_visible(timeout=10000)
            _assert_no_horizontal_overflow(page, "desktop:/admin-denied")

            # Provision Aarav as Owner ONLY inside the isolated tmp_dir DB2
            with env_ctx["app"].app_context():
                admin_db = get_admin_db_session()
                cust_db = get_db_session()
                owner_service.setup_owner_identity(
                    admin_db,
                    cust_db,
                    full_name="Aarav Mehta",
                    dob="1997-08-15",
                    email=primary_email,
                    bootstrap_secret="E2E-Bootstrap-Secret-2026!",
                )

            _goto(page, f"{base_url}/admin")
            expect(page.get_by_text("Owner Setup & Identity Provisioning")).to_be_visible(
                timeout=10000
            )
            # Verify all 8 Admin modules (buttons + sidebar links) are visible & navigable BEFORE Owner activation
            for mod_label in (
                "Owner Activation",
                "Summary",
                "Customer Directory",
                "Transactions",
                "Analytics",
                "Support Tickets",
                "Security Logs",
                "Owner Audit Log",
            ):
                expect(page.get_by_role("button", name=mod_label, exact=True)).to_be_visible()
                expect(page.get_by_role("link", name=mod_label, exact=True)).to_be_visible()

            page.get_by_role("button", name="Customer Directory", exact=True).click()
            page.get_by_role("button", name="Verify Backend Authorization", exact=True).click()
            expect(
                page.get_by_text("Admin access is unavailable until initial Owner provisioning is completed.")
            ).to_be_visible(timeout=10000)
            page.get_by_role("button", name="Owner Activation", exact=True).click()

            page.get_by_role("button", name="Send OTP", exact=True).click()
            admin_otp = _pop_latest_otp(env_ctx, primary_email)
            _fill_pin_boxes(page, "Owner OTP digit", admin_otp)
            page.get_by_role("button", name="Confirm", exact=True).click()
            expect(page.get_by_text("Owner Verification Successful.").first).to_be_visible(timeout=10000)

            page.get_by_placeholder("Enter terminal bootstrap secret").fill(
                "E2E-Bootstrap-Secret-2026!"
            )
            page.get_by_label(
                "I approve controlled one-time Owner provisioning for this active SQLite database."
            ).check()
            page.get_by_role(
                "button", name="Approve Provisioning & Continue to Admin Dashboard"
            ).click()
            expect(page.get_by_text("Mockstra Bank Admin Dashboard")).to_be_visible(timeout=10000)
            expect(page.get_by_text("2 Physical SQLite DBs Verified")).to_be_visible()
            for active_tab, marker in (
                ("Customer Directory", "Aarav Mehta"),
                ("Transactions", "MTX"),
                ("Analytics", "Transaction Periods"),
                ("Support Tickets", "E2E Statement Check"),
                ("Security Logs", "Export Security Logs CSV"),
                ("Owner Audit Log", "owner_provisioned"),
            ):
                page.get_by_role("button", name=active_tab, exact=True).click()
                expect(page.get_by_text(marker).first).to_be_visible(timeout=10000)
                _assert_no_horizontal_overflow(page, f"desktop:/admin:{active_tab}")
            page.get_by_role("link", name="Customer Directory", exact=True).click()
            expect(page).to_have_url(f"{base_url}/admin/customers", timeout=10000)
            expect(page.get_by_text("Aarav Mehta").first).to_be_visible(timeout=10000)
            routes_verified.append("desktop:/admin")

            desktop_ctx.close()

            # ==================================================================
            # 2. MOBILE VIEWPORT (390 x 844)
            # ==================================================================
            mobile_ctx = browser.new_context(viewport={"width": 390, "height": 844})
            _configure_context_routes(mobile_ctx)
            m_page = mobile_ctx.new_page()
            _attach_listeners(m_page)

            _goto(m_page, f"{base_url}/sign-in")
            _assert_no_horizontal_overflow(m_page, "mobile:/sign-in")
            m_page.get_by_label(re.compile(r"^Email")).fill(primary_email)
            m_page.get_by_label(re.compile(r"^Password")).fill(primary_password)
            m_page.get_by_role("button", name="Sign In", exact=True).click()
            expect(m_page).to_have_url(f"{base_url}/dashboard", timeout=15000)
            expect(m_page.get_by_text("Welcome to your Mockstra Bank Dashboard")).to_be_visible()
            _assert_no_horizontal_overflow(m_page, "mobile:/dashboard")
            routes_verified.append("mobile:/dashboard")

            # Verify mobile hamburger drawer opens & closes cleanly
            m_page.get_by_role("button", name="Open navigation menu").click()
            expect(m_page.get_by_role("dialog", name="Mobile navigation")).to_be_visible()
            m_page.get_by_role("button", name="Close navigation drawer").click()

            for mobile_route in (
                "/deposit",
                "/withdraw",
                "/cards",
                "/atm",
                "/transfer",
                "/transactions",
                "/analytics",
                "/profile",
                "/ai",
                "/admin",
                "/admin/customers",
                "/admin/audit",
            ):
                _goto(m_page, f"{base_url}{mobile_route}")
                m_page.wait_for_timeout(350)
                _assert_no_horizontal_overflow(m_page, f"mobile:{mobile_route}")
                _assert_basic_a11y(m_page, f"mobile:{mobile_route}")
                routes_verified.append(f"mobile:{mobile_route}")

            mobile_ctx.close()
            browser.close()

    after_live = {
        str(p): (p.stat().st_size, p.stat().st_mtime_ns) if p.exists() else None
        for p in (live_db1, live_db2)
    }
    assert before_live == after_live, f"Live SQLite files changed unexpectedly! {before_live} != {after_live}"
    assert not page_errors, f"Uncaught browser page errors: {page_errors}"
    assert not server_5xx, f"HTTP 5xx responses observed: {server_5xx}"

    return {
        "status": "passed",
        "routesVerifiedCount": len(routes_verified),
        "routesVerified": routes_verified,
        "pageErrors": page_errors,
        "server5xx": server_5xx,
        "liveDbUntouched": True,
    }


def test_full_e2e_desktop_and_mobile_journeys(tmp_path: pathlib.Path) -> None:
    """Pytest entrypoint verifying full isolated Desktop + Mobile E2E journeys."""
    report = run_browser_e2e_suite(tmp_path)
    assert report["status"] == "passed"
    assert report["liveDbUntouched"] is True


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="mockstra_e2e_") as td:
        summary = run_browser_e2e_suite(pathlib.Path(td))
        print("E2E SUMMARY:", summary)
