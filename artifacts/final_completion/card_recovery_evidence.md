# Mockstra Bank — ATM Card Security, Recovery & PIN Policy Evidence

**Overall Project Implementation Status:** `PASS` (All backend & frontend card security, 3-strike lock, recovery, PIN policy, and re-enrollment controls verified)  
**Live Customer Security Status:** `READY FOR CUSTOMER ACTION` (1 live `blocked_pin` card in `mockstra_bank.db` awaits legitimate cardholder OTP or recovery-question verification)

---

## 1. Read-Only Live DB1 State (`backend/instance/mockstra_bank.db`)

Inspected via read-only URI (`file:...?mode=ro`) with ZERO mutations:
- `cards` total: `2` (`active`: `1`, `blocked_pin`: `1`)
- Card PIN hashes (`pin_hash`): `2/2` stored using **`$argon2id$`** (`len=97`), `card_number_hash`: `2/2` `hex_64`
- `customer_recovery_questions`: `6` rows across `2` distinct customers; all `6/6` answer hashes stored using **`$argon2id$`**
- `card_security_attempts`: `20` immutable audit rows preserved

---

## 2. Verified ATM Card Security & Recovery Architecture

1. **Three-Wrong-PIN Card Blocking & 4th-Attempt Rejection:**
   - Entering an incorrect PIN on `/api/atm/verify-pin` increments `consecutive_pin_failures` (`1`, `2`, and on `3` transitions card status to `blocked_pin` and records audit + notification).
   - Any subsequent ATM attempt (including with the original correct PIN) is rejected with `403 CARD_BLOCKED_PIN`.
2. **Unified Dashboard / Cards / ATM Counts (MB-12):**
   - `DashboardPage`, `CardsManagementPage`, and `/api/atm/cards` all synchronize cleanly from backend DB counts: `Activated Cards`, `Deactivated Cards`, `Blocked (PIN)`, and `Total`.
   - `CardRecoveryModal` triggers dashboard + card summary refresh immediately upon successful reactivation.
3. **Selected-Card Isolation & Two-Step Bound Recovery Tokens (`/api/cards/recovery/*`, `/api/cards/reactivate`):**
   - Reactivating one card leaves other blocked/deactivated cards untouched.
   - `POST /api/cards/recovery/verify` issues a short-lived `recoveryToken` bound to exact `customer_id`, `card_id`, and `verificationMethod` (`otp` or `recovery_questions`), and `POST /api/cards/recovery/invalidate` revokes tokens cleanly if the modal closes or switches methods.
4. **Brevo Email OTP & Recovery Questions Verification:**
   - Email OTP recovery (`purpose='card_reactivation'`) enforces 5-min expiry, 60s resend cooldown, 5 attempt limit, single-use (`OTP_REUSED`), and cross-customer isolation.
   - Recovery Questions (`verify_three_recovery_questions`) apply NFKC Unicode normalization, whitespace collapsing, and case folding, while tracking failed-attempt lockouts cleanly.
   - **Verified UI Fallback Enhancement (`frontend/src/pages/Cards/CardRecoveryModal.tsx`):** When recovery-question verification fails, the modal displays clear guidance alongside a one-click **`Use Email OTP`** switcher and **`Re-enroll in Profile Security`** (`/profile?tab=security`) link.
5. **PIN Policy & Recovery Re-Enrollment (`card_service.py::_validate_new_card_pin`, `/api/customer/recovery-questions`):**
   - Reactivation and PIN reset strictly reject PIN reuse (`PIN_REUSE_FORBIDDEN`), weak/repeated/sequential/paired/common 4-digit patterns (`WEAK_CARD_PIN`), and DOB-derived PINs (`DOB_DERIVED_CARD_PIN`) without burning the active recovery token on rejection.
   - Customers can re-enroll 3 recovery questions in Profile Security using `currentPassword` + single-use Email OTP (`recovery_questions_reenrolled`), resetting prior `failed_attempts` with zero plaintext answers logged.

---

## 3. Automated & Visual Verification Results

- `pytest tests/test_atm_cards_recovery.py tests/test_auth_otp_routes.py -v` -> **18/18 PASSED (180.61s)** (10/10 Card Security + 8/8 Auth/OTP)
- `pytest tests/test_remaining_banking_workflows_e2e.py -v` -> **7/7 PASSED** (incl. `test_mb06_blocked_card_pin_recovery_and_replacement_e2e`, `test_mb07_active_card_pin_reset_and_atm_flow_e2e`)
- Frontend Vitest (`src/__tests__/banking-workflows.test.tsx`, `pages-flows.test.tsx`) -> **PASSED** (incl. `MB-06 & MB-07`, `MB-12`, `MB-13`, and `CardRecoveryModal displays Email OTP switch and Profile Security re-enrollment link when recovery answers fail`)
- Isolated Browser Visual Evidence: `final_screenshots/05_isolated_atm_blocked_card_counts.png` & `final_screenshots/06_isolated_card_recovery_modal.png`.

---

## 4. Live Customer Action Required (`READY FOR CUSTOMER ACTION`)

To unblock the live `blocked_pin` card in `mockstra_bank.db` (preserved untouched per policy):
1. Sign in as the cardholder at `http://localhost:5173/sign-in`, open **Cards**, select the `Blocked (PIN)` card, and click **Reactivate Card**.
2. Choose **Email OTP** (sends real 6-digit OTP via Brevo SMTP) or answer your 3 **Recovery Questions** (or click `Use Email OTP` / re-enroll via **Profile -> Security** if answers were forgotten).
3. Enter a new strong non-DOB 4-digit PIN twice and click **Reactivate Card & Set New PIN**.
