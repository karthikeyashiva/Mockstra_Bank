# Mockstra Bank — Telugu/English STT & Real TTS Live Verification Report (SPEC-47 & SPEC-48)

## 1. Executive Summary

All three available voice execution tiers were audited, benchmarked, integrated into [backend/app/services/voice_service.py](file:///C:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/services/voice_service.py) and [backend/scripts/voice_worker.py](file:///C:/Users/putth/Desktop/MOCKSTAR_BANK/backend/scripts/voice_worker.py), and verified end-to-end against isolated temporary SQLite Flask applications (zero writes to live DB1/DB2, zero secrets logged):

1. **Authorized Gemini Cloud Audio (`LLM_API_KEY` already configured in `backend/.env`):**
   - **Best default for bilingual English + Telugu + code-mixed banking conversations.**
   - **STT (`gemini-3.1-flash-lite-preview`):** Native browser format support (`.wav`, `.webm`, `.ogg`, `.mp3`), `0.95s–4.62s` typical latency (up to `17.10s` observed on one cold request), accurate English and **native Telugu script**.
   - **TTS (`gemini-3.8-flash-lite-tts`):** Returns directly playable `audio/wav` (`RIFF`, `24000 Hz` mono 16-bit PCM) in `2.87s–3.08s` for both English and Telugu (`gemini-2.5-flash-preview-tts` `audio/L16` PCM is also cleanly wrapped into standard RIFF WAV).
2. **Windows Local Voice Venv (`backend/.venv_voice`):**
   - **Faster-Whisper STT (`faster-whisper==1.2.1`, CPU `int8`, `backend/models/whisper/`):** Accurate offline **English** STT across `.wav`, `.webm`, `.ogg`, `.mp3` via PyAV (`av==18.1.1`) without external `ffmpeg.exe` (`base` model: `2.59s` load + `4.87s` inference). **Not suitable for Telugu script** (`base` outputs Romanized transliteration; `small` outputs Devanagari/Tamil).
   - **Piper TTS (`piper-tts==1.9.2`, `backend/models/piper_voices/`):** Fresh readable `rhasspy/piper-voices` models downloaded cleanly into `backend/models/piper_voices/` (never touching ACL-restricted `backend/models/piper/*.onnx*`). Auto-selects `en_US-lessac-medium.onnx` for English and `te_IN-maya-medium.onnx` for Telugu script (`22050 Hz` WAV, `1.12s–7.16s` synthesis).
3. **WSL Ubuntu Local Telugu STT (`/home/putth/telugu-voice/.venv` + `/usr/bin/ffmpeg`):**
   - **AI4Bharat IndicConformer (`indicconformer_stt_te_hybrid_rnnt_large.nemo`, `523,192,320` bytes):** Verified **without OOM** on `3.8 GiB` WSL RAM + `1.0 GiB` swap (`1,823.5 MB` RSS, `1,878.5 MB` `MemAvailable`) after applying an in-memory NumPy 2.0 `np.sctypes` compatibility shim (`numpy 2.2.6` + `nemo_toolkit 1.23.0rc0`).
   - Cold load takes `92.40s–98.39s` on i3-5005U CPU, making per-request CLI spawning impractical; running `voice_worker.py --mode serve-indicconformer` as a loopback-only HTTP worker (`127.0.0.1:8765`) reduces `/api/ai/transcribe` latency to **`0.85s–3.26s`** with genuine Telugu script output.

---

## 2. Runtime Audit & Empirical Benchmarks

### 2.1 WSL Ubuntu IndicConformer (`ai4bharat/indicconformer_stt_te_hybrid_ctc_rnnt_large`)

- **Environment:** WSL2 Ubuntu, Intel Core i3-5005U @ 2.00 GHz (4 logical CPUs), `3.8 GiB` RAM + `1.0 GiB` swap, `950 GiB` free disk, `/usr/bin/ffmpeg`, `torch 2.14.1+cpu`, `nemo_toolkit 1.23.0rc0`, `numpy 2.2.6`.
- **Weights:** `/home/putth/telugu-voice/models/indicconformer_te/indicconformer_stt_te_hybrid_rnnt_large.nemo` (`523,192,320` bytes).
- **Compatibility Finding:** Initial `model.transcribe()` failed with `AttributeError: np.sctypes was removed in the NumPy 2.0 release`. Fixed in-memory inside `voice_worker.py` (`_ensure_numpy_sctypes_compat()`) before importing NeMo/transcribing without modifying site-packages.

| Test Case | Mode / Decoder | Cold Load | Inference | Peak / Active RSS | Output |
|---|---|---:|---:|---:|---|
| `telugu_test.wav` (16kHz mono) | Direct CTC | `92.40s` | `2.47s` | `1,783.9 MB` | `'మిక్స్స్త బంగ్ కు స్వాగతం'` |
| `telugu_test.wav` (16kHz mono) | Direct RNNT | (warm) | `1.61s` | `1,787.0 MB` | `'మిక్స్త బంగ్ కు స్వాగతం'` |
| `test_te_IN-maya-medium.wav` (16kHz mono) | Direct CTC | (warm) | `1.02s` | `1,788.0 MB` | `'నమస్కారం మీ మాక్స్ట్రా బ్యాంక్ ఖాతా బ్యాలెన్స్ పన్నెండు వేల ఐదు వందల రూపాయలు'` |
| `test_te_IN-maya-medium.wav` (16kHz mono) | Direct RNNT | (warm) | `4.68s` | `1,788.0 MB` | `'నమస్కారం మీ మాక్స్ట్రా బ్యాంక్ ఖాతా బ్యాలెన్స్ పన్నెండు వేల ఐదు వందల రూపాయలు'` |
| Flask `/api/ai/transcribe` (`telugu_test.wav`) | Loopback Server (CTC) | `98.39s` | `3.26s` | — | `'మిక్స్స్త బంగ్ కు స్వాగతం'` |
| Flask `/api/ai/transcribe` (`sample_te.webm`) | Loopback Server (CTC) | (warm) | `0.85s` | — | `'మిక్స్స్త బంక్్ కు స్వాగతం'` |

### 2.2 Windows `.venv_voice`: Faster-Whisper & Piper TTS

#### Faster-Whisper (`faster-whisper==1.2.1`, CPU `int8`, `backend/models/whisper/`)

| Model | Audio Input | Lang Setting | Load | Inference | Detected Lang | Observed Output |
|---|---|---|---:|---:|---|---|
| `base` | `english_test.wav` | `en` | `2.59s` | `4.87s` | `en (1.00)` | `'Welcome to MarksterBank.'` |
| `base` | `sample_en.webm` / `.ogg` / `.mp3` | `en` | — | — | `en` | `'Welcome to MarksterBank.'` (all 3 formats via PyAV) |
| `base` | `telugu_test.wav` | `te` | `2.59s` | `4.24s` | `te (1.00)` | `'Namaskaram, mixtobanku,savagatam!'` (Romanized, not Telugu script) |
| `base` | `telugu_test.wav` | auto | `2.59s` | `6.43s` | `hi (0.92)` | `'Namaskaram, Mixed Bank, Kuswagatam'` |
| `small` | `english_test.wav` | `en` | `16.03s` | `24.60s` | `en (1.00)` | `'Welcome to Moxtrabank'` |
| `small` | `telugu_test.wav` | `te` | `16.03s` | `19.86s` | `te (1.00)` | `'नमस्कोरं मिक्स्त्तबांक। स्वागतं'` (Devanagari script) |
| `small` | `telugu_test.wav` | auto | `16.03s` | `55.80s` | `ta (0.45)` | `'நம்மஸ்க்கு ஆரம் மிக்ஸ்த்துப் பங்க்குச் வாகத்தம்'` (Tamil script) |

#### Piper TTS (`piper-tts==1.9.2`, `backend/models/piper_voices/`)

Downloaded fresh open weights from `rhasspy/piper-voices` into writable `backend/models/piper_voices/`:

| Voice ONNX | Size (bytes) | Load | Synth | Duration (`22050 Hz` WAV) | Roundtrip Gemini STT Verification |
|---|---:|---:|---:|---:|---|
| `en_US-lessac-medium.onnx` | `63,201,294` | `3.72s` | `7.16s` | `4.66s` (`205,356` B) | `'Hello, your Moxter bank savings balance is 12,500 rupees.'` |
| `te_IN-maya-medium.onnx` | `63,221,984` | `1.80s` | `1.17s` | `6.46s` (`284,716` B) | `'నమస్కారం మీ మాక్స్ ట్రా బ్యాంక్ ఖాతా బ్యాలెన్స్ 12,500 రూపాయలు.'` |
| `te_IN-venkatesh-medium.onnx` | `63,516,050` | `2.85s` | `1.12s` | `5.38s` (`237,100` B) | `'నమస్కారం మీ మార్క్ స్ట్రా బ్యాంక్ ఖాతా బ్యాలెన్స్ 12500 రూపాయలు.'` |
| `te_IN-padmavathi-medium.onnx` | `63,516,050` | `2.28s` | `1.13s` | `6.50s` (`286,764` B) | `'నమస్కారం, మీ మార్క్స్ ట్రాబ్యాంగ్ ఖాతా బ్యాలెన్స్ 12,500 రూపాయలు.'` |
| `te_IN-google-medium.onnx` | `76,829,619` | `2.45s` | `1.21s` | `5.55s` (`244,780` B) | `'నమస్కారం, మీ మత్ చడాం ఖాతాదాలన్ ₹12,500.'` |

*(Selected `te_IN-maya-medium.onnx` as primary Telugu Piper voice because roundtrip intelligibility outperformed `te_IN-google-medium.onnx`, with `te_IN-venkatesh-medium.onnx`, `te_IN-padmavathi-medium.onnx`, and `te_IN-google-medium.onnx` available as fallbacks.)*

### 2.3 Authorized Gemini Cloud Audio (`LLM_API_KEY` in `backend/.env`)

- **STT (`gemini-3.1-flash-lite-preview`):**
  - Direct WAV probes: EN `1.49s` (`'Welcome to Markster Bank.'`), TE `1.80s` (`'నమస్కారం మిక్స్టా బ్యాంక్‌కు స్వాగతం.'`).
  - Browser container probes: `.webm`, `.ogg`, and `.mp3` all transcribed cleanly in both English and Telugu script.
- **TTS (`gemini-3.8-flash-lite-tts` primary, `gemini-2.5-flash-preview-tts` PCM fallback):**
  - `gemini-3.8-flash-lite-tts`: EN `3.08s` (`audio/wav`, `230,000` bytes, `24000 Hz`, `4.63s`); TE `2.87s` (`audio/wav`, `269,840` bytes, `24000 Hz`, `5.46s`).
  - `gemini-2.5-flash-preview-tts`: returns `audio/L16;codec=pcm;rate=24000` which `_pcm_l16_to_wav()` wraps into standard `44-byte` RIFF WAV (`238,650` bytes EN / `290,490` bytes TE).

---

## 3. Implemented Architecture & Owned File Changes

1. **[backend/app/services/voice_service.py](file:///C:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/services/voice_service.py)**
   - Extended `SUPPORTED_STT_PROVIDERS` to `{"openai", "groq", "gemini", "faster_whisper", "indicconformer"}` and `SUPPORTED_TTS_PROVIDERS` to `{"openai", "gemini", "piper"}`.
   - Added `is_stt_configured(cfg=None)` and `is_tts_configured(cfg=None)` for accurate capability reporting without false positives.
   - Implemented Gemini STT (`gemini-3.1-flash-lite-preview` via `x-goog-api-key` header only, MIME alias normalization) and Gemini TTS (`gemini-3.8-flash-lite-tts` WAV + `audio/L16` PCM-to-WAV wrapping + exact duration calculation).
   - Implemented local worker bridges for `faster_whisper`, `piper`, and loopback-validated `indicconformer` HTTP (`127.0.0.1` / `localhost` only to prevent SSRF), preserving `503 VOICE_STT_UNCONFIGURED`, `502`/`504` error mapping, transient retries, and secret-free error messages.
2. **[backend/scripts/voice_worker.py](file:///C:/Users/putth/Desktop/MOCKSTAR_BANK/backend/scripts/voice_worker.py)**
   - Isolated CLI/server bridge executing Faster-Whisper STT (`--mode stt --engine faster_whisper`), Piper TTS with Telugu Unicode auto-routing (`--mode tts --engine piper`), and WSL IndicConformer CLI/loopback HTTP server (`--mode serve-indicconformer`).
   - Uses `--meta-out` JSON files and temporary directories so third-party library stdout/logs never corrupt response payloads.
3. **[frontend/src/hooks/useVoiceIO.ts](file:///C:/Users/putth/Desktop/MOCKSTAR_BANK/frontend/src/hooks/useVoiceIO.ts)**
   - Added `MediaRecorder.isTypeSupported` mime negotiation (`audio/webm;codecs=opus`, `audio/webm`, `audio/ogg;codecs=opus`, `audio/mp4`), dynamic filename extension matching (`voice-query.webm` / `.ogg` / `.m4a` / `.wav` / `.mp3`), and `recorder.onerror` cleanup so tracks never leak on capture errors.
4. **[frontend/src/pages/AI/AiAssistantPage.tsx](file:///C:/Users/putth/Desktop/MOCKSTAR_BANK/frontend/src/pages/AI/AiAssistantPage.tsx)**
   - Inspected and confirmed clean `<audio controls preload="metadata" crossOrigin="use-credentials" src={resolveApiUrl(msg.audioUrl)}>` playback (supports WAV & MP3), `requestAudioResponse` checkbox gating via `status?.ttsConfigured`, mic recording error banner + dismiss action, and `sttConfigured` gating. No UI changes required.

---

## 4. End-to-End Flask Verification (Isolated Temp SQLite DBs)

All E2E HTTP probes ran against temporary `TemporaryDirectory` SQLite DB1+DB2 instances:

- **Unconfigured fail-closed check:** `POST /api/ai/transcribe` returned `503 VOICE_STT_UNCONFIGURED`; `is_stt_configured()` and `is_tts_configured()` returned `False`.
- **Suite A — Gemini STT + Gemini TTS (`/api/ai/transcribe`, `/api/ai/chat`, `/api/ai/messages/<id>/audio`):**
  - `EN_WAV` (`4.62s`): `'Welcome to Markstar Bank.'`
  - `EN_WEBM` (`17.10s`): `'Welcome to Moxter Bank.'`
  - `TE_WAV` (`2.94s`): `'నమస్కారం మిక్స్‌డ్ బ్యాంక్‌కు స్వాగతం.'`
  - `TE_WEBM` (`0.95s`): `'నమస్కారం మిక్స్టా బ్యాంక్ కు స్వాగతం.'`
  - Chat + TTS EN (`3.76s` total): `200`, `audio/wav`, `406,160` bytes (`24000 Hz`, `8.3s`), second-tenant `GET /api/ai/messages/<id>/audio` -> `404`.
  - Chat + TTS TE (`4.87s` total): `200`, `audio/wav`, `163,760` bytes (`24000 Hz`, `3.25s`), reply `'మీ మాక్‌స్ట్రా బ్యాంక్ ఖాతా ప్రస్తుతం యాక్టివ్‌గా ఉంది.'`, second-tenant -> `404`.
- **Suite B — Local Faster-Whisper STT + Piper TTS:**
  - `EN_WAV` (`18.44s`): `'Welcome to MarksterBank.'`
  - `EN_WEBM` (`15.70s`): `'Welcome to MarksterBank.'`
  - Chat + Piper EN (`9.39s` total): `200`, `audio/wav`, `376,876` bytes (`22050 Hz`, `8.54s`), second-tenant -> `404`.
  - Chat + Piper TE (`8.16s` total): `200`, `audio/wav`, `199,212` bytes (`22050 Hz`, `4.52s`), reply `'మీ ఖాతాలో ప్రస్తుత బ్యాలెన్స్ ₹0.00 గా ఉంది.'`, second-tenant -> `404`.

### Phase 3–5 Post-Integration & Post-`voice_worker.py` Re-Verification (Completed)

1. **Coordinator Integration (`ai_routes.py`, `config.py`, `.env*`, Tests):**
   - [backend/app/routes/ai_routes.py](../backend/app/routes/ai_routes.py): wired `is_stt_configured(cfg)` and `is_tts_configured(cfg)` directly into `route_ai_status()`.
   - [backend/app/config.py](../backend/app/config.py): exposed `VOICE_STT_MODEL`, `VOICE_TTS_MODEL`, `VOICE_TTS_VOICE`, `VOICE_WORKER_PYTHON`, `VOICE_WHISPER_MODEL`, `VOICE_WHISPER_CACHE_DIR`, `VOICE_PIPER_DIR`, and `VOICE_INDICCONFORMER_URL`.
   - [backend/.env](../backend/.env): configured active bilingual profile (`VOICE_STT_PROVIDER=gemini`, `VOICE_STT_MODEL=gemini-3.1-flash-lite-preview`, `VOICE_TTS_PROVIDER=gemini`, `VOICE_TTS_MODEL=gemini-3.8-flash-lite-tts`, `VOICE_TTS_VOICE=Kore`), and synced non-secret templates to `.env.example`, `.env.production.example`, and `.env.production`.
   - Added `test_ai_status_multi_provider_ocr_and_voice_ssrf_guards` in [backend/tests/test_ocr_voice_search_embeddings.py](../backend/tests/test_ocr_voice_search_embeddings.py) covering `/api/ai/status` voice reporting and loopback SSRF guards.
2. **Post-Edit Live Verification (`backend/.venv_voice` + Gemini + Isolated Flask):**
   - Live `/api/ai/status` (using `backend/.env`): `"sttConfigured": true, "ttsConfigured": true`.
   - Live Gemini STT: EN (`'Welcome to Maxter Bank.'`), TE (`'నమస్కారం మిక్స్టా బ్యాంక్ కు స్వాగతం.'`).
   - Live Gemini TTS + IDOR: `POST /api/ai/chat` + `GET /api/ai/messages/<id>/audio` -> `200`, `audio/wav`, `398,000` bytes (`dur=8s`), `Cache-Control: private, no-store`; second-tenant `GET` -> `404`.
   - **Post-edit `voice_worker.py` (`_run_piper_tts` guard + Faster-Whisper) re-run:**
     - Local Faster-Whisper EN STT -> `{'transcript': 'Welcome to MarksterBank.'}`
     - Local Piper EN TTS -> `200`, `audio/wav`, `60,972` bytes
     - Local Piper TE TTS -> `200`, `audio/wav`, `118,828` bytes (`text: నమస్కారం, మాక్స్‌ట్రా బ్యాంక్.`)
3. **Phase 5 Full Automated Suites:**
   - Full Backend Pytest (`RUN_LIVE_TAVILY_TEST=1`): `C:\Users\putth\AppData\Local\Programs\Python\Python314\python.exe -m pytest backend/tests -v` -> **`105 passed in 227.22s`** (`0` failed, `0` skipped — including `test_ocr_voice_search_embeddings.py` `9/9` and `test_ai_rag_complete.py` `6/6`).
   - Frontend: `npx tsc --noEmit` (`0` errors), `npx vitest run --coverage` (`86/86` across `12` test files including `ai-rag-ui.test.tsx` `5/5`), `npx vite build` (`15.39s`).

---

## 5. Active Configuration Summary (`backend/.env`)

- **Active Default Profile (Bilingual EN + Telugu STT & WAV TTS, reusing existing `LLM_API_KEY`):**
  ```dotenv
  VOICE_STT_PROVIDER=gemini
  VOICE_STT_MODEL=gemini-3.1-flash-lite-preview
  VOICE_TTS_PROVIDER=gemini
  VOICE_TTS_MODEL=gemini-3.8-flash-lite-tts
  VOICE_TTS_VOICE=Kore
  ```
- **Optional Local-Only Profile (EN STT via Faster-Whisper + EN/TE WAV TTS via Piper; optional WSL IndicConformer for local Telugu STT):**
  ```dotenv
  VOICE_STT_PROVIDER=faster_whisper
  VOICE_WHISPER_MODEL=base
  VOICE_TTS_PROVIDER=piper
  ```
