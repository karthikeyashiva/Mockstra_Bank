"""Configurable Speech-to-Text (STT) and Text-to-Speech (TTS) integration adapters."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import subprocess
import tempfile
import wave
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from flask import current_app

from app.utils.errors import ApiError

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
WORKER_SCRIPT_PATH = BACKEND_ROOT / "scripts" / "voice_worker.py"

SUPPORTED_STT_PROVIDERS = {"openai", "groq", "gemini", "faster_whisper", "indicconformer"}
SUPPORTED_TTS_PROVIDERS = {"openai", "gemini", "piper"}
_CLOUD_STT_PROVIDERS = {"openai", "groq", "gemini"}
_CLOUD_TTS_PROVIDERS = {"openai", "gemini"}
_TRANSIENT_STATUS_CODES = {429, 502, 503, 504}

ALLOWED_AUDIO_EXTENSIONS = {
    ".webm",
    ".wav",
    ".wave",
    ".mp3",
    ".mpeg",
    ".mpga",
    ".ogg",
    ".oga",
    ".opus",
    ".mp4",
    ".m4a",
    ".aac",
    ".flac",
}

ALLOWED_AUDIO_MIMES = {
    "audio/webm",
    "video/webm",
    "audio/wav",
    "audio/wave",
    "audio/x-wav",
    "audio/vnd.wave",
    "audio/mp3",
    "audio/mpeg",
    "audio/mpga",
    "audio/x-mpeg",
    "audio/ogg",
    "audio/oga",
    "application/ogg",
    "audio/opus",
    "audio/mp4",
    "video/mp4",
    "audio/m4a",
    "audio/x-m4a",
    "audio/aac",
    "audio/x-aac",
    "audio/vnd.dlna.adts",
    "audio/flac",
    "audio/x-flac",
}

_NON_AUDIO_PREFIXES = (
    b"%PDF-",
    b"<!DOCTYPE",
    b"<!doctype",
    b"<html",
    b"<HTML",
    b"<?xml",
    b"<?XML",
    b"<svg",
    b"<SVG",
    b"<script",
    b"<SCRIPT",
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
    b"PK\x03\x04",
    b"MZ",
    b"\x7fELF",
)

_EXT_TO_DEFAULT_MIME = {
    ".webm": "audio/webm",
    ".wav": "audio/wav",
    ".wave": "audio/wav",
    ".mp3": "audio/mpeg",
    ".mpeg": "audio/mpeg",
    ".mpga": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/opus",
    ".mp4": "audio/mp4",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
}

_GEMINI_MIME_ALIASES = {
    "video/webm": "audio/webm",
    "audio/x-wav": "audio/wav",
    "audio/vnd.wave": "audio/wav",
    "audio/wave": "audio/wav",
    "audio/mp3": "audio/mpeg",
    "audio/mpga": "audio/mpeg",
    "audio/x-mpeg": "audio/mpeg",
    "audio/oga": "audio/ogg",
    "application/ogg": "audio/ogg",
    "audio/x-m4a": "audio/mp4",
    "video/mp4": "audio/mp4",
    "audio/x-aac": "audio/aac",
    "audio/vnd.dlna.adts": "audio/aac",
    "audio/x-flac": "audio/flac",
}


def _cfg_setting(cfg: Mapping[str, Any], key: str, default: str = "") -> str:
    """Resolve optional setting from Flask config, falling back to env outside TESTING."""
    val = cfg.get(key)
    if val is not None and str(val).strip():
        return str(val).strip()
    if not bool(cfg.get("TESTING", False)):
        env_val = (os.getenv(key) or "").strip()
        if env_val:
            return env_val
    return default


def _validate_audio_upload(
    raw_bytes: bytes,
    filename: str | None,
    mime_type: str | None,
    max_bytes: int,
) -> tuple[str, str]:
    """Validate audio size, extension, MIME type, and obvious non-audio headers."""
    if not raw_bytes or len(raw_bytes) > max_bytes:
        raise ApiError("INVALID_AUDIO", "Audio recording is empty or exceeds size limit.", 400)

    raw_leaf = Path((filename or "").replace("\\", "/")).name
    clean_name = re.sub(r"[\x00-\x1f\x7f]", "", raw_leaf).strip()[:180] or "recording.webm"
    ext = Path(clean_name).suffix.lower()

    base_mime = (mime_type or "").split(";", 1)[0].strip().lower()

    if ext and ext not in ALLOWED_AUDIO_EXTENSIONS:
        raise ApiError(
            "INVALID_AUDIO",
            "Unsupported audio file extension. Accepted formats: webm, wav, mp3, mpeg, ogg, opus, mp4, m4a, aac, flac.",
            400,
        )

    if base_mime and base_mime != "application/octet-stream" and base_mime not in ALLOWED_AUDIO_MIMES:
        raise ApiError(
            "INVALID_AUDIO",
            "Unsupported audio MIME type. Please upload a valid audio recording.",
            400,
        )

    if not ext and base_mime not in ALLOWED_AUDIO_MIMES:
        raise ApiError(
            "INVALID_AUDIO",
            "Audio recording must include a supported audio extension or MIME type.",
            400,
        )

    stripped_head = raw_bytes.lstrip()
    is_webp_riff = len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP"
    if (
        is_webp_riff
        or raw_bytes.startswith(_NON_AUDIO_PREFIXES)
        or stripped_head.startswith(_NON_AUDIO_PREFIXES)
        or stripped_head.startswith((b'{"', b"[{"))
    ):
        raise ApiError("INVALID_AUDIO", "Uploaded file signature does not match valid audio.", 400)

    resolved_mime = (
        base_mime
        if base_mime in ALLOWED_AUDIO_MIMES
        else _EXT_TO_DEFAULT_MIME.get(ext, "audio/webm")
    )
    return clean_name, resolved_mime


def _resolve_voice_key_from(
    cfg: Mapping[str, Any], provider: str, dedicated_key_var: str
) -> str:
    dedicated = str(cfg.get(dedicated_key_var) or "").strip()
    if dedicated:
        return dedicated
    llm_prov = str(cfg.get("LLM_PROVIDER") or "").strip().lower()
    if provider == llm_prov or (provider == "openai" and llm_prov == "openai_compatible"):
        return str(cfg.get("LLM_API_KEY") or "").strip()
    return ""


def _resolve_voice_key(provider: str, dedicated_key_var: str) -> str:
    return _resolve_voice_key_from(current_app.config, provider, dedicated_key_var)


def _resolve_worker_python(cfg: Mapping[str, Any]) -> Path | None:
    explicit = _cfg_setting(cfg, "VOICE_WORKER_PYTHON")
    candidates = [Path(explicit)] if explicit else []
    candidates.extend(
        [
            BACKEND_ROOT / ".venv_voice" / "Scripts" / "python.exe",
            BACKEND_ROOT / ".venv_voice" / "bin" / "python",
        ]
    )
    for cand in candidates:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def _resolve_whisper_root(cfg: Mapping[str, Any]) -> Path:
    explicit = _cfg_setting(cfg, "VOICE_WHISPER_CACHE_DIR") or _cfg_setting(cfg, "VOICE_WHISPER_ROOT")
    return Path(explicit) if explicit else (BACKEND_ROOT / "models" / "whisper")


def _resolve_whisper_model_name(cfg: Mapping[str, Any]) -> str:
    return _cfg_setting(cfg, "VOICE_WHISPER_MODEL", "base")


def _is_whisper_model_cached(whisper_root: Path, model_name: str) -> bool:
    try:
        if not whisper_root.is_dir():
            return False
        exact = whisper_root / f"models--Systran--faster-whisper-{model_name}"
        if exact.is_dir():
            return True
        return any(whisper_root.glob("models--Systran--faster-whisper-*"))
    except OSError:
        return False


def _resolve_piper_voices_dir(cfg: Mapping[str, Any]) -> Path:
    explicit = _cfg_setting(cfg, "VOICE_PIPER_DIR") or _cfg_setting(cfg, "VOICE_PIPER_VOICES_DIR")
    return Path(explicit) if explicit else (BACKEND_ROOT / "models" / "piper_voices")


def _has_readable_piper_voice(voices_dir: Path) -> bool:
    try:
        if not voices_dir.is_dir():
            return False
        for onnx_file in voices_dir.glob("*.onnx"):
            cfg_file = onnx_file.with_suffix(".onnx.json")
            if onnx_file.is_file() and cfg_file.is_file():
                return True
        return False
    except OSError:
        return False


def _resolve_indicconformer_url(cfg: Mapping[str, Any]) -> str:
    raw = _cfg_setting(cfg, "VOICE_INDICCONFORMER_URL").rstrip("/")
    if not raw:
        return ""
    parsed = urlparse(raw)
    if parsed.scheme != "http" or (parsed.hostname or "").lower() not in {"127.0.0.1", "localhost"}:
        return ""
    return raw


def is_stt_configured(cfg: Mapping[str, Any] | None = None) -> bool:
    """Return True only when the configured STT backend has valid credentials or local runtime."""
    cfg_map = cfg or current_app.config
    provider = str(cfg_map.get("VOICE_STT_PROVIDER") or "").strip().lower()
    if provider in _CLOUD_STT_PROVIDERS:
        return bool(_resolve_voice_key_from(cfg_map, provider, "VOICE_STT_API_KEY"))
    if provider == "faster_whisper":
        return bool(
            WORKER_SCRIPT_PATH.is_file()
            and _resolve_worker_python(cfg_map) is not None
            and _is_whisper_model_cached(
                _resolve_whisper_root(cfg_map), _resolve_whisper_model_name(cfg_map)
            )
        )
    if provider == "indicconformer":
        return bool(_resolve_indicconformer_url(cfg_map))
    return False


def is_tts_configured(cfg: Mapping[str, Any] | None = None) -> bool:
    """Return True only when the configured TTS backend has valid credentials or local runtime."""
    cfg_map = cfg or current_app.config
    provider = str(cfg_map.get("VOICE_TTS_PROVIDER") or "").strip().lower()
    if provider in _CLOUD_TTS_PROVIDERS:
        return bool(_resolve_voice_key_from(cfg_map, provider, "VOICE_TTS_API_KEY"))
    if provider == "piper":
        return bool(
            WORKER_SCRIPT_PATH.is_file()
            and _resolve_worker_python(cfg_map) is not None
            and _has_readable_piper_voice(_resolve_piper_voices_dir(cfg_map))
        )
    return False


def _voice_post_with_retry(
    url: str,
    *,
    headers: dict[str, str],
    timeout: int,
    code_prefix: str,
    label: str,
    json_payload: dict[str, object] | None = None,
    files: dict[str, object] | None = None,
    data: dict[str, object] | None = None,
    raw_data: bytes | None = None,
):
    """Execute bounded voice HTTP POST with 1 transient retry and secret-safe error sanitization."""
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            resp = requests.post(
                url,
                headers=headers,
                json=json_payload,
                files=files,
                data=raw_data if raw_data is not None else data,
                timeout=timeout,
            )
            status_code = getattr(resp, "status_code", 200)
            if status_code in _TRANSIENT_STATUS_CODES and attempt == 0:
                continue
            resp.raise_for_status()
            if isinstance(status_code, int) and status_code >= 400:
                raise requests.HTTPError(response=resp)
            return resp
        except ApiError:
            raise
        except requests.Timeout as exc:
            last_exc = exc
            if attempt == 0:
                continue
            raise ApiError(f"{code_prefix}_TIMEOUT", f"{label} request timed out.", 504) from exc
        except requests.HTTPError as exc:
            status_code = exc.response.status_code if exc.response is not None else None
            if status_code in _TRANSIENT_STATUS_CODES and attempt == 0:
                last_exc = exc
                continue
            detail = f"HTTP {status_code}" if status_code else "upstream HTTP error"
            raise ApiError(f"{code_prefix}_ERROR", f"{label} failed ({detail}).", 502) from exc
        except requests.RequestException as exc:
            last_exc = exc
            if isinstance(exc, requests.ConnectionError) and attempt == 0:
                continue
            raise ApiError(
                f"{code_prefix}_ERROR",
                f"{label} failed ({type(exc).__name__}).",
                502,
            ) from exc
    raise ApiError(
        f"{code_prefix}_ERROR",
        f"{label} failed ({type(last_exc).__name__}).",
        502,
    )


def _transcribe_gemini(
    raw_bytes: bytes,
    resolved_mime: str,
    api_key: str,
    cfg: Mapping[str, Any],
) -> str:
    stt_model = _cfg_setting(cfg, "VOICE_STT_MODEL", "gemini-3.1-flash-lite-preview").removeprefix("models/")
    gemini_mime = _GEMINI_MIME_ALIASES.get(resolved_mime, resolved_mime)
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{stt_model}:generateContent"
    payload: dict[str, object] = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {
                        "text": (
                            "Transcribe the spoken audio accurately in its original language and script "
                            "(use Telugu script for Telugu speech and English for English speech). "
                            "Return ONLY the transcribed text."
                        )
                    },
                    {
                        "inlineData": {
                            "mimeType": gemini_mime,
                            "data": base64.b64encode(raw_bytes).decode("ascii"),
                        }
                    },
                ],
            }
        ]
    }
    resp = _voice_post_with_retry(
        endpoint,
        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
        json_payload=payload,
        timeout=30,
        code_prefix="VOICE_STT",
        label="Speech transcription",
    )
    try:
        body = resp.json()
    except ValueError as exc:
        raise ApiError("VOICE_STT_ERROR", f"Speech transcription failed ({type(exc).__name__}).", 502) from exc

    if not isinstance(body, dict):
        raise ApiError("VOICE_STT_ERROR", "Speech transcription failed (invalid response format).", 502)

    try:
        parts = body["candidates"][0]["content"]["parts"]
        pieces = [
            str(p.get("text") or "")
            for p in parts
            if isinstance(p, dict) and not p.get("thought") and isinstance(p.get("text"), str)
        ]
    except (KeyError, IndexError, TypeError) as exc:
        raise ApiError("VOICE_STT_ERROR", "Speech transcription failed (incomplete response).", 502) from exc

    text = " ".join(piece.strip() for piece in pieces if piece.strip()).strip()
    if not text:
        raise ApiError("STT_EMPTY", "No speech could be transcribed from audio.", 400)
    return text


def _transcribe_faster_whisper(
    raw_bytes: bytes,
    clean_name: str,
    cfg: Mapping[str, Any],
) -> str:
    worker_py = _resolve_worker_python(cfg)
    whisper_root = _resolve_whisper_root(cfg)
    model_name = _resolve_whisper_model_name(cfg)
    if worker_py is None or not WORKER_SCRIPT_PATH.is_file() or not _is_whisper_model_cached(whisper_root, model_name):
        raise ApiError(
            "VOICE_STT_UNCONFIGURED",
            "Local Faster-Whisper STT runtime or cached model is unavailable.",
            503,
        )

    ext = Path(clean_name).suffix.lower() or ".webm"
    with tempfile.TemporaryDirectory(prefix="mockstra_stt_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        in_path = tmp_path / f"audio{ext}"
        meta_path = tmp_path / "meta.json"
        in_path.write_bytes(raw_bytes)
        cmd = [
            str(worker_py),
            str(WORKER_SCRIPT_PATH),
            "--mode",
            "stt",
            "--engine",
            "faster_whisper",
            "--input",
            str(in_path),
            "--meta-out",
            str(meta_path),
            "--model",
            model_name,
            "--whisper-root",
            str(whisper_root),
        ]
        lang_hint = _cfg_setting(cfg, "VOICE_STT_LANGUAGE")
        if lang_hint:
            cmd.extend(["--language", lang_hint])
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45, check=False)
        except subprocess.TimeoutExpired as exc:
            raise ApiError("VOICE_STT_TIMEOUT", "Speech transcription request timed out.", 504) from exc

        if not meta_path.is_file():
            raise ApiError("VOICE_STT_ERROR", f"Speech transcription failed (exit {proc.returncode}).", 502)
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ApiError("VOICE_STT_ERROR", "Speech transcription failed (invalid worker metadata).", 502) from exc

        if proc.returncode != 0 or not meta.get("ok"):
            raise ApiError("VOICE_STT_ERROR", "Local speech transcription failed.", 502)

        text = str(meta.get("text") or "").strip()
        if not text:
            raise ApiError("STT_EMPTY", "No speech could be transcribed from audio.", 400)
        return text


def _transcribe_indicconformer(
    raw_bytes: bytes,
    clean_name: str,
    resolved_mime: str,
    cfg: Mapping[str, Any],
) -> str:
    worker_url = _resolve_indicconformer_url(cfg)
    if not worker_url:
        raise ApiError(
            "VOICE_STT_UNCONFIGURED",
            "IndicConformer STT worker URL is not configured (set VOICE_INDICCONFORMER_URL).",
            503,
        )
    ext = Path(clean_name).suffix.lower() or ".wav"
    resp = _voice_post_with_retry(
        f"{worker_url}/transcribe",
        headers={"Content-Type": resolved_mime, "X-Audio-Ext": ext},
        raw_data=raw_bytes,
        timeout=30,
        code_prefix="VOICE_STT",
        label="Speech transcription",
    )
    try:
        body = resp.json()
    except ValueError as exc:
        raise ApiError("VOICE_STT_ERROR", f"Speech transcription failed ({type(exc).__name__}).", 502) from exc
    if not isinstance(body, dict) or not body.get("ok"):
        raise ApiError("VOICE_STT_ERROR", "Speech transcription failed (worker error).", 502)
    text = str(body.get("text") or "").strip()
    if not text:
        raise ApiError("STT_EMPTY", "No speech could be transcribed from audio.", 400)
    return text


def transcribe_audio_upload(raw_bytes: bytes, filename: str | None, mime_type: str | None) -> str:
    """Transcribe customer microphone audio using configured backend STT provider."""
    cfg = current_app.config
    configured_max = int(cfg.get("MAX_UPLOAD_BYTES", 10 * 1024 * 1024))
    max_bytes = min(configured_max, 25 * 1024 * 1024)
    clean_name, resolved_mime = _validate_audio_upload(raw_bytes, filename, mime_type, max_bytes)

    provider = (cfg.get("VOICE_STT_PROVIDER") or "").strip().lower()
    if provider not in SUPPORTED_STT_PROVIDERS:
        raise ApiError(
            "VOICE_STT_UNCONFIGURED",
            "Speech-to-text service is not configured. Configure VOICE_STT_PROVIDER in backend/.env.",
            503,
        )

    if provider == "faster_whisper":
        return _transcribe_faster_whisper(raw_bytes, clean_name, cfg)
    if provider == "indicconformer":
        return _transcribe_indicconformer(raw_bytes, clean_name, resolved_mime, cfg)

    api_key = _resolve_voice_key(provider, "VOICE_STT_API_KEY")
    if not api_key:
        raise ApiError(
            "VOICE_STT_UNCONFIGURED",
            "Speech-to-text service is not configured. Configure VOICE_STT_PROVIDER and API key in backend/.env.",
            503,
        )

    if provider == "gemini":
        return _transcribe_gemini(raw_bytes, resolved_mime, api_key, cfg)

    endpoint = (
        "https://api.groq.com/openai/v1/audio/transcriptions"
        if provider == "groq"
        else "https://api.openai.com/v1/audio/transcriptions"
    )
    model = "whisper-large-v3-turbo" if provider == "groq" else "whisper-1"

    try:
        resp = _voice_post_with_retry(
            endpoint,
            headers={"Authorization": f"Bearer {api_key}"},
            files={"file": (clean_name, raw_bytes, resolved_mime)},
            data={"model": model},
            timeout=30,
            code_prefix="VOICE_STT",
            label="Speech transcription",
        )
        body = resp.json()
        if not isinstance(body, dict):
            raise ApiError(
                "VOICE_STT_ERROR",
                "Speech transcription failed (invalid response format).",
                502,
            )
        text = str(body.get("text") or "").strip()
        if not text:
            raise ApiError("STT_EMPTY", "No speech could be transcribed from audio.", 400)
        return text
    except ApiError:
        raise
    except ValueError as exc:
        raise ApiError("VOICE_STT_ERROR", f"Speech transcription failed ({type(exc).__name__}).", 502) from exc


def _wav_duration_seconds(wav_bytes: bytes, fallback_text: str) -> int:
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate() or 24000
        return max(1, min(180, int(round(frames / float(rate)))))
    except Exception:
        return max(1, min(180, len(fallback_text.split()) // 2))


def _pcm_l16_to_wav(pcm_bytes: bytes, mime_type: str) -> bytes:
    rate = 24000
    for segment in mime_type.split(";"):
        seg = segment.strip().lower()
        if seg.startswith("rate="):
            try:
                parsed = int(seg.split("=", 1)[1])
                if 8000 <= parsed <= 96000:
                    rate = parsed
            except ValueError:
                pass
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def _resolve_tts_timeout(default_seconds: int = 25) -> int:
    """Resolve bounded TTS HTTP timeout from config so slow TTS never hangs chat replies."""
    raw = current_app.config.get("VOICE_TTS_TIMEOUT_SECONDS")
    if raw is None or str(raw).strip() == "":
        return default_seconds
    try:
        return max(2, min(45, int(raw)))
    except (TypeError, ValueError):
        return default_seconds


def _synthesize_gemini_tts(
    clean_text: str, api_key: str, cfg: Mapping[str, Any]
) -> tuple[bytes, str, int]:
    tts_model = _cfg_setting(cfg, "VOICE_TTS_MODEL", "gemini-3.8-flash-lite-tts").removeprefix("models/")
    voice_name = _cfg_setting(cfg, "VOICE_TTS_VOICE", "Kore")
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{tts_model}:generateContent"
    payload: dict[str, object] = {
        "contents": [{"role": "user", "parts": [{"text": clean_text[:2000]}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}}
            },
        },
    }
    resp = _voice_post_with_retry(
        endpoint,
        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
        json_payload=payload,
        timeout=_resolve_tts_timeout(25),
        code_prefix="VOICE_TTS",
        label="Text-to-speech synthesis",
    )
    try:
        body = resp.json()
    except ValueError as exc:
        raise ApiError("VOICE_TTS_ERROR", "Configured TTS provider returned invalid JSON payload.", 502) from exc

    inline_blob: dict[str, Any] | None = None
    try:
        parts = body["candidates"][0]["content"]["parts"]
        for part in parts:
            if isinstance(part, dict):
                cand = part.get("inlineData") or part.get("inline_data")
                if isinstance(cand, dict) and cand.get("data"):
                    inline_blob = cand
                    break
    except (KeyError, IndexError, TypeError):
        inline_blob = None

    if not inline_blob:
        raise ApiError("VOICE_TTS_ERROR", "Configured TTS provider returned empty audio.", 502)

    try:
        raw_audio = base64.b64decode(str(inline_blob["data"]), validate=True)
    except Exception as exc:
        raise ApiError("VOICE_TTS_ERROR", "Configured TTS provider returned invalid audio payload.", 502) from exc

    if not raw_audio:
        raise ApiError("VOICE_TTS_ERROR", "Configured TTS provider returned empty audio.", 502)

    head = raw_audio.lstrip()[:32].lower()
    if head.startswith((b"{", b"[", b"<html", b"<!doctype", b"<?xml", b"<svg")):
        raise ApiError("VOICE_TTS_ERROR", "Configured TTS provider returned invalid audio payload.", 502)

    mime_raw = str(inline_blob.get("mimeType") or inline_blob.get("mime_type") or "").strip()
    mime_base = mime_raw.split(";", 1)[0].strip().lower()

    if len(raw_audio) >= 12 and raw_audio[:4] == b"RIFF" and raw_audio[8:12] == b"WAVE":
        return raw_audio, "audio/wav", _wav_duration_seconds(raw_audio, clean_text)

    if "l16" in mime_raw.lower() or mime_base == "audio/pcm":
        wav_bytes = _pcm_l16_to_wav(raw_audio, mime_raw)
        return wav_bytes, "audio/wav", _wav_duration_seconds(wav_bytes, clean_text)

    if mime_base.startswith("audio/"):
        est_sec = max(1, min(180, len(clean_text.split()) // 2))
        return raw_audio, mime_base, est_sec

    raise ApiError("VOICE_TTS_ERROR", "Configured TTS provider returned non-audio content type.", 502)


def _synthesize_piper_tts(clean_text: str, cfg: Mapping[str, Any]) -> tuple[bytes, str, int]:
    worker_py = _resolve_worker_python(cfg)
    voices_dir = _resolve_piper_voices_dir(cfg)
    if worker_py is None or not WORKER_SCRIPT_PATH.is_file() or not _has_readable_piper_voice(voices_dir):
        raise ApiError("VOICE_TTS_ERROR", "Local Piper TTS voice runtime is unavailable.", 502)

    with tempfile.TemporaryDirectory(prefix="mockstra_tts_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        txt_path = tmp_path / "input.txt"
        wav_path = tmp_path / "output.wav"
        meta_path = tmp_path / "meta.json"
        txt_path.write_text(clean_text[:2000], encoding="utf-8")

        cmd = [
            str(worker_py),
            str(WORKER_SCRIPT_PATH),
            "--mode",
            "tts",
            "--engine",
            "piper",
            "--text-file",
            str(txt_path),
            "--output",
            str(wav_path),
            "--meta-out",
            str(meta_path),
            "--voices-dir",
            str(voices_dir),
        ]
        voice_en = _cfg_setting(cfg, "VOICE_PIPER_EN_MODEL")
        voice_te = _cfg_setting(cfg, "VOICE_PIPER_TE_MODEL")
        if voice_en:
            cmd.extend(["--voice-en", voice_en])
        if voice_te:
            cmd.extend(["--voice-te", voice_te])

        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45, check=False)
        except subprocess.TimeoutExpired as exc:
            raise ApiError("VOICE_TTS_TIMEOUT", "Text-to-speech synthesis request timed out.", 504) from exc

        if proc.returncode != 0 or not wav_path.is_file() or not meta_path.is_file():
            raise ApiError("VOICE_TTS_ERROR", "Local Piper text-to-speech synthesis failed.", 502)

        wav_bytes = wav_path.read_bytes()
        if not wav_bytes or wav_bytes[:4] != b"RIFF":
            raise ApiError("VOICE_TTS_ERROR", "Local Piper text-to-speech returned invalid WAV.", 502)

        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except ValueError:
            meta = {}
        dur_sec = int(meta.get("durationSec") or _wav_duration_seconds(wav_bytes, clean_text))
        return wav_bytes, "audio/wav", max(1, min(180, dur_sec))


def synthesize_tts_optional(text_content: str) -> tuple[bytes, str, int] | None:
    """Synthesize assistant audio via configured TTS provider; returns None if unconfigured."""
    cfg = current_app.config
    provider = (cfg.get("VOICE_TTS_PROVIDER") or "").strip().lower()
    if provider not in SUPPORTED_TTS_PROVIDERS:
        return None

    clean_text = (text_content or "").strip()
    if not clean_text:
        return None

    if provider == "piper":
        if not is_tts_configured(cfg):
            return None
        return _synthesize_piper_tts(clean_text, cfg)

    api_key = _resolve_voice_key(provider, "VOICE_TTS_API_KEY")
    if not api_key:
        return None

    if provider == "gemini":
        return _synthesize_gemini_tts(clean_text, api_key, cfg)

    resp = _voice_post_with_retry(
        "https://api.openai.com/v1/audio/speech",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json_payload={
            "model": "gpt-4o-mini-tts",
            "voice": "alloy",
            "input": clean_text[:2000],
            "response_format": "mp3",
        },
        timeout=_resolve_tts_timeout(25),
        code_prefix="VOICE_TTS",
        label="Text-to-speech synthesis",
    )
    resp_headers = getattr(resp, "headers", None)
    if isinstance(resp_headers, Mapping):
        content_type = next(
            (str(v) for k, v in resp_headers.items() if str(k).lower() == "content-type"),
            "",
        ).split(";", 1)[0].strip().lower()
        if content_type and (
            content_type.startswith("text/")
            or content_type in {"application/json", "application/problem+json", "application/xml"}
        ):
            raise ApiError("VOICE_TTS_ERROR", "Configured TTS provider returned non-audio content type.", 502)

    raw_content = getattr(resp, "content", None)
    if not isinstance(raw_content, (bytes, bytearray)) or not raw_content:
        raise ApiError("VOICE_TTS_ERROR", "Configured TTS provider returned empty audio.", 502)

    audio_bytes = bytes(raw_content)
    head = audio_bytes.lstrip()[:32].lower()
    if head.startswith((b"{", b"[", b"<html", b"<!doctype", b"<?xml", b"<svg")):
        raise ApiError("VOICE_TTS_ERROR", "Configured TTS provider returned invalid audio payload.", 502)

    est_sec = max(1, min(180, len(clean_text.split()) // 2))
    return audio_bytes, "audio/mpeg", est_sec
