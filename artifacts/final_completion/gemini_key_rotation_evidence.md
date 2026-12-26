# Mockstra Bank — Gemini API Key Security Audit & Rotation Readiness Evidence

**Project Status:** `PASS` (Secret hygiene clean; zero leaked credentials in code/docs/frontend; rotation workflow tested)  
**External Google AI Studio Status:** `READY FOR EXTERNAL CONFIGURATION` (Owner must issue replacement key in Google AI Studio, update local `backend/.env`, and revoke the previous key)

---

## 1. Environment & Secret Separation Audit (Safe Metadata Only)

Audited on `2026-12-26` (no API keys, passwords, OTPs, or secrets read into logs or artifacts):

- **`backend/.env` (Local Dev — gitignored):**
  - `FLASK_ENV='development'`, `ALLOW_DEV_SEED='false'`
  - `LLM_PROVIDER='gemini'`, `LLM_MODEL='gemini-3.1-flash-lite-preview'`, `LLM_API_KEY`: configured (`len=53`)
  - `EMBEDDING_PROVIDER='gemini'`, `EMBEDDING_MODEL='gemini-embedding-001'`, `EMBEDDING_API_KEY`: configured (`len=53`)
  - `WEB_SEARCH_PROVIDER='tavily'`, `WEB_SEARCH_API_KEY`: configured (`len=54`)
  - `VOICE_STT_PROVIDER='gemini'`, `VOICE_STT_MODEL='gemini-3.1-flash-lite-preview'`
  - `VOICE_TTS_PROVIDER='gemini'`, `VOICE_TTS_MODEL='gemini-3.8-flash-lite-tts'`, `VOICE_TTS_VOICE='Kore'`
  - `OWNER_ENCRYPTION_KEY`: configured (`len=64`, separate from Flask `SECRET_KEY`, untouched)
- **`backend/.env.production` (Local Production Template):**
  - `FLASK_ENV='production'`, `LLM_PROVIDER='unconfigured'`, `LLM_API_KEY=''` (`len=0`, unconfigured), `EMBEDDING_API_KEY=''` (`len=0`), `WEB_SEARCH_API_KEY=''` (`len=0`), `SECRET_KEY` and `OWNER_ENCRYPTION_KEY` remain `CHANGE_TO_*` placeholders.
- **`.gitignore`:** Explicitly ignores `.env`, `.env.*`, `backend/.env`, `backend/.env.production`, `frontend/.env`, and `backend/instance/*.db*`.

---

## 2. Repository-Wide Secret Pattern Hygiene Scan

Scanned `187` files across:
- `frontend/src` (107 files)
- `frontend/dist` (45 files)
- `deploy` (7 files)
- `docs` (25 files)
- `backend/.env.example`, `backend/.env.production.example`, `backend/.env.production`

Patterns checked: `AIza...` (Google API key), `AQ.Ab...`, `tvly-...` (Tavily), `xkeysib-...` (Brevo), `sk-...` (OpenAI), `gsk_...` (Groq).  
**Result:** **`0` matches (`secret_hits=0`)**.

In addition, `app/services/rag_service.py`, `app/services/llm_service.py`, `app/services/knowledge_base_service.py`, and error envelopes sanitize outgoing errors so upstream provider HTTP failures never leak `LLM_API_KEY` or `EMBEDDING_API_KEY` to UI/logs.

---

## 3. Automated Key Rotation & Fail-Closed Test Evidence

Executed in `backend/tests/test_production_config_and_wsgi.py::test_secret_hygiene_scan_and_gemini_key_rotation_readiness` (**PASSED**):
1. Scans repository templates (`frontend/src`, `deploy`, `docs`, `.env*example`, `.gitignore`) for accidental secret literals -> `0` found.
2. Tests blank `LLM_API_KEY` -> `/api/ai/status?verify=true` returns `llmConfigured: false, llmVerified: false`, and `/api/ai/chat` fails closed with HTTP `503` (`AI_CREDENTIALS_MISSING`).
3. Tests revoked/invalid key (provider HTTP `401`) -> `/api/ai/status?verify=true&refresh=true` reports `llmConfigured: true, llmVerified: false` immediately after cache clear.
4. Tests rotated replacement key (provider HTTP `200`) -> `/api/ai/status?verify=true&refresh=true` immediately returns `llmVerified: true` and never reflects any key substring in JSON responses.

---

## 4. Exact External Rotation Steps for Project Owner (`READY FOR EXTERNAL CONFIGURATION`)

Because creating and revoking Google AI Studio credentials requires authenticated Google account access outside Mockstra Bank:
1. Open Google AI Studio -> API Keys, generate a **new Gemini API key** scoped solely to this application.
2. Open local `backend/.env` and replace `LLM_API_KEY` and `EMBEDDING_API_KEY` with the new key (do NOT modify `OWNER_ENCRYPTION_KEY`, `SQLITE_CUSTOMER_DB_PATH`, or `SQLITE_ADMIN_DB_PATH`).
3. Restart the Flask backend (`127.0.0.1:5000`) and click **Verify Provider Health** in `/ai` (or check `GET /api/ai/status?verify=true&refresh=true`) to confirm `llmVerified: true`.
4. Return to Google AI Studio and **revoke / delete the old Gemini API key** once the new key verifies `200`.
