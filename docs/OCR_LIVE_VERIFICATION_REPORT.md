# Mockstra Bank — SPEC-46 Real OCR & Document Processing Verification Report

**Date:** 2026-12-25  
**Scope:** Real OCR capability assessment, PaddleOCR isolated worker integration (`backend/scripts/ocr_worker.py`, `backend/app/services/rag_service.py`), live unmocked PNG/JPG/scanned-PDF -> SQLite FTS5 -> Gemini citation verification, and `/api/ai/status` + `.env` handoff recommendations for Agent 5.

---

## 1. Host OCR Capability & Root-Cause Investigation

### 1.1 Host Windows Tesseract Check
- Checked `PATH` (`Get-Command tesseract`), `C:\Program Files\Tesseract-OCR\tesseract.exe`, `%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe`, and `C:\` (depth 3): **no Tesseract binary is installed on the host**.
- Checked `winget`: `System32\winget.exe` is a 0-byte AppX stub returning empty stdout in non-interactive sessions; non-elevated portable Tesseract was not installed (and no UAC/ACL bypasses were attempted).
- `rag_service._resolve_tesseract_binary()` returns `None` on this host.

### 1.2 Isolated `.venv_ocr` PaddleOCR Diagnosis & Fix
The project's isolated OCR environment (`backend\.venv_ocr\Scripts\python.exe`, containing `paddleocr==3.8.0`, `paddlepaddle==3.3.0`, `paddlex==3.8.0`, `pypdfium2==5.16.0`, `pillow==12.1.0`, `opencv-contrib-python==4.10.0.84`) previously failed for two distinct reasons:
1. **Restricted User Cache ACL (`PermissionError`):** Default PaddleX cache under `C:\Users\putth\.paddlex\official_models\UVDoc` is owned by another Windows SID.
   - **Resolution:** Never access `C:\Users\putth\.paddlex`. Instead, `backend/scripts/ocr_worker.py` and `rag_service._build_paddleocr_env()` redirect `PADDLE_PDX_CACHE_HOME` to `%LOCALAPPDATA%\mockstra_paddlex_cache` (`C:\Users\putth\AppData\Local\mockstra_paddlex_cache`) and `HF_HOME` to `%LOCALAPPDATA%\mockstra_hf_cache`, and set `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True`.
   - Additionally, `use_doc_orientation_classify=False`, `use_doc_unwarping=False`, and `use_textline_orientation=False` bypass `UVDoc` and heavy orientation pre-processors.
2. **PaddlePaddle 3.3.0 PIR / oneDNN Failure (`ConvertPirAttribute2RuntimeAttribute` in `onednn_instruction.cc`):**
   - **Resolution:** Set `FLAGS_enable_pir_api=0`, `FLAGS_use_mkldnn=0`, and `PaddleOCR(enable_mkldnn=False, ...)` inside the isolated worker.
3. **CPU Latency & Output Purity:**
   - Default `PP-OCRv6_medium_det`/`PP-OCRv6_medium_rec` took ~78s cold for a single scanned PDF page (with `PP-OCRv6_medium` already cached) and timed out >90s at full `scale=2.0` (`1224x1584`) when `text_det_limit_type=min` prevented downscaling.
   - Switching `ocr_worker.py` default `ocr_version` to `PP-OCRv4` (`PP-OCRv4_mobile_det` + `en_PP-OCRv4_mobile_rec`), constraining `text_det_limit_side_len=960, text_det_limit_type="max"`, rendering PDF pages via `pypdfium2` at adaptive target longest-side `1280px`, and using a persistent JSONL `--serve` worker reduced warm per-document latency from ~40-78s down to **~4.7s–8.3s** for single-page images/PDFs and **~12.1s** for a 2-page scanned PDF.
   - Redirecting Paddle/PaddleX stdout banners to `sys.stderr` during initialization and `predict()` guarantees clean single-line JSON responses on `stdout`.

---

## 2. Implemented Architecture (`SPEC-46`)

### 2.1 `backend/scripts/ocr_worker.py`
- Isolated worker executed exclusively via `backend\.venv_ocr\Scripts\python.exe` (zero dependency pollution in Python 3.14).
- Configures `%LOCALAPPDATA%\mockstra_paddlex_cache`, `%LOCALAPPDATA%\mockstra_hf_cache`, `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True`, `FLAGS_enable_pir_api=0`, `FLAGS_use_mkldnn=0` prior to importing Paddle.
- Modes:
  - `--check`: verifies `paddleocr` and `pypdfium2` imports and cache directories.
  - `--init-check`: verifies model load (`PP-OCRv4` default, overridable via `--ocr-version` or `PADDLEOCR_VERSION`).
  - `--input <path> [--kind image|pdf] [--pages 1,2]`: one-shot CLI JSON extraction.
  - `--serve`: persistent JSONL stdin/stdout worker loop for low-latency repeated OCR requests.
- Image handling applies `ImageOps.exif_transpose()` before RGB->BGR conversion (`_pil_to_bgr_array`).
- PDF handling renders selected 1-indexed pages via `pypdfium2` and returns per-page extracted text and average recognition confidence.

### 2.2 `backend/app/services/rag_service.py`
- Preserves 100% existing Tesseract behavior when `OCR_PROVIDER` is `"local"`, `""`, or `"tesseract"` (keeping `test_host_missing_tesseract_and_ocr_disabled_honest_fallback`, `test_ai_status_unconfigured_guard_and_pdf_png_rag_isolation`, and all mocked-Tesseract tests intact).
- Supports explicit provider selection:
  - `local` / `""` / `tesseract`: Tesseract only (`_resolve_tesseract_binary()` + `pytesseract`).
  - `paddleocr` / `paddle`: Isolated `.venv_ocr` PaddleOCR worker (`_resolve_paddleocr_worker()`).
  - `auto`: Prefers Tesseract primary when installed; automatically falls back to `.venv_ocr` PaddleOCR worker when Tesseract is absent.
  - `disabled` / `off` / `none` / `unconfigured`: Fail-closed disabled (`("", "ocr_disabled")`).
- New helpers exported for route/status consumers:
  - `get_ocr_runtime_status() -> tuple[bool, str]` (e.g. `(True, "paddleocr")`, `(True, "tesseract")`, or `(False, "unavailable")`)
  - `get_active_ocr_engine() -> str`
  - `shutdown_ocr_worker() -> None` (also registered with `atexit`)
- Thread-safe `_PaddleOcrWorkerClient` manages `--serve` lifecycle with bounded timeout (`OCR_TIMEOUT_SECONDS`, default `120s`, clamped `10..300`), background stdout/stderr pipe draining to prevent pipe buffer deadlocks, and automatic cleanup of temporary files (`tempfile.NamedTemporaryFile`).
- `extract_pdf_pages()` extracts embedded digital PDF text layers via `pypdf` first, and runs `pypdfium2` + PaddleOCR **only** on pages lacking an extractable text layer (`scanned_page_nums`), preserving accurate 1-based `page_number` values for FTS5 chunk indexing and citations.

---

## 3. Live End-to-End Verification Results (Isolated Temp SQLite DBs)

Verified via an isolated temporary SQLite run (DB1/DB2 in `tempfile.TemporaryDirectory`, never touching live DB1/DB2) with `OCR_PROVIDER=auto`, `LLM_PROVIDER=gemini` (`gemini-3.1-flash-lite-preview`), and `EMBEDDING_PROVIDER=gemini` (`gemini-embedding-001`):

### 3.1 Runtime Status Matrix (`get_ocr_runtime_status()`)
| `OCR_PROVIDER` | Host Tesseract | `.venv_ocr` Worker | Result `(ocrAvailable, ocrEngine)` |
| --- | --- | --- | --- |
| `local` | Missing (`None`) | Present | `(False, "unavailable")` |
| `disabled` | Missing (`None`) | Present | `(False, "unavailable")` |
| `paddleocr` | Missing (`None`) | Present | `(True, "paddleocr")` |
| `auto` | Missing (`None`) | Present | `(True, "paddleocr")` |

### 3.2 Real Unmocked Document Ingestion, FTS5 Indexing, & Corrupt Rejection
| Test Asset | Type | Latency | Extracted Text / Outcome | DB Page(s) & FTS5 |
| --- | --- | --- | --- | --- |
| `backend/ocr_test/sample.png` | Real PNG | `33.10s` (includes cold worker start + Gemini embed) | `MOCKSTRA BANK` / `OCR TEST` / `Account Number:.` / `1234567890` / `Welcome to Mockstra` / `Bank` | `page_number=1`, `doc_kind=image` |
| `backend/ocr_test/sample_scanned.pdf` | Real Scanned PDF (1 page, `''` text layer) | `8.31s` | `MOCKSTRA BANK` / `OCR TEST` / `Account Number:` / `1234567890` / `Welcome to Mockstra` / `Bank` | `page_number=1`, `doc_kind=pdf` |
| `wire_slip_real.jpg` (generated RGB JPEG) | Real JPG | `4.73s` | `MOCKSTRA WIRE RECEIPT` / `REF: WIRE-JPG-84210` / `AMOUNT: INR 48500` | `page_number=1`, FTS5 hit on `WIRE-JPG-84210` |
| `scanned_escrow_2pages.pdf` (generated 2-page image-only PDF, verified `''` text layer on both pages) | Real 2-Page Scanned PDF | `12.09s` | Page 1: `PAGE ONE ESCROW AUDIT` / `VAULT CODE: ESCROW-P1-ALPHA` / `LIMIT: INR 125000`<br>Page 2: `PAGE TWO FINAL SIGNOFF` / `SIGNOFF CODE: SIGNOFF-P2-OMEGA` / `STATUS: APPROVED` | 2 chunks (`page_number=1` & `page_number=2`), FTS5 hit on `SIGNOFF-P2-OMEGA` returned `pageNumber=2` |
| `corrupt.png` / `corrupt.jpg` / `corrupt.pdf` | Malformed payloads | `<0.1s` | Fail closed with HTTP `400`: `CORRUPT_IMAGE` (PNG/JPG), `CORRUPT_PDF` (PDF) | Rejected pre-ingestion |

*(Note: In an earlier run where page 2 used the label `AUDIT TOKEN: SIGNOFF-P2-OMEGA`, `llm_service.scrub_secret_patterns` automatically redacted `TOKEN: ...` to `TOKEN=[REDACTED]`, confirming secret scrubbing remains active on OCR-extracted text.)*

### 3.3 Live Gemini Citation Q&A (`/api/ai/chat`)
- **`sample_scanned.pdf`:**
  - Reply: `"The account number shown in *sample_scanned.pdf* (Page 1) is 1234567890."`
  - `sourceReferences`: `[{"documentId": 2, "filename": "sample_scanned.pdf", "pageNumber": 1, "sourceType": "rag_document"}]`
- **`wire_slip_real.jpg`:**
  - Reply cited `WIRE-JPG-84210`, `48500`, and `Source: [wire_slip_real.jpg | Page 1]`.
  - `sourceReferences`: `[{"documentId": 3, "filename": "wire_slip_real.jpg", "pageNumber": 1, "sourceType": "rag_document"}]`
- **`scanned_escrow_2pages.pdf`:**
  - Reply: `"The VAULT CODE on page 1 is **ESCROW-P1-ALPHA** (*scanned_escrow_2pages.pdf*, page 1). The SIGNOFF CODE on page 2 is **SIGNOFF-P2-OMEGA** (*scanned_escrow_2pages.pdf*, page 2)."`
  - `sourceReferences`: Both `pageNumber: 1` and `pageNumber: 2` returned for `scanned_escrow_2pages.pdf`.

---

## 4. Automated Test Suite Results & Phase 3–5 Cross-Agent Integration

1. **Agent 3 Scoped Run (Pre-Phase-3 Route Wiring):**
   ```powershell
   C:\Users\putth\AppData\Local\Programs\Python\Python314\python.exe -m pytest backend/tests/test_ai_rag_routes.py backend/tests/test_ai_rag_complete.py backend/tests/test_ocr_voice_search_embeddings.py -v
   ```
   - Result: `17 passed, 1 skipped` in `22.29s` (`test_live_tavily_web_search_and_ai_chat_isolated_db` skipped cleanly when `RUN_LIVE_TAVILY_TEST != 1`).
2. **Coordinator Phase 3 Cross-Agent Integration (Completed):**
   - [backend/app/routes/ai_routes.py](../backend/app/routes/ai_routes.py): updated `route_ai_status()` to call `get_ocr_runtime_status()` directly instead of hardcoding `"tesseract"`.
   - [backend/app/config.py](../backend/app/config.py): exposed `PADDLEOCR_PYTHON`, `PADDLEOCR_VERSION`, and `OCR_TIMEOUT_SECONDS`.
   - [backend/.env](../backend/.env): configured `OCR_PROVIDER=auto` (keeping `.env.example`, `.env.production.example`, and `.env.production` safe at `OCR_PROVIDER=local` and tests isolated at `OCR_PROVIDER="local"` via `tests/conftest.py`).
   - Added regression test `test_ai_status_multi_provider_ocr_and_voice_ssrf_guards` in [backend/tests/test_ocr_voice_search_embeddings.py](../backend/tests/test_ocr_voice_search_embeddings.py).
3. **Phase 4–5 Post-Integration Verification (Completed):**
   - Live integrated `GET /api/ai/status` (using `backend/.env` against isolated temp SQLite): returned `"ocrAvailable": true, "ocrEngine": "paddleocr"`.
   - Live integrated OCR -> RAG -> Gemini Chat on `sample_scanned.pdf`: returned Page 1 citation (`sourceType: "rag_document"`, `pageNumber: 1`) identifying account number `1234567890`.
   - Full backend `pytest backend/tests -v` (`RUN_LIVE_TAVILY_TEST=1`): **`105 passed in 227.22s`** (`0` failed, `0` skipped — including `test_ai_rag_routes.py` `4/4`, `test_ai_rag_complete.py` `6/6`, and `test_ocr_voice_search_embeddings.py` `9/9`).
   - Frontend verification: `npx tsc --noEmit` (`0` errors), `npx vitest run --coverage` (`86/86` across `12` test files, including `5/5` in `ai-rag-ui.test.tsx`), `npx vite build` (`15.39s`).

---

## 5. Production Deployment & Host Notes

- **Host Tesseract Status:** `tesseract.exe` remains absent on this Windows workstation; `OCR_PROVIDER=auto` prefers Tesseract if later installed on a target server and seamlessly runs the verified isolated `.venv_ocr` PaddleOCR worker (`PP-OCRv4`) locally.
- **Cold-Start Timing:** On first live image/PDF OCR upload, the `.venv_ocr` worker takes ~33s to import Paddle/PaddleX and load `PP-OCRv4` models into memory (subsequent uploads complete in ~4.7–12.1s). Ensure reverse-proxy/Gunicorn/Waitress request timeouts accommodate >=60s on initial cold OCR upload, or pre-warm the worker on server startup if desired.
