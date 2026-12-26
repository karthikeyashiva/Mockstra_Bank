# Mockstra Bank — OCR, Speech (STT/TTS), & Live Web Search Setup Guide

This guide covers configuring optional external and local binary integrations in `backend/.env`.  
**Security Rule:** Never commit `backend/.env`, real API keys, or credentials to Git, logs, or documentation.

---

## 1. Capability Discovery (`GET /api/ai/status`)

Mockstra Bank exposes live runtime readiness (with zero secrets) via `GET /api/ai/status`:

| Integration | Status Fields | `backend/.env` Variables |
| --- | --- | --- |
| **Document/Image OCR** | `ocrAvailable`, `ocrEngine` | `OCR_PROVIDER`, `TESSERACT_CMD` |
| **Speech-to-Text (STT)** | `sttConfigured` | `VOICE_STT_PROVIDER`, `VOICE_STT_API_KEY` |
| **Text-to-Speech (TTS)** | `ttsConfigured` | `VOICE_TTS_PROVIDER`, `VOICE_TTS_API_KEY` |
| **Live Web Search** | `webSearchConfigured` | `WEB_SEARCH_PROVIDER`, `WEB_SEARCH_API_KEY` |

Unconfigured capabilities fail closed honestly (`503` on explicit endpoints or `None` for optional TTS) rather than returning simulated outputs.

---

## 2. Document & Image OCR (Tesseract on Windows)

### Where OCR Runs vs. KYC Binary Uploads
- **AI Assistant RAG Uploads (`POST /api/ai/upload`):** Supports `.pdf`, `.jpg`/`.jpeg`/`.png`/`.webp`, and `.txt`/`.md`.
  - Searchable digital PDFs extract their embedded text layer via `pypdf`.
  - Image uploads and PDF pages lacking a text layer (embedded raster images in scanned PDFs) run `pytesseract` OCR when Tesseract is installed (`ocrAvailable: true`).
  - When Tesseract is absent (`ocrAvailable: false`), digital PDFs and `.txt`/`.md` uploads continue indexing normally into SQLite FTS5 while image/scanned-PDF uploads store an explicit unavailable notice instead of crashing.
- **KYC & Customer Profile Uploads (`POST /api/customer/documents`, `POST /api/auth/registration-media`):** Validate magic bytes, Pillow image decoding, and `pypdf` parsing, then store raw lossless binary BLOBs in `customer_documents` / `registration_sessions` without OCR or RAG indexing.

### Installing Tesseract OCR on Windows
1. Download the official Windows installer from **UB-Mannheim Tesseract at GitHub**:
   - `https://github.com/UB-Mannheim/tesseract/wiki`
