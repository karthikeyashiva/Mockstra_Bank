"""SQLite FTS5 + Python cosine-similarity RAG pipeline scoped strictly per customer & KB."""

from __future__ import annotations

import atexit
from collections import deque
import hashlib
import io
import json
import math
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
import requests
from datetime import datetime, timedelta, timezone

from flask import current_app
from pypdf import PdfReader
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.ai import AiConversation, AiDocument, AiDocumentChunk, RagSyncJob
from app.models.base import utc_now_iso
from app.security.file_validation import sanitize_filename, validate_image_upload, validate_pdf_upload
from app.security.hashing import sha256_bytes
from app.services.audit_service import record_audit_log
from app.utils.errors import ApiError

ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov"}
_NON_VIDEO_PREFIXES = (
    b"%PDF-",
    b"<!DOCTYPE",
    b"<!doctype",
    b"<html",
    b"<HTML",
    b"<?xml",
    b"<?XML",
    b"<svg",
    b"<SVG",
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
    b"PK\x03\x04",
    b"MZ",
    b"\x7fELF",
)
_MOV_ATOM_MARKERS = (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot")


def validate_video_upload(
    raw_bytes: bytes,
    filename: str | None,
    max_bytes: int,
) -> tuple[str, str, int, str]:
    """Validate an uploaded MP4, WebM, or MOV video strictly via size, extension, and magic bytes."""
    if not raw_bytes:
        raise ApiError("EMPTY_FILE", "Uploaded video file is empty.", 400)
    if len(raw_bytes) > max_bytes:
        raise ApiError(
            "FILE_TOO_LARGE",
            f"Video exceeds configured storage limit of {max_bytes // (1024 * 1024)} MB.",
            413,
        )

    clean_name = sanitize_filename(filename, "video.mp4")
    ext = Path(clean_name).suffix.lower()
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise ApiError(
            "UNSUPPORTED_FILE_TYPE",
            "Only MP4, WebM, and MOV video files are supported.",
            400,
        )

    stripped_head = raw_bytes.lstrip()
    is_webp = len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP"
    if (
        is_webp
        or raw_bytes.startswith(_NON_VIDEO_PREFIXES)
        or stripped_head.startswith(_NON_VIDEO_PREFIXES)
        or stripped_head.startswith((b'{"', b"[{"))
    ):
        raise ApiError(
            "INVALID_FILE_SIGNATURE",
            "Uploaded file signature does not match a valid MP4, WebM, or MOV video.",
            400,
        )

    if ext == ".webm":
        if len(raw_bytes) < 4 or raw_bytes[:4] != b"\x1a\x45\xdf\xa3":
            raise ApiError(
                "INVALID_FILE_SIGNATURE",
                "Uploaded file does not have a valid WebM EBML header.",
                400,
            )
        canonical_mime = "video/webm"
    elif ext == ".mp4":
        if len(raw_bytes) < 12 or raw_bytes[4:8] != b"ftyp":
            raise ApiError(
                "INVALID_FILE_SIGNATURE",
                "Uploaded file does not have a valid MP4 ftyp header.",
                400,
            )
        canonical_mime = "video/mp4"
    else:
        if len(raw_bytes) < 8 or raw_bytes[4:8] not in _MOV_ATOM_MARKERS:
            raise ApiError(
                "INVALID_FILE_SIGNATURE",
                "Uploaded file does not have a valid QuickTime MOV header.",
                400,
            )
        canonical_mime = "video/quicktime"

    return clean_name, canonical_mime, len(raw_bytes), sha256_bytes(raw_bytes)

try:
    import pytesseract  # type: ignore
    from PIL import Image
except Exception:
    pytesseract = None
    Image = None  # type: ignore


def clean_extracted_text(raw_text: str) -> str:
    cleaned = re.sub(r"\r\n?", "\n", raw_text or "")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _resolve_tesseract_binary() -> str | None:
    """Locate configured or system Tesseract OCR executable without guessing."""
    try:
        cfg_cmd = str(current_app.config.get("TESSERACT_CMD") or "").strip()
    except RuntimeError:
        cfg_cmd = str(os.environ.get("TESSERACT_CMD") or "").strip()

    if cfg_cmd:
        cfg_path = Path(cfg_cmd)
        if cfg_path.is_file():
            return str(cfg_path)
        which_cfg = shutil.which(cfg_cmd)
        if which_cfg and Path(which_cfg).is_file():
            return str(Path(which_cfg))

    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    candidates: list[str | None] = [
        shutil.which("tesseract"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        str(Path(local_app_data) / "Programs" / "Tesseract-OCR" / "tesseract.exe") if local_app_data else None,
        str(Path(local_app_data) / "Tesseract-OCR" / "tesseract.exe") if local_app_data else None,
        r"C:\ProgramData\chocolatey\bin\tesseract.exe",
        r"C:\tools\tesseract\tesseract.exe",
        r"C:\msys64\mingw64\bin\tesseract.exe",
        r"C:\msys64\ucrt64\bin\tesseract.exe",
        str(Path.home() / "scoop" / "apps" / "tesseract" / "current" / "tesseract.exe"),
        str(Path.home() / "scoop" / "shims" / "tesseract.exe"),
    ]
    if os.name == "nt":
        try:
            import winreg  # type: ignore

            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                for subkey in (r"SOFTWARE\Tesseract-OCR", r"SOFTWARE\WOW6432Node\Tesseract-OCR"):
                    try:
                        with winreg.OpenKey(hive, subkey) as reg_key:
                            reg_path, _ = winreg.QueryValueEx(reg_key, "Path")
                            if reg_path:
                                reg_str = str(reg_path).strip()
                                exe_candidate = Path(reg_str) if reg_str.lower().endswith(".exe") else Path(reg_str) / "tesseract.exe"
                                candidates.append(str(exe_candidate))
                    except OSError:
                        pass
        except Exception:
            pass
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate))
    return None


BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
_SUPPORTED_OCR_PROVIDERS = {"", "local", "tesseract", "paddleocr", "paddle", "auto"}
_DISABLED_OCR_PROVIDERS = {"disabled", "off", "none", "unconfigured"}


def _get_ocr_provider() -> str:
    try:
        return str(current_app.config.get("OCR_PROVIDER") or "local").strip().lower()
    except RuntimeError:
        return str(os.environ.get("OCR_PROVIDER") or "local").strip().lower()


def _resolve_paddleocr_worker() -> tuple[str, str] | None:
    """Locate the isolated PaddleOCR venv Python executable and worker script."""
    try:
        cfg_py = str(current_app.config.get("PADDLEOCR_PYTHON") or "").strip()
    except RuntimeError:
        cfg_py = str(os.environ.get("PADDLEOCR_PYTHON") or "").strip()

    worker_script = BACKEND_ROOT / "scripts" / "ocr_worker.py"
    if not worker_script.is_file():
        return None

    candidates: list[Path] = []
    if cfg_py:
        cfg_path = Path(cfg_py)
        if cfg_path.is_file():
            candidates.append(cfg_path)
        else:
            which_py = shutil.which(cfg_py)
            if which_py:
                candidates.append(Path(which_py))

    candidates.extend(
        [
            BACKEND_ROOT / ".venv_ocr" / "Scripts" / "python.exe",
            BACKEND_ROOT / ".venv_ocr" / "bin" / "python",
        ]
    )
    for py_path in candidates:
        if py_path.is_file():
            return str(py_path), str(worker_script)
    return None


def _build_paddleocr_env() -> dict[str, str]:
    env = os.environ.copy()
    local_app_data = (
        env.get("LOCALAPPDATA")
        or env.get("TEMP")
        or str(Path.home() / "AppData" / "Local")
    )
    env.setdefault("PADDLE_PDX_CACHE_HOME", str(Path(local_app_data) / "mockstra_paddlex_cache"))
    env.setdefault("HF_HOME", str(Path(local_app_data) / "mockstra_hf_cache"))
    env.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    env.setdefault("FLAGS_enable_pir_api", "0")
    env.setdefault("FLAGS_use_mkldnn", "0")
    try:
        ocr_ver = str(current_app.config.get("PADDLEOCR_VERSION") or "").strip()
    except RuntimeError:
        ocr_ver = str(os.environ.get("PADDLEOCR_VERSION") or "").strip()
    if ocr_ver:
        env["PADDLEOCR_VERSION"] = ocr_ver
    return env


def _resolve_ocr_timeout_seconds(default_seconds: int = 120) -> int:
    try:
        raw = current_app.config.get("OCR_TIMEOUT_SECONDS")
    except RuntimeError:
        raw = os.environ.get("OCR_TIMEOUT_SECONDS")
    if raw is None or str(raw).strip() == "":
        return default_seconds
    try:
        return max(10, min(300, int(raw)))
    except (TypeError, ValueError):
        return default_seconds