2. Run the installer (recommended default install path: `C:\Program Files\Tesseract-OCR\`). Select English (`eng`) and any additional language packs you need.
3. Configure `backend/.env`:
   ```env
   OCR_PROVIDER=local
   TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe
   ```
   - Leave `TESSERACT_CMD` blank only if `tesseract.exe` is already on `PATH` or installed in one of the auto-detected Windows paths checked by `rag_service._resolve_tesseract_binary()`:
     - `PATH` (`tesseract`)
     - `C:\Program Files\Tesseract-OCR\tesseract.exe`
     - `C:\Program Files (x86)\Tesseract-OCR\tesseract.exe`
     - `%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe`
     - `%LOCALAPPDATA%\Tesseract-OCR\tesseract.exe`
     - `C:\ProgramData\chocolatey\bin\tesseract.exe`
     - `C:\tools\tesseract\tesseract.exe`
     - `%USERPROFILE%\scoop\apps\tesseract\current\tesseract.exe`
     - `%USERPROFILE%\scoop\shims\tesseract.exe`
   - If you install via **MSYS2** (`C:\msys64\mingw64\bin\tesseract.exe` or `C:\msys64\ucrt64\bin\tesseract.exe`) or another custom directory, set `TESSERACT_CMD` explicitly to that `.exe` path.
4. Restart the Flask API server and verify:
   - In PowerShell: `& "C:\Program Files\Tesseract-OCR\tesseract.exe" --version`
   - Via API (`GET /api/ai/status` while authenticated): confirm `"ocrAvailable": true` and `"ocrEngine": "tesseract"`.

To disable local OCR intentionally while keeping digital PDF/text RAG active, set `OCR_PROVIDER=disabled`.

---

## 3. Speech-to-Text (STT — `POST /api/ai/transcribe`)

`voice_service.py` supports **OpenAI Whisper** (`whisper-1`) and **Groq Whisper** (`whisper-large-v3-turbo`).

### Configuration (`backend/.env`)
```env
# Option A: OpenAI STT
VOICE_STT_PROVIDER=openai
VOICE_STT_API_KEY=<your_openai_api_key>

# Option B: Groq STT
# VOICE_STT_PROVIDER=groq
# VOICE_STT_API_KEY=<your_groq_api_key>
```
- If `VOICE_STT_API_KEY` is blank and `VOICE_STT_PROVIDER` matches `LLM_PROVIDER` (or `openai` with `LLM_PROVIDER=openai_compatible`), Mockstra Bank reuses `LLM_API_KEY`.
- **Validation & Safety:** Rejects empty files, payloads exceeding `MAX_UPLOAD_BYTES` (default 10 MB, max 25 MB), unsupported extensions/MIMEs, and spoofed non-audio signatures (`%PDF-`, HTML/XML/SVG, PNG/JPEG/GIF/WebP, ZIP/EXE/ELF, JSON). Retries once on transient HTTP `429`/`502`/`503`/`504`, `Timeout`, or `ConnectionError`, and strips upstream error internals so API keys are never exposed.

---

## 4. Text-to-Speech (TTS — `GET /api/ai/messages/<id>/audio`)

`voice_service.py` supports **OpenAI TTS** (`gpt-4o-mini-tts`, voice `alloy`, MP3 output).

### Configuration (`backend/.env`)
```env
VOICE_TTS_PROVIDER=openai
VOICE_TTS_API_KEY=<your_openai_api_key>
```
- If `VOICE_TTS_API_KEY` is blank and `LLM_PROVIDER` is `openai` or `openai_compatible`, `LLM_API_KEY` is reused.
- When `requestAudioResponse` is checked in the AI Assistant UI, the generated `audio/mpeg` BLOB is stored per message in SQLite and streamed from `/api/ai/messages/<id>/audio` (tenant-scoped, `Cache-Control: private, no-store`).
- **Validation & Safety:** Rejects empty responses and non-audio `200 OK` payloads (JSON/HTML/XML/SVG) with `502 VOICE_TTS_ERROR`. On the frontend (`AiAssistantPage.tsx`), `<audio controls preload="metadata" crossOrigin="use-credentials">` ensures session cookies work across dev/prod origins and displays an inline fallback notice if an audio stream fails to load.

---

## 5. Live Web Search (`web_search_service.py`)

Mockstra Bank supports **Tavily** and **Serper** for grounded live web citations when **Web Search** is toggled on in the AI Assistant composer (`useWebSearch: true`).

### Configuration (`backend/.env`)
```env
# Option A: Tavily
WEB_SEARCH_PROVIDER=tavily
WEB_SEARCH_API_KEY=<your_tavily_api_key>

# Option B: Serper
# WEB_SEARCH_PROVIDER=serper
# WEB_SEARCH_API_KEY=<your_serper_api_key>
```
- **Security & Citation Rules:**
  - Queries are whitespace-normalized and capped at 400 characters.
  - Only strictly valid `http://` and `https://` URLs without embedded credentials are accepted (`javascript:`, `data:`, `file:`, `ftp:` are filtered out on the backend and double-checked on the frontend).
  - HTTP `429` rate limits map cleanly to `429 WEB_SEARCH_RATE_LIMITED` after 1 transient retry; upstream failures map to `502 WEB_SEARCH_ERROR` without leaking API keys or raw response payloads.
  - In the UI (`AiAssistantPage.tsx`), `web_search` citations render as clickable external links (`target="_blank" rel="noopener noreferrer"`) with a globe icon and visible domain name.