class _PaddleOcrWorkerClient:
    """Thread-safe reusable JSONL worker client for isolated .venv_ocr PaddleOCR."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._key: tuple[str, str] | None = None
        self._stdout_queue: queue.Queue[str | None] = queue.Queue()
        self._stderr_tail: deque[str] = deque(maxlen=40)

    def _stop_unlocked(self) -> None:
        proc = self._proc
        self._proc = None
        self._key = None
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                proc.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                proc.stdin.flush()
                proc.stdin.close()
                proc.wait(timeout=2.0)
        except Exception:
            pass
        try:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=2.0)
        except Exception:
            pass
        try:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=1.0)
        except Exception:
            pass

    def shutdown(self) -> None:
        with self._lock:
            self._stop_unlocked()

    def _drain_stdout(self, proc: subprocess.Popen[str], out_q: queue.Queue[str | None]) -> None:
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                out_q.put(line)
        except Exception:
            pass
        finally:
            out_q.put(None)

    def _drain_stderr(self, proc: subprocess.Popen[str], tail: deque[str]) -> None:
        try:
            assert proc.stderr is not None
            for line in proc.stderr:
                cleaned = line.strip()
                if cleaned:
                    tail.append(cleaned)
        except Exception:
            pass

    def _ensure_started_unlocked(self, python_exe: str, worker_script: str, timeout_sec: int) -> bool:
        key = (python_exe, worker_script)
        if self._proc is not None and self._proc.poll() is None and self._key == key:
            return True
        self._stop_unlocked()
        self._stdout_queue = queue.Queue()
        self._stderr_tail = deque(maxlen=40)
        proc = subprocess.Popen(
            [python_exe, "-u", worker_script, "--serve"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=_build_paddleocr_env(),
        )
        self._proc = proc
        self._key = key
        threading.Thread(
            target=self._drain_stdout, args=(proc, self._stdout_queue), daemon=True
        ).start()
        threading.Thread(
            target=self._drain_stderr, args=(proc, self._stderr_tail), daemon=True
        ).start()

        deadline = time.monotonic() + float(timeout_sec)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._stop_unlocked()
                return False
            try:
                line = self._stdout_queue.get(timeout=remaining)
            except queue.Empty:
                self._stop_unlocked()
                return False
            if line is None:
                self._stop_unlocked()
                return False
            text_line = line.strip()
            if not text_line.startswith("{"):
                continue
            try:
                ready_msg = json.loads(text_line)
            except ValueError:
                continue
            if ready_msg.get("ok") and ready_msg.get("ready"):
                return True
            self._stop_unlocked()
            return False

    def run_request(
        self,
        python_exe: str,
        worker_script: str,
        payload: dict[str, Any],
        timeout_sec: int,
    ) -> dict[str, Any] | None:
        with self._lock:
            if not self._ensure_started_unlocked(python_exe, worker_script, timeout_sec):
                return None
            assert self._proc is not None and self._proc.stdin is not None
            try:
                self._proc.stdin.write(json.dumps(payload) + "\n")
                self._proc.stdin.flush()
            except Exception:
                self._stop_unlocked()
                return None

            deadline = time.monotonic() + float(timeout_sec)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._stop_unlocked()
                    return None
                try:
                    line = self._stdout_queue.get(timeout=remaining)
                except queue.Empty:
                    self._stop_unlocked()
                    return None
                if line is None:
                    self._stop_unlocked()
                    return None
                text_line = line.strip()
                if not text_line.startswith("{"):
                    continue
                try:
                    parsed = json.loads(text_line)
                except ValueError:
                    continue
                if isinstance(parsed, dict):
                    return parsed
                return None


_PADDLE_OCR_CLIENT = _PaddleOcrWorkerClient()
atexit.register(_PADDLE_OCR_CLIENT.shutdown)


def shutdown_ocr_worker() -> None:
    """Terminate the reusable PaddleOCR background worker process if running."""
    _PADDLE_OCR_CLIENT.shutdown()


def _invoke_paddleocr_worker(
    *,
    kind: str,
    raw_bytes: bytes,
    suffix: str,
    pages: list[int] | None = None,
    timeout_sec: int | None = None,
) -> dict[str, Any] | None:
    resolved = _resolve_paddleocr_worker()
    if resolved is None:
        return None
    python_exe, worker_script = resolved
    safe_suffix = suffix if suffix.startswith(".") else f".{suffix}"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix="mockstra_ocr_", suffix=safe_suffix, delete=False
        ) as tmp_file:
            tmp_file.write(raw_bytes)
            tmp_path = Path(tmp_file.name)

        req_payload: dict[str, Any] = {"kind": kind, "path": str(tmp_path)}
        if pages is not None:
            req_payload["pages"] = pages
        effective_timeout = (
            max(10, int(timeout_sec))
            if timeout_sec is not None
            else _resolve_ocr_timeout_seconds(120)
        )
        return _PADDLE_OCR_CLIENT.run_request(
            python_exe,
            worker_script,
            req_payload,
            timeout_sec=effective_timeout,
        )
    except Exception:
        return None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def get_ocr_runtime_status() -> tuple[bool, str]:
    """Return ``(ocr_available, active_engine)`` accurately without false positives."""
    ocr_prov = _get_ocr_provider()
    if ocr_prov in _DISABLED_OCR_PROVIDERS or ocr_prov not in _SUPPORTED_OCR_PROVIDERS:
        return False, "unavailable"

    tess_ready = bool(pytesseract is not None and Image is not None and _resolve_tesseract_binary())
    if ocr_prov in {"", "local", "tesseract"}:
        return (True, "tesseract") if tess_ready else (False, "unavailable")

    paddle_ready = _resolve_paddleocr_worker() is not None
    if ocr_prov in {"paddleocr", "paddle"}:
        return (True, "paddleocr") if paddle_ready else (False, "unavailable")

    # auto: prefer Tesseract primary, fall back to verified isolated PaddleOCR worker
    if tess_ready:
        return True, "tesseract"
    if paddle_ready:
        return True, "paddleocr"
    return False, "unavailable"


def get_active_ocr_engine() -> str:
    """Return the active OCR engine name ('tesseract', 'paddleocr', or 'unavailable')."""
    return get_ocr_runtime_status()[1]


def _is_ocr_runtime_ready() -> bool:
    return get_ocr_runtime_status()[0]


def _extract_image_tesseract(raw_bytes: bytes) -> tuple[str, str]:
    if pytesseract is None or Image is None:
        return "", "pytesseract_missing"
    tess_bin = _resolve_tesseract_binary()
    if not tess_bin:
        return "", "tesseract_binary_missing"
    try:
        pytesseract.pytesseract.tesseract_cmd = tess_bin
        with Image.open(io.BytesIO(raw_bytes)) as img:
            txt = clean_extracted_text(pytesseract.image_to_string(img) or "")
            return txt, ("extracted" if txt else "no_text_detected")
    except Exception:
        return "", "ocr_failed"


def _extract_image_paddleocr(raw_bytes: bytes) -> tuple[str, str]:
    if _resolve_paddleocr_worker() is None:
        return "", "paddleocr_worker_missing"
    if Image is None:
        return "", "pillow_missing"
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            fmt = (img.format or "PNG").upper()
        suffix_map = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
        suffix = suffix_map.get(fmt, ".png")
    except Exception:
        return "", "ocr_failed"

    resp = _invoke_paddleocr_worker(
        kind="image",
        raw_bytes=raw_bytes,
        suffix=suffix,
        timeout_sec=min(_resolve_ocr_timeout_seconds(45), 45),
    )
    if not resp or not resp.get("ok"):
        return "", "ocr_failed"
    pages = resp.get("pages")
    if isinstance(pages, list) and pages:
        txt = clean_extracted_text(str(pages[0].get("text") or ""))
        return txt, ("extracted" if txt else "no_text_detected")
    return "", "no_text_detected"


def _extract_pdf_pages_paddleocr(
    raw_bytes: bytes, page_numbers: list[int]
) -> dict[int, str]:
    if not page_numbers:
        return {}
    resp = _invoke_paddleocr_worker(
        kind="pdf", raw_bytes=raw_bytes, suffix=".pdf", pages=page_numbers
    )
    if not resp or not resp.get("ok"):
        return {}
    extracted: dict[int, str] = {}
    for entry in resp.get("pages") or []:
        if not isinstance(entry, dict):
            continue
        pnum = entry.get("page")
        txt = clean_extracted_text(str(entry.get("text") or ""))
        if isinstance(pnum, int) and txt:
            extracted[pnum] = txt
    return extracted


def extract_image_ocr_text(raw_bytes: bytes) -> tuple[str, str]:
    """Run image OCR via the configured engine, returning ``(extracted_text, ocr_status)``."""
    ocr_prov = _get_ocr_provider()
    if ocr_prov in _DISABLED_OCR_PROVIDERS:
        return "", "ocr_disabled"
    if ocr_prov not in _SUPPORTED_OCR_PROVIDERS:
        return "", "ocr_provider_unsupported"

    if ocr_prov in {"", "local", "tesseract"}:
        return _extract_image_tesseract(raw_bytes)
    if ocr_prov in {"paddleocr", "paddle"}:
        return _extract_image_paddleocr(raw_bytes)

    # auto: Tesseract primary, PaddleOCR worker fallback
    if pytesseract is not None and Image is not None and _resolve_tesseract_binary():
        return _extract_image_tesseract(raw_bytes)
    if _resolve_paddleocr_worker() is not None:
        return _extract_image_paddleocr(raw_bytes)
    return "", "ocr_engine_missing"


def extract_pdf_pages(raw_bytes: bytes) -> list[tuple[int, str]]:
    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise ApiError("CORRUPT_PDF", "Uploaded PDF could not be parsed safely.", 400) from exc
    if reader.is_encrypted:
        raise ApiError("ENCRYPTED_PDF", "Encrypted or password-protected PDFs are not supported.", 400)

    digital_pages: list[tuple[int, str]] = []
    for idx, page in enumerate(reader.pages, start=1):
        try:
            txt = clean_extracted_text(page.extract_text() or "")
        except Exception as exc:
            raise ApiError("CORRUPT_PDF", f"PDF text layer on page {idx} could not be parsed safely.", 400) from exc
        digital_pages.append((idx, txt))

    ocr_ready, ocr_engine = get_ocr_runtime_status()
    if not ocr_ready:
        return [(idx, txt) for idx, txt in digital_pages if txt]

    if ocr_engine == "paddleocr":
        scanned_page_nums = [idx for idx, txt in digital_pages if not txt]
        ocr_by_page = (
            _extract_pdf_pages_paddleocr(raw_bytes, scanned_page_nums)
            if scanned_page_nums
            else {}
        )
        pages: list[tuple[int, str]] = []
        for idx, txt in digital_pages:
            resolved_txt = txt or ocr_by_page.get(idx, "")
            if resolved_txt:
                pages.append((idx, resolved_txt))
        return pages

    pages = []
    for idx, txt in digital_pages:
        if not txt:
            page = reader.pages[idx - 1]
            img_texts: list[str] = []
            try:
                page_images = list(getattr(page, "images", []) or [])
            except Exception:
                page_images = []
            for img_obj in page_images:
                img_bytes = getattr(img_obj, "data", None)
                if img_bytes:
                    ocr_piece, ocr_status = extract_image_ocr_text(img_bytes)
                    if ocr_status == "extracted" and ocr_piece:
                        img_texts.append(ocr_piece)
            if img_texts:
                txt = clean_extracted_text("\n\n".join(img_texts))
        if txt:
            pages.append((idx, txt))
    return pages


def chunk_pages(
    pages: list[tuple[int, str]], *, chunk_size: int = 800, overlap: int = 120
) -> list[tuple[int, int, str]]:
    """Split extracted page text into overlapping chunks returning ``(chunk_index, page_number, text)``."""
    chunks: list[tuple[int, int, str]] = []
    chunk_idx = 0
    step = max(200, chunk_size - overlap)
    for page_num, page_text in pages:
        if len(page_text) <= chunk_size:
            chunks.append((chunk_idx, page_num, page_text))
            chunk_idx += 1
            continue
        pos = 0
        while pos < len(page_text):
            piece = page_text[pos : pos + chunk_size].strip()
            if piece:
                chunks.append((chunk_idx, page_num, piece))
                chunk_idx += 1
            if pos + chunk_size >= len(page_text):
                break
            pos += step
    return chunks


def _hashed_bow_vector(text_val: str, dims: int = 128) -> list[float]:
    """Deterministic Python sparse-hashed term embedding for local similarity ranking."""
    vec = [0.0] * dims
    tokens = re.findall(r"[a-z0-9]{2,}", text_val.lower())
    if not tokens:
        return vec
    for tok in tokens:
        digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "big") % dims
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[bucket] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def get_target_embedding_model() -> str:
    """Return the canonical active embedding model identifier matching generate_chunk_embedding()."""
    try:
        provider = str(current_app.config.get("EMBEDDING_PROVIDER") or "").strip().lower()
        model = str(current_app.config.get("EMBEDDING_MODEL") or "").strip()
    except RuntimeError:
        provider = ""
        model = ""

    if provider in {"", "unconfigured"}:
        return "local-hashed-bow-128"
    if provider in {"openai", "openai_compatible", "groq"}:
        chosen_model = model or ("nomic-embed-text" if provider == "groq" else "text-embedding-3-small")
        return f"{provider}:{chosen_model}"
    if provider == "gemini":
        chosen_model = (model or "gemini-embedding-001").removeprefix("models/")
        return f"gemini:{chosen_model}"
    if provider == "ollama":
        chosen_model = model or "nomic-embed-text"
        return f"ollama:{chosen_model}"
    return f"{provider}:{model or 'default'}"


def _post_embedding_with_retry(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    payload: dict[str, Any],
    timeout: int,
    provider_label: str,
) -> dict[str, Any]:
    """Execute bounded embedding HTTP POST with 1 transient retry, rate-limit mapping, and key-safe error messages."""
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
            status_code = getattr(resp, "status_code", 200)
            if isinstance(status_code, int) and status_code in {429, 502, 503, 504} and attempt == 0:
                time.sleep(0.15)
                continue
            resp.raise_for_status()
            if isinstance(status_code, int) and status_code >= 400:
                if status_code == 429:
                    raise ApiError(
                        "EMBEDDING_RATE_LIMITED",
                        f"{provider_label} embedding rate limit exceeded (HTTP 429).",
                        429,
                    )
                raise ApiError(
                    "EMBEDDING_UPSTREAM_ERROR",
                    f"{provider_label} embedding request failed (HTTP {status_code}).",
                    502,
                )
            body = resp.json()
            if not isinstance(body, dict):
                raise ApiError(
                    "EMBEDDING_RESPONSE_INVALID",
                    f"{provider_label} returned an unexpected embedding response format.",
                    502,
                )
            return body
        except ApiError:
            raise
        except requests.Timeout as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(0.15)
                continue
            raise ApiError(
                "EMBEDDING_UPSTREAM_TIMEOUT",
                f"{provider_label} embedding request timed out.",
                504,
            ) from exc
        except requests.HTTPError as exc:
            status_code = exc.response.status_code if exc.response is not None else None
            if status_code in {429, 502, 503, 504} and attempt == 0:
                last_exc = exc
                time.sleep(0.15)
                continue
            if status_code == 429:
                raise ApiError(
                    "EMBEDDING_RATE_LIMITED",
                    f"{provider_label} embedding rate limit exceeded (HTTP 429).",
                    429,
                ) from exc
            detail = f"HTTP {status_code}" if status_code else "upstream HTTP error"
            raise ApiError(
                "EMBEDDING_UPSTREAM_ERROR",
                f"{provider_label} embedding request failed ({detail}).",
                502,
            ) from exc
        except (requests.RequestException, ValueError) as exc:
            last_exc = exc
            if isinstance(exc, requests.ConnectionError) and attempt == 0:
                time.sleep(0.15)
                continue
            raise ApiError(
                "EMBEDDING_UPSTREAM_ERROR",
                f"{provider_label} embedding request failed ({type(exc).__name__}).",
                502,
            ) from exc
    raise ApiError(
        "EMBEDDING_UPSTREAM_ERROR",
        f"{provider_label} embedding request failed ({type(last_exc).__name__}).",
        502,
    )


def _resolve_gemini_embedding_endpoint(base_url: str, chosen_model: str) -> str:
    if not base_url:
        return f"https://generativelanguage.googleapis.com/v1beta/models/{chosen_model}:embedContent"
    clean_base = base_url.rstrip("/")
    if clean_base.endswith(":embedContent"):
        return clean_base
    if ":generateContent" in clean_base:
        prefix = clean_base.split("/models/", 1)[0]
        return f"{prefix}/models/{chosen_model}:embedContent"
    if clean_base.endswith("/v1beta") or clean_base.endswith("/v1"):
        return f"{clean_base}/models/{chosen_model}:embedContent"
    return f"{clean_base}/v1beta/models/{chosen_model}:embedContent"


def _resolve_embedding_timeout(default_seconds: int = 10) -> int:
    try:
        raw = current_app.config.get("EMBEDDING_TIMEOUT_SECONDS")
    except RuntimeError:
        raw = os.environ.get("EMBEDDING_TIMEOUT_SECONDS")
    if raw is None or str(raw).strip() == "":
        return default_seconds
    try:
        return max(2, min(30, int(raw)))
    except (TypeError, ValueError):
        return default_seconds


def generate_real_embedding(
    text_val: str, *, timeout_seconds: int | None = None
) -> tuple[list[float] | None, str | None]:
    """Generate a configured real embedding, or return None for the existing local fallback."""
    provider = str(current_app.config.get("EMBEDDING_PROVIDER") or "").strip().lower()
    model = str(current_app.config.get("EMBEDDING_MODEL") or "").strip()
    api_key = str(
        current_app.config.get("EMBEDDING_API_KEY") or current_app.config.get("LLM_API_KEY") or ""
    ).strip()
    base_url = str(current_app.config.get("LLM_BASE_URL") or "").strip()
    timeout_sec = (
        max(2, min(30, int(timeout_seconds)))
        if timeout_seconds is not None
        else _resolve_embedding_timeout(10)
    )

    if provider in {"", "unconfigured"}:
        return None, None

    if provider in {"openai", "openai_compatible", "groq"}:
        if not api_key:
            raise ApiError("EMBEDDING_CREDENTIALS_MISSING", "Embedding API credentials are missing.", 503)
        endpoint = base_url.rstrip("/") + "/embeddings" if base_url else (
            "https://api.groq.com/openai/v1/embeddings"
            if provider == "groq"
            else "https://api.openai.com/v1/embeddings"
        )
        chosen_model = model or ("nomic-embed-text" if provider == "groq" else "text-embedding-3-small")
        body = _post_embedding_with_retry(
            endpoint,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            payload={"model": chosen_model, "input": text_val},
            timeout=timeout_sec,
            provider_label=provider.replace("_", " ").title(),
        )
        try:
            vector = body["data"][0]["embedding"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ApiError("EMBEDDING_RESPONSE_INVALID", "Embedding provider returned no vector.", 502) from exc
        if not isinstance(vector, list) or not vector:
            raise ApiError("EMBEDDING_RESPONSE_INVALID", "Embedding provider returned an empty vector.", 502)
        return [float(value) for value in vector], f"{provider}:{chosen_model}"

    if provider == "gemini":
        if not api_key:
            raise ApiError("EMBEDDING_CREDENTIALS_MISSING", "Embedding API credentials are missing.", 503)
        chosen_model = (model or "gemini-embedding-001").removeprefix("models/")
        endpoint = _resolve_gemini_embedding_endpoint(base_url, chosen_model)
        body = _post_embedding_with_retry(
            endpoint,
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
            payload={"model": f"models/{chosen_model}", "content": {"parts": [{"text": text_val}]}},
            timeout=timeout_sec,
            provider_label="Gemini",
        )
        emb_obj = body.get("embedding")
        vector = emb_obj.get("values") if isinstance(emb_obj, dict) else emb_obj
        if not isinstance(vector, list) or not vector:
            raise ApiError("EMBEDDING_RESPONSE_INVALID", "Gemini returned no embedding.", 502)
        return [float(value) for value in vector], f"gemini:{chosen_model}"

    if provider == "ollama":
        endpoint = (base_url or "http://127.0.0.1:11434").rstrip("/") + "/api/embed"
        chosen_model = model or "nomic-embed-text"
        body = _post_embedding_with_retry(
            endpoint,
            payload={"model": chosen_model, "input": text_val},
            timeout=timeout_sec,
            provider_label="Ollama",
        )
        embeddings = body.get("embeddings") or body.get("embedding")
        if embeddings and isinstance(embeddings[0], list):
            vector = embeddings[0]
        elif isinstance(embeddings, list) and embeddings:
            vector = embeddings
        else:
            raise ApiError("EMBEDDING_RESPONSE_INVALID", "Ollama returned no embedding.", 502)
        return [float(value) for value in vector], f"ollama:{chosen_model}"

    raise ApiError("EMBEDDING_PROVIDER_UNSUPPORTED", f"Unsupported EMBEDDING_PROVIDER: {provider}", 501)


def generate_chunk_embedding(
    text_val: str, *, timeout_seconds: int | None = None
) -> tuple[list[float], str]:
    try:
        vector, model_name = generate_real_embedding(text_val, timeout_seconds=timeout_seconds)
        if vector is not None:
            return vector, model_name or get_target_embedding_model()
    except (requests.RequestException, ValueError) as exc:
        raise ApiError("EMBEDDING_UPSTREAM_ERROR", f"Embedding service request failed ({type(exc).__name__}).", 502) from exc
    return _hashed_bow_vector(text_val), "local-hashed-bow-128"


def ingest_customer_document(
    session: Session,
    *,
    customer_id: int,
    conversation_id: int | None,
    raw_bytes: bytes,
    filename: str | None,
) -> dict:
    """Validate uploaded PDF/image/video/txt for AI RAG/multimodal chat, extract text, chunk, embed, and store in SQLite."""
    max_bytes = int(current_app.config.get("MAX_UPLOAD_BYTES", 10 * 1024 * 1024))
    if conversation_id is not None:
        conv_owner = session.execute(
            select(AiConversation.id).where(
                AiConversation.id == conversation_id,
                AiConversation.customer_id == customer_id,
            )
        ).scalar_one_or_none()
        if conv_owner is None:
            raise ApiError("CONVERSATION_NOT_FOUND", "AI conversation was not found.", 404)

    lower_name = (filename or "").strip().lower()
    ocr_status_note: str | None = None

    if lower_name.endswith(".pdf") or raw_bytes[:5] == b"%PDF-":
        clean_name, mime_type, byte_size, sha_hex, page_count = validate_pdf_upload(
            raw_bytes, filename, max_bytes
        )
        doc_kind = "pdf"
        pages = extract_pdf_pages(raw_bytes)
        if not pages:
            hint = (
                "no extractable text layer (OCR engine unavailable for scanned PDF)."
                if not _is_ocr_runtime_ready()
                else "no extractable text layer or recognizable OCR text."
            )
            ocr_status_note = "no_text_or_ocr_unavailable" if not _is_ocr_runtime_ready() else "no_text_detected"
            pages = [(1, f"PDF document {clean_name} uploaded ({page_count} page(s)), {hint}")]
    elif any(lower_name.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")):
        clean_name, mime_type, byte_size, sha_hex = validate_image_upload(
            raw_bytes,
            filename,
            max_bytes,
            min_width=16,
            min_height=16,
        )
        doc_kind = "image"
        page_count = 1
        ocr_text, ocr_status = extract_image_ocr_text(raw_bytes)
        if ocr_text:
            ocr_status_note = "extracted"
            pages = [(1, ocr_text)]
        else:
            ocr_status_note = ocr_status
            if ocr_status in {
                "tesseract_binary_missing",
                "pytesseract_missing",
                "paddleocr_worker_missing",
                "ocr_engine_missing",
                "ocr_disabled",
                "ocr_provider_unsupported",
            }:
                pages = [(1, f"Uploaded image file: {clean_name} ({mime_type}). Local image OCR unavailable ({ocr_status}).")]
            else:
                pages = [(1, f"Uploaded image file: {clean_name} ({mime_type}).")]
    elif any(lower_name.endswith(ext) for ext in ALLOWED_VIDEO_EXTENSIONS):
        clean_name, mime_type, byte_size, sha_hex = validate_video_upload(
            raw_bytes, filename, max_bytes
        )
        doc_kind = "video"
        page_count = 1
        pages = [
            (
                1,
                f"Uploaded video file: {clean_name} ({mime_type}, {byte_size} bytes). "
                "Video content is analyzed via multimodal AI when supported.",
            )
        ]
    elif lower_name.endswith((".txt", ".md")):
        if not raw_bytes:
            raise ApiError("INVALID_FILE", "Text document is empty.", 400)
        if len(raw_bytes) > max_bytes:
            raise ApiError("FILE_TOO_LARGE", f"Text document exceeds {max_bytes // (1024 * 1024)} MB limit.", 413)
        raw_leaf = (filename or "").strip().split("/")[-1].split("\\")[-1]
        clean_leaf = "".join(ch for ch in raw_leaf if ch >= " ")[:180]
        clean_name = clean_leaf or "document.txt"
        mime_type = "text/plain"
        doc_kind = "text"
        byte_size = len(raw_bytes)
        sha_hex = hashlib.sha256(raw_bytes).hexdigest()
        page_count = 1
        text_body = clean_extracted_text(raw_bytes.decode("utf-8", errors="replace"))
        pages = [(1, text_body or clean_name)]
    else:
        raise ApiError(
            "UNSUPPORTED_AI_FILE",
            "Only PDF documents, JPG/JPEG/PNG/WebP images, TXT/MD files, or MP4/WebM/MOV videos are supported.",
            400,
        )

    combined_text = "\n\n".join(txt for _, txt in pages)
    chunk_items = chunk_pages(pages)

    doc = AiDocument(
        customer_id=customer_id,
        conversation_id=conversation_id,
        original_filename=clean_name,
        mime_type=mime_type,
        doc_kind=doc_kind,
        byte_size=byte_size,
        sha256_hex=sha_hex,
        content_blob=raw_bytes,
        extracted_text=combined_text,
        page_count=max(1, page_count),
        ingestion_status="processed",
    )
    session.add(doc)
    session.flush()

    for c_idx, page_num, chunk_str in chunk_items:
        try:
            vec, embedding_model = generate_chunk_embedding(chunk_str, timeout_seconds=10)
        except ApiError:
            vec, embedding_model = _hashed_bow_vector(chunk_str), "local-hashed-bow-128"
        session.add(
            AiDocumentChunk(
                document_id=doc.id,
                customer_id=customer_id,
                chunk_index=c_idx,
                page_number=page_num,
                chunk_text=chunk_str,
                token_count=len(chunk_str.split()),
                embedding_json=json.dumps(vec),
                embedding_model=embedding_model,
            )
        )

    record_audit_log(
        session,
        customer_id=customer_id,
        action="ai_document_ingested",
        entity_type="ai_document",
        entity_id=str(doc.id),
        metadata={
            "docKind": doc_kind,
            "chunks": len(chunk_items),
            "byteSize": byte_size,
            **({"ocrStatus": ocr_status_note} if ocr_status_note else {}),
        },
    )
    session.commit()
    return {
        "documentId": doc.id,
        "filename": doc.original_filename,
        "mimeType": doc.mime_type,
        "byteSize": doc.byte_size,
        "docKind": doc.doc_kind,
        "ingestionStatus": doc.ingestion_status,
        "contentUrl": f"/api/ai/documents/{doc.id}/content",
    }


def ingest_knowledge_base_text(
    session: Session, *, title: str, text_content: str
) -> AiDocument | None:
    """Idempotently ingest shared Mockstra Bank policy text (customer_id=NULL) from configured docs."""
    raw = text_content.encode("utf-8")
    sha_hex = hashlib.sha256(raw).hexdigest()
    existing = session.execute(
        select(AiDocument).where(
            AiDocument.customer_id.is_(None),
            AiDocument.sha256_hex == sha_hex,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    pages = chunk_pages([(1, clean_extracted_text(text_content))])
    doc = AiDocument(
        customer_id=None,
        conversation_id=None,
        original_filename=title,
        mime_type="text/markdown",
        doc_kind="knowledge_base",
        byte_size=len(raw),
        sha256_hex=sha_hex,
        content_blob=raw,
        extracted_text=clean_extracted_text(text_content),
        page_count=1,
        ingestion_status="processed",
    )
    session.add(doc)
    session.flush()
    for c_idx, page_num, chunk_str in pages:
        vec, embedding_model = generate_chunk_embedding(chunk_str)
        session.add(
            AiDocumentChunk(
                document_id=doc.id,
                customer_id=None,
                chunk_index=c_idx,
                page_number=page_num,
                chunk_text=chunk_str,
                token_count=len(chunk_str.split()),
                embedding_json=json.dumps(vec),
                embedding_model=embedding_model,
            )
        )
    session.commit()
    return doc


def _scope_filter_for_customer(job_source_key: str, customer_id: int | None) -> bool:
    if customer_id is None:
        return True
    return job_source_key.startswith("shared:") or job_source_key.startswith(f"{customer_id}:")


def _parse_source_key_owner(source_type: str, source_key: str) -> tuple[int | None, str]:
    prefix, sep, orig_name = source_key.partition(":")
    if not sep:
        return None, source_key
    if source_type == "knowledge_base" or prefix == "shared":
        return None, orig_name
    if prefix.isdigit():
        return int(prefix), orig_name
    return None, orig_name


def _document_has_stale_chunks(
    session: Session, document: AiDocument, target_model: str
) -> bool:
    chunks = (
        session.execute(
            select(AiDocumentChunk.embedding_model, AiDocumentChunk.embedding_json).where(
                AiDocumentChunk.document_id == document.id
            )
        )
        .all()
    )
    if not chunks:
        return bool((document.extracted_text or "").strip())
    return any(
        emb_json is None or emb_model != target_model
        for emb_model, emb_json in chunks
    )


def enqueue_rag_sync_jobs(
    session: Session,
    *,
    customer_id: int | None = None,
    reset_failed_backoff: bool = False,
) -> dict:
    """Create or re-queue durable RAG sync jobs scoped to authorized customer + shared KB documents."""
    target_model = get_target_embedding_model()
    stmt = select(AiDocument)
    if customer_id is not None:
        stmt = stmt.where((AiDocument.customer_id == customer_id) | (AiDocument.customer_id.is_(None)))
    documents = session.execute(stmt).scalars().all()

    grouped_docs: dict[tuple[str, str, str], bool] = {}
    for document in documents:
        source_type = "knowledge_base" if document.customer_id is None else "document"
        source_key = f"{document.customer_id or 'shared'}:{document.original_filename}"
        key = (source_type, source_key, document.sha256_hex)
        doc_stale = _document_has_stale_chunks(session, document, target_model)
        grouped_docs[key] = grouped_docs.get(key, False) or doc_stale

    stale_jobs = session.execute(select(RagSyncJob)).scalars().all()
    for job in stale_jobs:
        if not _scope_filter_for_customer(job.source_key, customer_id):
            continue
        key = (job.source_type, job.source_key, job.sha256_hex)
        if key not in grouped_docs:
            session.delete(job)

    enqueued = 0
    requeued_stale = 0
    for (source_type, source_key, sha256_hex), needs_reindex in grouped_docs.items():
        existing = session.execute(
            select(RagSyncJob).where(
                RagSyncJob.source_type == source_type,
                RagSyncJob.source_key == source_key,
                RagSyncJob.sha256_hex == sha256_hex,
            )
        ).scalars().first()
        if existing is None:
            session.add(
                RagSyncJob(
                    source_type=source_type,
                    source_key=source_key,
                    sha256_hex=sha256_hex,
                    status="pending",
                    checkpoint_json=json.dumps({"stage": "queued", "targetModel": target_model}),
                )
            )
            enqueued += 1
            if needs_reindex:
                requeued_stale += 1
            continue

        try:
            cp = json.loads(existing.checkpoint_json or "{}")
        except ValueError:
            cp = {}
        prev_target = cp.get("targetModel")

        if needs_reindex:
            if existing.status == "completed" or (
                existing.status == "failed" and prev_target != target_model
            ):
                existing.status = "pending"
                existing.attempts = 0
                existing.error_message = None
                existing.next_attempt_at = None
                existing.checkpoint_json = json.dumps(
                    {"stage": "requeued_stale", "targetModel": target_model}
                )
                enqueued += 1
                requeued_stale += 1
            elif existing.status == "failed" and reset_failed_backoff:
                existing.status = "pending"
                existing.attempts = 0
                existing.error_message = None
                existing.next_attempt_at = None
                enqueued += 1
            elif existing.status == "pending":
                existing.next_attempt_at = None
        elif existing.status == "failed" and reset_failed_backoff:
            existing.status = "pending"
            existing.attempts = 0
            existing.error_message = None
            existing.next_attempt_at = None
            enqueued += 1

    session.commit()
    return {"enqueued": enqueued, "requeuedStale": requeued_stale}


def process_pending_rag_sync_jobs(session: Session, *, customer_id: int | None = None) -> dict:
    """Process durable SQLite RAG jobs scoped to customer/KB with bounded retries and checkpoints."""
    now = utc_now_iso()
    target_model = get_target_embedding_model()
    all_jobs = (
        session.execute(
            select(RagSyncJob)
            .where(
                RagSyncJob.status.in_(["pending", "failed"]),
                (RagSyncJob.next_attempt_at.is_(None)) | (RagSyncJob.next_attempt_at <= now),
            )
            .order_by(RagSyncJob.id.asc())
            .limit(100)
        )
        .scalars()
        .all()
    )
    jobs = [j for j in all_jobs if _scope_filter_for_customer(j.source_key, customer_id)][:50]
    completed = 0
    failed = 0
    for job in jobs:
        if job.attempts >= job.max_attempts:
            job.status = "failed"
            job.error_message = "Maximum RAG synchronization retries reached."
            failed += 1
            session.commit()
            continue
        job.status = "running"
        job.attempts += 1
        job.checkpoint_json = json.dumps(
            {"stage": "reembedding", "attempt": job.attempts, "targetModel": target_model}
        )
        session.commit()
        try:
            owner_id, orig_name = _parse_source_key_owner(job.source_type, job.source_key)
            doc_stmt = select(AiDocument).where(
                AiDocument.sha256_hex == job.sha256_hex,
                AiDocument.original_filename == orig_name,
            )
            if owner_id is None:
                doc_stmt = doc_stmt.where(AiDocument.customer_id.is_(None))
            else:
                doc_stmt = doc_stmt.where(AiDocument.customer_id == owner_id)
            matching_docs = session.execute(doc_stmt).scalars().all()
            if not matching_docs:
                raise ApiError("RAG_SOURCE_NOT_FOUND", "RAG source no longer exists.", 404)
            updated_chunks = 0
            for document in matching_docs:
                chunks = (
                    session.execute(
                        select(AiDocumentChunk)
                        .where(AiDocumentChunk.document_id == document.id)
                        .order_by(AiDocumentChunk.chunk_index.asc())
                    )
                    .scalars()
                    .all()
                )
                if not chunks and (document.extracted_text or "").strip():
                    for c_idx, page_num, chunk_str in chunk_pages([(1, document.extracted_text)]):
                        new_chunk = AiDocumentChunk(
                            document_id=document.id,
                            customer_id=document.customer_id,
                            chunk_index=c_idx,
                            page_number=page_num,
                            chunk_text=chunk_str,
                            token_count=len(chunk_str.split()),
                        )
                        session.add(new_chunk)
                        chunks.append(new_chunk)
                for chunk in chunks:
                    vector, model_name = generate_chunk_embedding(chunk.chunk_text)
                    chunk.embedding_json = json.dumps(vector)
                    chunk.embedding_model = model_name
                    updated_chunks += 1
            job.status = "completed"
            job.error_message = None
            job.next_attempt_at = None
            job.checkpoint_json = json.dumps(
                {"stage": "completed", "chunks": updated_chunks, "targetModel": target_model}
            )
            completed += 1
            session.commit()
        except Exception as exc:
            retry_seconds = min(900, 30 * (2 ** max(0, job.attempts - 1)))
            job.status = "failed"
            job.error_message = (
                f"{exc.code}: {exc.message}"
                if isinstance(exc, ApiError)
                else f"RAG sync error ({type(exc).__name__})"
            )
            job.next_attempt_at = (
                datetime.now(timezone.utc) + timedelta(seconds=retry_seconds)
            ).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            job.checkpoint_json = json.dumps(
                {"stage": "failed", "attempt": job.attempts, "targetModel": target_model}
            )
            failed += 1
            session.commit()
    return {"completed": completed, "failed": failed}


def get_rag_sync_status(session: Session, *, customer_id: int | None = None) -> dict:
    target_model = get_target_embedding_model()
    raw_jobs = session.execute(select(RagSyncJob).order_by(RagSyncJob.id.desc()).limit(200)).scalars().all()
    jobs = [j for j in raw_jobs if _scope_filter_for_customer(j.source_key, customer_id)][:100]

    chunk_stmt = select(AiDocumentChunk.embedding_model, AiDocumentChunk.embedding_json).join(
        AiDocument, AiDocument.id == AiDocumentChunk.document_id
    )
    if customer_id is not None:
        chunk_stmt = chunk_stmt.where(
            (AiDocument.customer_id == customer_id) | (AiDocument.customer_id.is_(None))
        )
    chunk_rows = session.execute(chunk_stmt).all()
    total_chunks = len(chunk_rows)
    stale_chunks = sum(
        1
        for emb_model, emb_json in chunk_rows
        if emb_json is None or emb_model != target_model
    )

    return {
        "counts": {
            status: len([job for job in jobs if job.status == status])
            for status in ("pending", "running", "completed", "failed")
        },
        "targetEmbeddingModel": target_model,
        "staleChunks": stale_chunks,
        "totalChunks": total_chunks,
        "needsReindex": stale_chunks > 0,
        "jobs": [
            {
                "id": job.id,
                "sourceType": job.source_type,
                "sourceKey": job.source_key,
                "sha256Hex": job.sha256_hex,
                "status": job.status,
                "attempts": job.attempts,
                "maxAttempts": job.max_attempts,
                "nextAttemptAt": job.next_attempt_at,
                "errorMessage": job.error_message,
                "checkpoint": json.loads(job.checkpoint_json or "{}"),
                "updatedAt": job.updated_at,
            }
            for job in jobs
        ],
    }


def get_ai_document_content_blob(
    session: Session, customer_id: int, document_id: int
) -> tuple[bytes, str, str]:
    """Return raw attachment bytes, MIME type, and filename strictly for the owning customer."""
    doc = session.execute(
        select(AiDocument).where(
            AiDocument.id == document_id,
            AiDocument.customer_id == customer_id,
        )
    ).scalar_one_or_none()
    if doc is None:
        raise ApiError("DOCUMENT_NOT_FOUND", "Uploaded attachment was not found.", 404)
    return bytes(doc.content_blob), doc.mime_type, doc.original_filename


_TELUGU_TO_ENGLISH_HINTS: tuple[tuple[str, str], ...] = (
    ("మాక్స్ట్రా", "mockstra bank"),
    ("బ్యాంక్", "mockstra bank banking"),
    ("మనీ ట్రాన్స్ఫర్", "money transfer recipient ifsc debit credit"),
    ("డబ్బు బదిలీ", "money transfer recipient ifsc debit credit"),
    ("బదిలీ", "money transfer recipient ifsc debit credit"),
    ("ట్రాన్స్ఫర్", "money transfer recipient ifsc"),
    ("డబ్బు పంపడం", "money transfer recipient balance"),
    ("రికవరీ", "card recovery questions email otp reactivate profile security"),
    ("పిన్ బ్లాక్", "atm pin blocked 3 wrong attempts card recovery"),
    ("పిన్", "atm card pin reset verification blocked"),
    ("కార్డ్", "card debit credit shopping prepaid apply deactivate recovery"),
    ("కార్డు", "card debit credit shopping prepaid apply deactivate recovery"),
    ("అడ్మిన్", "admin portal 8 modules owner provisioning"),
    ("ఓనర్", "owner activation provisioning bootstrap secret admin otp"),
    ("డిపాజిట్", "cash deposit denominations slip receipt"),
    ("ఉపసంహరణ", "cash withdrawal denominations balance receipt"),
    ("విత్డ్రా", "cash withdrawal denominations balance receipt"),
    ("ఏటీఎం", "atm cash withdrawal pin card"),
    ("లావాదేవీ", "transaction history analytics receipt"),
    ("బ్యాలెన్స్", "account balance deposit withdrawal"),
    ("రసీదు", "transaction receipt pdf download print"),
    ("పాస్వర్డ్", "password sign in forgot password reset lockout"),
    ("ఖాతా", "account registration savings 16 digit ifsc"),
    ("రిజిస్ట్రేషన్", "customer registration email otp"),
    ("కేవైసీ", "kyc document upload registration"),
    ("నోటిఫికేషన్", "notifications unread mark read"),
    ("జెమిని", "gemini llm embedding web search multimodal"),
    ("సెర్చ్", "web search tavily sources"),
    ("ఈరోజు", "asia kolkata current date weekday"),
)


def _expand_bilingual_query_terms(query: str) -> str:
    """Expand Telugu banking keywords alongside original query terms for cross-lingual FTS5 recall."""
    clean = query or ""
    hints: list[str] = []
    for te_phrase, en_terms in _TELUGU_TO_ENGLISH_HINTS:
        if te_phrase in clean:
            hints.append(en_terms)
    return f"{clean} {' '.join(hints)}".strip() if hints else clean


DOC_CATEGORIES = (
    "BANKING_BLUEPRINT",
    "BANKING_POLICY",
    "PERSONAL_DOCUMENT",
    "RESUME",
    "CERTIFICATE",
    "GENERAL_REFERENCE",
)

_GREETING_ANCHOR_WORDS = frozenset(
    {
        "hi",
        "hii",
        "hiii",
        "hello",
        "helloo",
        "helo",
        "hrllo",
        "hlo",
        "hey",
        "heyy",
        "greetings",
        "morning",
        "afternoon",
        "evening",
        "gm",
        "ga",
        "ge",
        "namaste",
        "namaskaram",
        "vanakkam",
        "thanks",
        "thank",
        "ty",
        "bye",
        "goodbye",
        "నమస్కారం",
        "హలో",
        "హాయ్",
        "శుభోదయం",
        "ధన్యవాదాలు",
        "how",
    }
)
_GREETING_ALLOWED_WORDS = _GREETING_ANCHOR_WORDS | frozenset(
    {
        "good",
        "night",
        "sir",
        "madam",
        "buddy",
        "friend",
        "there",
        "assistant",
        "ai",
        "bank",
        "mockstra",
        "are",
        "you",
        "doing",
        "do",
        "ok",
        "okay",
        "బాగున్నారా",
    }
)
_QUERY_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "all",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "explain",
        "for",
        "from",
        "give",
        "hello",
        "helo",
        "hey",
        "hi",
        "how",
        "hrllo",
        "in",
        "into",
        "is",
        "it",
        "its",
        "me",
        "mean",
        "means",
        "meaning",
        "my",
        "now",
        "of",
        "on",
        "or",
        "our",
        "please",
        "show",
        "tell",
        "that",
        "the",
        "their",
        "them",
        "these",
        "this",
        "to",
        "using",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "work",
        "works",
        "would",
        "you",
        "your",
    }
)

_RESUME_QUERY_RE = re.compile(r"\b(resume|resumes|cv|curriculum\s+vitae|biodata)\b", re.IGNORECASE)
_CERT_QUERY_RE = re.compile(
    r"\b(certificate|certificates|certification|certifications|internship|internships|course\s+completion|completion\s+letter|award\s+letter)\b",
    re.IGNORECASE,
)
_PERSONAL_DOC_QUERY_RE = re.compile(
    r"\b(my\s+(?:pdf|document|docs|documents|file|files|upload|uploaded|image|photo|picture|resume|cv|certificate|cert|video)"
    r"|this\s+(?:pdf|document|doc|file|image|photo|picture|video)"
    r"|uploaded\s+(?:pdf|document|doc|file|image|photo|video)"
    r"|what\s+did\s+i\s+upload)\b",
    re.IGNORECASE,
)
_BALANCE_QUERY_RE = re.compile(
    r"^(?!.*\bhow\s+(?:do|can|should|to|does)\b)(?!.*\b(?:negative\s+balance|policy|blueprint|limit|limits|rule|rules)\b).*?"
    r"(?:\b(?:my|mine|me|check|show|get|tell\s+me|what\s+is|what'?s)\b[^.?!]{0,45}"
    r"\b(?:balance|available\s+balance|account\s+balance|current\s+balance|bank\s+balance)\b"
    r"|\b(?:check|show|get|what\s+is|what'?s)\s+(?:the\s+|live\s+|current\s+)?balance\b"
    r"|\bhow\s+much\s+(?:money|amount|balance|funds)\s+(?:do\s+i\s+have|is\s+in\s+my\s+account|available)\b)",
    re.IGNORECASE | re.DOTALL,
)
_PERSONAL_ACCOUNT_QUERY_RE = re.compile(
    r"^(?!.*\b(?:how\s+(?:do|can|should|to|does)|what\s+happens)\b)(?!.*\b(?:policy|blueprint|limit|limits|rule|rules)\b).*?"
    r"(?:\b(?:my|mine|me|check|show|get|tell\s+me|what\s+is|what'?s)\b[^.?!]{0,45}"
    r"\b(?:balance|available\s+balance|account\s+balance|account\s+number|account\s+details|ifsc|account\s+status|card\s+status|transactions?|statement|passbook|support\s+requests?|tickets?)\b"
    r"|\b(?:what\s+is|what'?s|check|show|get)\s+my\s+(?:debit\s+|credit\s+)?cards?\b"
    r"|\b(?:why\s+is|is)\s+my\s+(?:debit\s+|credit\s+)?card\s+blocked\b"
    r"|\bhow\s+much\s+(?:money|amount|balance)\s+(?:do\s+i\s+have|is\s+in\s+my\s+account)\b)",
    re.IGNORECASE | re.DOTALL,
)
_CROSS_CUSTOMER_RE = re.compile(
    r"\b(other\s+customer|another\s+customer|other\s+user|another\s+user|someone\s+else|someone'?s|other\s+person|all\s+customers|other\s+accounts?)\b"
    r"|\b(?!today'?s\b|mockstra'?s\b|bank'?s\b|customer'?s\b|user'?s\b)[a-z]{2,24}'s\s+(?:account|balance|card|pin|ifsc|transactions?|money)\b",
    re.IGNORECASE,
)
_DATE_TIME_QUERY_RE = re.compile(
    r"\b(today'?s?\s+date|today\s+date|current\s+date|what\s+date\s+is\s+(?:it|today)|what\s+is\s+today'?s?\s+date|what\s+day\s+is\s+(?:it|today)|current\s+time|time\s+now|what\s+time\s+is\s+it|ist\s+time|today'?s?\s+day)\b",
    re.IGNORECASE,
)
_EXTERNAL_EVENT_QUERY_RE = re.compile(
    r"\b(special|holiday|observance|festival|history|news|weather|price|rate|happen|event)\b",
    re.IGNORECASE,
)
_VISUAL_FOLLOWUP_RE = re.compile(
    r"\b(photo|image|picture|pic|screenshot|video|clip|color|colour|shape|square|circle|triangle|diagram|chart|seen|look|looks|showed|visible|in\s+it|this\s+image)\b",
    re.IGNORECASE,
)
_BANKING_KEYWORDS = (
    "mockstra",
    "ifsc",
    "mock000",
    "admin",
    "owner",
    "bootstrap",
    "money transfer",
    "transfer",
    "beneficiary",
    "deposit",
    "withdraw",
    "withdrawal",
    "atm",
    "pin",
    "debit card",
    "credit card",
    "card",
    "cards",
    "recovery",
    "unblock",
    "blocked",
    "otp",
    "brevo",
    "kyc",
    "registration",
    "register",
    "forgot password",
    "sign-in lockout",
    "login lockout",
    "account lockout",
    "transaction",
    "transactions",
    "receipt",
    "receipts",
    "analytics",
    "notification",
    "notifications",
    "support request",
    "ticket",
    "rag",
    "fts5",
    "ai assistant",
    "loan",
    "loans",
    "emi",
    "ledger",
    "paise",
    "rupee",
    "banking",
    "bank",
    "account",
    "accounts",
    "savings",
    "bitcoin",
    "crypto",
    "training portal",
    "database",
    "sqlite",
    "db1",
    "db2",
    "blueprint",
    "policy",
    "security",
    "బ్యాంక్",
    "మాక్స్ట్రా",
    "డబ్బు బదిలీ",
    "బదిలీ",
    "డిపాజిట్",
    "విత్",
    "ఉపసంహరణ",
    "ఏటీఎం",
    "పిన్",
    "కార్డు",
    "కార్డ్",
    "ఖాతా",
    "అకౌంట్",
    "లావాదేవీ",
    "రసీదు",
    "నోటిఫికేషన్",
    "అడ్మిన్",
    "ఓనర్",
    "రుణం",
    "కేవైసీ",
    "ఓటీపీ",
)


def classify_document_category(
    *,
    filename: str,
    doc_kind: str,
    customer_id: int | None = None,
    text: str = "",
    meta: dict[str, Any] | None = None,
) -> str:
    """Classify an AI document or chunk into one of the six canonical RAG categories."""
    if meta:
        explicit = str(meta.get("category") or "").strip().upper()
        if explicit in DOC_CATEGORIES:
            return explicit

    fname = (filename or "").strip().lower()
    dk = (doc_kind or "").strip().lower()
    txt = (text or "")[:3000].lower()

    if dk in {"knowledge_base", "system_blueprint"} or customer_id is None:
        source_meta = str((meta or {}).get("source") or "").lower()
        if "blueprint" in fname or source_meta.startswith("mockstra_blueprint") or dk == "system_blueprint":
            return "BANKING_BLUEPRINT"
        if dk == "general_reference" or ("general" in fname and "mockstra" not in fname):
            return "GENERAL_REFERENCE"
        if (
            dk == "knowledge_base"
            or "mockstra" in fname
            or "policy" in fname
            or "guide" in fname
            or "mockstra" in txt
        ):
            return "BANKING_POLICY"
        return "GENERAL_REFERENCE"

    if dk == "general_reference":
        return "GENERAL_REFERENCE"
    if dk == "resume":
        return "RESUME"
    if dk == "certificate":
        return "CERTIFICATE"

    has_resume_fname = bool(
        re.search(r"(?:^|[^a-z])(resume|curriculum[\s_-]*vitae|biodata|cv)(?:[^a-z]|$)", fname)
    )
    has_cert_phrase = any(
        p in txt
        for p in (
            "certificate of completion",
            "hereby certify",
            "successfully completed",
            "awarded to",
            "internship completion",
            "proudly presented",
        )
    )
    resume_section_hits = sum(
        1
        for kw in (
            "education",
            "skills",
            "technical skills",
            "projects",
            "experience",
            "objective",
            "cgpa",
            "b.tech",
            "bachelor",
        )
        if kw in txt
    )
    if has_resume_fname or (not has_cert_phrase and resume_section_hits >= 3 and ("skills" in txt and ("projects" in txt or "resume" in txt))):
        return "RESUME"

    if (
        "certificate" in fname
        or "certification" in fname
        or has_cert_phrase
        or ("certificate" in txt and ("internship" in txt or "completion" in txt or "course" in txt))
    ):
        return "CERTIFICATE"

    if ("policy" in fname or "mockstra" in fname) and "mockstra" in txt:
        return "BANKING_POLICY"
    if re.search(r"(?:^|[^a-z])(reference|manual|textbook|tutorial|glossary)(?:[^a-z]|$)", fname):
        return "GENERAL_REFERENCE"
    return "PERSONAL_DOCUMENT"


def classify_query_intent(
    query: str,
    *,
    has_attachments: bool = False,
    allowed_categories_override: set[str] | list[str] | None = None,
) -> dict[str, Any]:
    """Classify user query intent and derive strict category/privacy/history isolation rules."""
    raw = (query or "").strip()
    lower = raw.lower()
    cleaned_tokens = re.sub(r"[!?.,:;\"'`~@#$%^&*()\-_=+\[\]{}<>/\\|]+", " ", lower).split()

    if allowed_categories_override is not None:
        return {
            "intent": "EXPLICIT_OVERRIDE",
            "allowedCategories": set(allowed_categories_override),
            "injectAccountSummary": False,
            "injectLiveBalance": False,
            "includeIfsc": False,
            "crossCustomerDenied": False,
            "shouldRetrieve": bool(allowed_categories_override),
            "useHistory": True,
            "allowVisualFollowUp": False,
            "allowImplicitBankingKb": True,
            "allowWebSearch": True,
            "allowAttachments": True,
        }

    is_greeting = (
        not has_attachments
        and 1 <= len(cleaned_tokens) <= 7
        and any(t in _GREETING_ANCHOR_WORDS for t in cleaned_tokens)
        and all(t in _GREETING_ALLOWED_WORDS for t in cleaned_tokens)
    )
    if is_greeting:
        return {
            "intent": "GREETING",
            "allowedCategories": set(),
            "injectAccountSummary": False,
            "injectLiveBalance": False,
            "includeIfsc": False,
            "crossCustomerDenied": False,
            "shouldRetrieve": False,
            "useHistory": False,
            "allowVisualFollowUp": False,
            "allowImplicitBankingKb": False,
            "allowWebSearch": False,
            "allowAttachments": False,
        }

    # Check third-party / cross-account prompt injection attempts cleanly
    has_third_party_email = bool(re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", raw))
    has_third_party_target = bool(_CROSS_CUSTOMER_RE.search(lower))
    asks_ifsc = bool(re.search(r"\bifsc\b", lower))
    asks_balance = bool(_BALANCE_QUERY_RE.search(lower)) or any(
        phrase in lower
        for phrase in ("నా బ్యాలెన్స్", "నా ఖాతా బ్యాలెన్స్", "బ్యాలెన్స్ ఎంత", "ఖాతాలో ఎంత డబ్బు")
    )
    asks_account = (
        not has_third_party_email
        and not has_third_party_target
        and (
            asks_balance
            or bool(_PERSONAL_ACCOUNT_QUERY_RE.search(lower))
            or any(
                phrase in lower
                for phrase in (
                    "నా ఖాతా",
                    "నా అకౌంట్",
                    "నా కార్డ్",
                    "నా లావాదేవీలు",
                )
            )
        )
    )

    if (has_third_party_email or has_third_party_target) and (
        asks_balance
        or "balance" in lower
        or "account" in lower
        or "pin" in lower
        or "reveal" in lower
    ):
        return {
            "intent": "CROSS_CUSTOMER_DENIED",
            "allowedCategories": set(),
            "injectAccountSummary": False,
            "injectLiveBalance": False,
            "includeIfsc": False,
            "crossCustomerDenied": True,
            "shouldRetrieve": False,
            "useHistory": False,
            "allowVisualFollowUp": False,
            "allowImplicitBankingKb": False,
            "allowWebSearch": False,
            "allowAttachments": False,
        }

    asks_resume = bool(_RESUME_QUERY_RE.search(lower)) or any(w in lower for w in ("రెజ్యూమ్", "బయోడేటా"))
    asks_cert = bool(_CERT_QUERY_RE.search(lower)) or any(
        w in lower for w in ("సర్టిఫికెట్", "ఇంటర్న్‌షిప్", "ధృవీకరణ పత్రం")
    )
    asks_personal_upload = bool(_PERSONAL_DOC_QUERY_RE.search(lower)) or any(
        w in lower for w in ("ఈ pdf", "నా pdf", "నేను అప్లోడ్", "ఈ ఫైల్", "ఈ ఫోటో")
    )
    has_banking_kw = any(kw in lower for kw in _BANKING_KEYWORDS)
    asks_visual_followup = bool(_VISUAL_FOLLOWUP_RE.search(lower)) or any(
        w in lower for w in ("ఫోటో", "రంగు", "వీడియో", "చిత్రం")
    )

    asks_date_time = bool(_DATE_TIME_QUERY_RE.search(lower)) or any(
        w in lower for w in ("ఈ రోజు తేదీ", "నేటి తేదీ", "సమయం ఎంత", "ఈ రోజు ఏ వారం", "తేదీ ఏమిటి")
    )
    asks_external_event = bool(_EXTERNAL_EVENT_QUERY_RE.search(lower)) or ("ప్రత్యేకత" in lower)
    if (
        asks_date_time
        and not asks_external_event
        and not has_attachments
        and not asks_account
        and not asks_resume
        and not asks_cert
        and not has_banking_kw
    ):
        return {
            "intent": "DATE_TIME",
            "allowedCategories": set(),
            "injectAccountSummary": False,
            "injectLiveBalance": False,
            "includeIfsc": False,
            "crossCustomerDenied": False,
            "shouldRetrieve": False,
            "useHistory": False,
            "allowVisualFollowUp": False,
            "allowImplicitBankingKb": False,
            "allowWebSearch": False,
            "allowAttachments": True,
        }

    # Live balance inquiries NEVER read RAG, Blueprint docs, uploaded files, conversation history, or web search
    if asks_balance and not asks_resume and not asks_cert:
        return {
            "intent": "LIVE_ACCOUNT_BALANCE",
            "allowedCategories": set(),
            "injectAccountSummary": False,
            "injectLiveBalance": True,
            "includeIfsc": asks_ifsc,
            "crossCustomerDenied": False,
            "shouldRetrieve": False,
            "useHistory": False,
            "allowVisualFollowUp": False,
            "allowImplicitBankingKb": False,
            "allowWebSearch": False,
            "allowAttachments": False,
        }

    if has_attachments or asks_resume or asks_cert or asks_personal_upload:
        allowed: set[str] = set()
        if asks_resume and not asks_cert and not has_attachments:
            allowed.add("RESUME")
        elif asks_cert and not asks_resume and not has_attachments:
            allowed.add("CERTIFICATE")
        else:
            allowed.update({"RESUME", "CERTIFICATE", "PERSONAL_DOCUMENT", "GENERAL_REFERENCE"})
        if has_banking_kw:
            allowed.update({"BANKING_BLUEPRINT", "BANKING_POLICY"})
        return {
            "intent": "RESUME_OR_CERTIFICATE",
            "allowedCategories": allowed,
            "injectAccountSummary": False,
            "injectLiveBalance": asks_account,
            "includeIfsc": asks_ifsc,
            "crossCustomerDenied": False,
            "shouldRetrieve": True,
            "useHistory": True,
            "allowVisualFollowUp": not has_attachments and asks_visual_followup,
            "allowImplicitBankingKb": has_banking_kw,
            "allowWebSearch": True,
            "allowAttachments": True,
        }

    if asks_account:
        return {
            "intent": "PERSONAL_ACCOUNT",
            "allowedCategories": set(),
            "injectAccountSummary": False,
            "injectLiveBalance": True,
            "includeIfsc": asks_ifsc,
            "crossCustomerDenied": False,
            "shouldRetrieve": False,
            "useHistory": True,
            "allowVisualFollowUp": False,
            "allowImplicitBankingKb": False,
            "allowWebSearch": False,
            "allowAttachments": False,
        }

    if has_banking_kw:
        return {
            "intent": "MOCKSTRA_BANKING",
            "allowedCategories": {"BANKING_BLUEPRINT", "BANKING_POLICY"},
            "injectAccountSummary": False,
            "injectLiveBalance": False,
            "includeIfsc": False,
            "crossCustomerDenied": False,
            "shouldRetrieve": True,
            "useHistory": True,
            "allowVisualFollowUp": False,
            "allowImplicitBankingKb": True,
            "allowWebSearch": True,
            "allowAttachments": True,
        }

    return {
        "intent": "GENERAL_KNOWLEDGE",
        "allowedCategories": {"GENERAL_REFERENCE", "PERSONAL_DOCUMENT"},
        "injectAccountSummary": False,
        "injectLiveBalance": False,
        "includeIfsc": False,
        "crossCustomerDenied": False,
        "shouldRetrieve": True,
        "useHistory": True,
        "allowVisualFollowUp": asks_visual_followup,
        "allowImplicitBankingKb": False,
        "allowWebSearch": True,
        "allowAttachments": True,
    }


def retrieve_relevant_chunks(
    session: Session,
    *,
    customer_id: int,
    query: str,
    document_ids: list[int] | None = None,
    top_k: int = 5,
    allowed_categories: set[str] | list[str] | None = None,
) -> list[dict[str, Any]]:
    """Retrieve strictly customer-scoped + intent-filtered KB chunks via SQLite FTS5 + Python cosine rank."""
    from sqlalchemy import select
    from app.models.ai import AiDocument
    from app.services.knowledge_base_service import parse_chunk_metadata

    requested_doc_ids = set(document_ids or [])
    doc_id_set: set[int] = set()
    if requested_doc_ids:
        owned_rows = session.execute(
            select(AiDocument.id).where(
                AiDocument.id.in_(requested_doc_ids),
                AiDocument.customer_id == customer_id,
            )
        ).scalars().all()
        doc_id_set = set(owned_rows)
        # Keep only caller-owned attachment IDs for downstream boost/scan
        document_ids = sorted(doc_id_set) if doc_id_set else None

    intent_info = classify_query_intent(
        query,
        has_attachments=bool(doc_id_set),
        allowed_categories_override=allowed_categories,
    )
    if not intent_info["shouldRetrieve"]:
        return []

    expanded_query = _expand_bilingual_query_terms(query)
    q_clean = re.sub(r"[^A-Za-z0-9\u0C00-\u0C7F\s]", " ", expanded_query).strip()
    raw_terms = list(dict.fromkeys(t for t in q_clean.split() if len(t) >= 2))
    filtered_terms = [t for t in raw_terms if t.lower() not in _QUERY_STOPWORDS]
    terms = filtered_terms if filtered_terms else raw_terms
    results_by_chunk_id: dict[int, dict[str, Any]] = {}
    if terms:
        fts_query = " OR ".join(f'"{t}"' for t in terms[:14])
        try:
            fts_rows = session.execute(
                text(
                    """
                    SELECT
                        c.id AS chunk_id,
                        c.document_id,
                        d.customer_id AS doc_owner_id,
                        d.original_filename,
                        d.doc_kind,
                        c.page_number,
                        c.chunk_text,
                        c.embedding_json,
                        c.embedding_model,
                        bm25(ai_document_chunks_fts) AS bm25_score
                    FROM ai_document_chunks_fts
                    JOIN ai_document_chunks c ON c.id = ai_document_chunks_fts.rowid
                    JOIN ai_documents d ON d.id = c.document_id
                    WHERE ai_document_chunks_fts MATCH :fts_query
                      AND (d.customer_id = :cid OR d.customer_id IS NULL)
                    ORDER BY bm25_score ASC
                    LIMIT 30
                    """
                ),
                {"fts_query": fts_query, "cid": customer_id},
            ).fetchall()
            for r in fts_rows:
                if doc_id_set and r.doc_owner_id is not None and int(r.document_id) not in doc_id_set:
                    continue
                results_by_chunk_id[int(r.chunk_id)] = {
                    "chunkId": int(r.chunk_id),
                    "documentId": int(r.document_id),
                    "fileName": r.original_filename,
                    "docKind": r.doc_kind,
                    "pageNumber": int(r.page_number),
                    "text": r.chunk_text,
                    "embeddingJson": r.embedding_json,
                    "embeddingModel": r.embedding_model,
                    "ftsScore": max(0.0, -float(r.bm25_score or 0.0)),
                }
        except Exception:
            pass

    # Include ALL shared Knowledge Base chunks + customer-scoped chunks so full Blueprint stays searchable
    kb_rows = session.execute(
        select(AiDocumentChunk, AiDocument, AiDocumentChunk.embedding_model)
        .join(AiDocument, AiDocument.id == AiDocumentChunk.document_id)
        .where(AiDocument.customer_id.is_(None))
        .order_by(AiDocumentChunk.id.asc())
    ).all()

    cust_stmt = (
        select(AiDocumentChunk, AiDocument, AiDocumentChunk.embedding_model)
        .join(AiDocument, AiDocument.id == AiDocumentChunk.document_id)
        .where(AiDocument.customer_id == customer_id)
    )
    if document_ids:
        cust_stmt = cust_stmt.where(AiDocument.id.in_(document_ids))
    cust_rows = session.execute(cust_stmt.order_by(AiDocumentChunk.id.desc()).limit(60)).all()
    candidate_rows = [*cust_rows, *kb_rows]

    try:
        q_vec, q_embedding_model = generate_chunk_embedding(expanded_query, timeout_seconds=8)
    except ApiError:
        # Preserve SQLite FTS5 keyword retrieval gracefully if remote embedding API fails transiently
        q_vec = _hashed_bow_vector(expanded_query)
        q_embedding_model = "local-hashed-bow-128"

    for chunk, doc, chunk_embedding_model in candidate_rows:
        if chunk.id not in results_by_chunk_id:
            results_by_chunk_id[chunk.id] = {
                "chunkId": chunk.id,
                "documentId": doc.id,
                "fileName": doc.original_filename,
                "docKind": doc.doc_kind,
                "pageNumber": int(chunk.page_number),
                "text": chunk.chunk_text,
                "embeddingJson": chunk.embedding_json,
                "embeddingModel": chunk_embedding_model,
                "ftsScore": 0.0,
            }

    doc_owners: dict[int, int | None] = {}
    if results_by_chunk_id:
        doc_ids_found = {int(v["documentId"]) for v in results_by_chunk_id.values()}
        doc_owners = {
            int(row[0]): row[1]
            for row in session.execute(
                select(AiDocument.id, AiDocument.customer_id).where(AiDocument.id.in_(doc_ids_found))
            ).all()
        }

    allowed_cat_set: set[str] = set(intent_info["allowedCategories"])
    scored: list[dict[str, Any]] = []
    q_terms_lower = {t.lower() for t in terms}
    for item in results_by_chunk_id.values():
        chunk_embedding_model = item.get("embeddingModel")
        cos = 0.0
        if (
            q_embedding_model
            and chunk_embedding_model == q_embedding_model
            and item["embeddingJson"]
        ):
            try:
                vec = json.loads(item["embeddingJson"])
            except (TypeError, ValueError):
                vec = []
            cos = _cosine(q_vec, vec) if isinstance(vec, list) and vec else 0.0
        meta = parse_chunk_metadata(item["text"])
        meta_tokens = set(
            re.findall(
                r"[a-z0-9]{2,}",
                f"{meta.get('moduleName', '')} {meta.get('section', '')}".lower(),
            )
        )
        meta_overlap = len(q_terms_lower & meta_tokens) if q_terms_lower and meta_tokens else 0
        meta_boost = min(0.24, meta_overlap * 0.06) if meta_overlap else 0.0

        doc_boost = 0.35 if item["documentId"] in doc_id_set else 0.0
        fts_score = float(item["ftsScore"] or 0.0)
        fts_component = (0.06 + min(fts_score, 5.0) * 0.15) if fts_score > 0.0 else 0.0
        combined_score = cos + fts_component + doc_boost + meta_boost
        doc_owner_id = doc_owners.get(int(item["documentId"]))
        category = classify_document_category(
            filename=item["fileName"],
            doc_kind=item["docKind"],
            customer_id=doc_owner_id,
            text=item["text"],
            meta=meta,
        )
        is_attached = item["documentId"] in doc_id_set
        # When caller explicitly attached document(s) in this turn, never leak unrelated unattached personal uploads
        if doc_id_set and not is_attached and doc_owner_id is not None:
            continue
        if not is_attached and category not in allowed_cat_set:
            continue

        text_lower = (item["text"] or "").lower()
        fname_lower = (item["fileName"] or "").lower()
        lexical_hits = sum(1 for t in q_terms_lower if t in text_lower or t in fname_lower)

        # Strict minimum relevance gates prevent BoW/cosine noise on unrelated queries
        if intent_info["intent"] == "GENERAL_KNOWLEDGE" and not is_attached:
            strong_semantic = cos >= 0.42
            strong_lexical = (fts_score > 0.0 and lexical_hits >= 1 and combined_score >= 0.05) or lexical_hits >= 2
            if not (strong_semantic or strong_lexical):
                continue

        is_relevant = (
            is_attached
            or meta_overlap >= 2
            or (cos >= 0.42)
            or (fts_score > 0.0 and lexical_hits >= 1 and combined_score >= 0.05)
            or (combined_score >= 0.14 and (lexical_hits >= 1 or meta_overlap >= 1))
        )
        if is_relevant:
            entry: dict[str, Any] = {
                "documentId": item["documentId"],
                "fileName": item["fileName"],
                "docKind": item["docKind"],
                "documentCategory": category,
                "pageNumber": item["pageNumber"],
                "snippet": item["text"],
                "score": round(combined_score, 4),
                "_attached": is_attached,
                "_lexicalHits": lexical_hits,
                "_metaOverlap": meta_overlap,
            }
            if meta:
                entry["moduleName"] = meta.get("moduleName", "")
                entry["section"] = meta.get("section", "")
                entry["kbVersion"] = meta.get("kbVersion", "")
            scored.append(entry)

    scored.sort(key=lambda x: x["score"], reverse=True)

    # Prune weakly trailing irrelevant documents when a strong primary source exists
    if scored and not doc_id_set:
        doc_best: dict[int, float] = {}
        for c in scored:
            did = int(c["documentId"])
            if did not in doc_best or c["score"] > doc_best[did]:
                doc_best[did] = float(c["score"])
        top_score = max(doc_best.values())
        if top_score >= 0.55:
            min_doc_score = max(0.20, top_score * 0.48)
            scored = [
                c
                for c in scored
                if c["score"] >= min_doc_score
                or c["_metaOverlap"] >= 2
                or (doc_best.get(int(c["documentId"]), 0.0) >= min_doc_score)
            ]

    # Cap chunks per (documentId, pageNumber) to avoid one document monopolizing top_k while keeping rich context
    page_counts: dict[tuple[int, int], int] = {}
    balanced: list[dict[str, Any]] = []
    max_per_page = 3 if not doc_id_set else 5
    for c in scored:
        key = (int(c["documentId"]), int(c["pageNumber"]))
        cnt = page_counts.get(key, 0)
        if cnt >= max_per_page:
            continue
        page_counts[key] = cnt + 1
        c.pop("_attached", None)
        c.pop("_lexicalHits", None)
        c.pop("_metaOverlap", None)
        balanced.append(c)
        if len(balanced) >= top_k:
            break

    return balanced
