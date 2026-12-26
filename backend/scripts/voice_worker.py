"""Isolated local voice worker for Faster-Whisper STT, Piper TTS, and WSL IndicConformer Telugu STT."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WHISPER_ROOT = BACKEND_ROOT / "models" / "whisper"
DEFAULT_PIPER_VOICES_DIR = BACKEND_ROOT / "models" / "piper_voices"
DEFAULT_NEMO_PATH = Path(
    "/home/putth/telugu-voice/models/indicconformer_te/indicconformer_stt_te_hybrid_rnnt_large.nemo"
)

_TELUGU_CHAR_RE = re.compile(r"[\u0c00-\u0c7f]")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")


def _write_meta(meta_path: str | None, payload: dict[str, Any]) -> None:
    encoded = json.dumps(payload, ensure_ascii=False)
    if meta_path:
        Path(meta_path).write_text(encoded, encoding="utf-8")
    else:
        print(encoded, flush=True)


def _normalize_tts_text(text: str) -> str:
    """Strip light Markdown formatting tokens without altering spoken words or Telugu script."""
    cleaned = _MD_LINK_RE.sub(r"\1", text)
    cleaned = cleaned.replace("**", "").replace("__", "").replace("`", "")
    cleaned = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", cleaned)
    cleaned = re.sub(r"(?m)^\s*[-*]\s+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _extract_nemo_text(raw_out: Any) -> str:
    """Extract clean transcript string from NeMo transcribe() return structures."""
    if isinstance(raw_out, str):
        return raw_out.strip()
    if isinstance(raw_out, (list, tuple)):
        if not raw_out:
            return ""
        first = raw_out[0]
        if isinstance(first, (list, tuple)):
            return str(first[0]).strip() if first else ""
        if hasattr(first, "text"):
            return str(first.text).strip()
        return str(first).strip()
    return str(raw_out).strip()


def _ensure_numpy_sctypes_compat() -> None:
    """Restore NumPy 1.x np.sctypes mapping on NumPy 2.x for NeMo 1.23 preprocessing compatibility."""
    import numpy as np

    if not hasattr(np, "sctypes"):
        np.sctypes = {  # type: ignore[attr-defined]
            "int": [np.int8, np.int16, np.int32, np.int64],
            "uint": [np.uint8, np.uint16, np.uint32, np.uint64],
            "float": [np.float16, np.float32, np.float64],
            "complex": [np.complex64, np.complex128],
            "others": [bool, object, bytes, str, np.void],
        }


def _run_faster_whisper(args: argparse.Namespace) -> dict[str, Any]:
    from faster_whisper import WhisperModel

    input_path = Path(args.input).resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f"Audio input not found: {input_path}")

    whisper_root = Path(args.whisper_root or DEFAULT_WHISPER_ROOT).resolve()
    model_name = (args.model or "base").strip()
    lang = (args.language or "").strip() or None

    model = WhisperModel(
        model_name,
        device="cpu",
        compute_type="int8",
        download_root=str(whisper_root),
        local_files_only=not args.allow_download,
    )
    segments, info = model.transcribe(str(input_path), beam_size=5, language=lang)
    transcript = " ".join(seg.text.strip() for seg in segments if seg.text and seg.text.strip()).strip()
    return {
        "ok": True,
        "engine": "faster_whisper",
        "model": model_name,
        "language": getattr(info, "language", None),
        "languageProbability": float(getattr(info, "language_probability", 0.0) or 0.0),
        "text": transcript,
    }


def _resample_audio_16k_mono(src_path: Path, dst_wav: Path) -> None:
    ffmpeg_bin = "/usr/bin/ffmpeg" if Path("/usr/bin/ffmpeg").exists() else "ffmpeg"
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-i",
            str(src_path),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-sample_fmt",
            "s16",
            str(dst_wav),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _load_indicconformer_model(nemo_path: Path, decoder: str):
    _ensure_numpy_sctypes_compat()
    import torch
    import nemo.collections.asr as nemo_asr

    torch.set_num_threads(max(1, min(4, os.cpu_count() or 2)))
    model = nemo_asr.models.ASRModel.restore_from(
        restore_path=str(nemo_path),
        map_location=torch.device("cpu"),
    )
    model.eval()
    if hasattr(model, "cur_decoder"):
        model.cur_decoder = decoder
    return model


def _transcribe_with_indicconformer(model: Any, audio_path: Path) -> str:
    with tempfile.TemporaryDirectory(prefix="indic_stt_") as tmp_dir:
        wav_16k = Path(tmp_dir) / "audio_16k.wav"
        _resample_audio_16k_mono(audio_path, wav_16k)
        try:
            out = model.transcribe([str(wav_16k)], batch_size=1, language_id="te", verbose=False)
        except TypeError:
            out = model.transcribe([str(wav_16k)], batch_size=1)
        return _extract_nemo_text(out)


def _run_indicconformer(args: argparse.Namespace) -> dict[str, Any]:
    input_path = Path(args.input).resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f"Audio input not found: {input_path}")

    nemo_path = Path(args.nemo_path or DEFAULT_NEMO_PATH).resolve()
    if not nemo_path.is_file():
        raise FileNotFoundError(f"IndicConformer .nemo weights not found: {nemo_path}")

    decoder = (args.decoder or "ctc").strip().lower()
    model = _load_indicconformer_model(nemo_path, decoder)
    transcript = _transcribe_with_indicconformer(model, input_path)
    return {
        "ok": True,
        "engine": "indicconformer",
        "decoder": decoder,
        "text": transcript,
    }


def _serve_indicconformer(args: argparse.Namespace) -> None:
    nemo_path = Path(args.nemo_path or DEFAULT_NEMO_PATH).resolve()
    if not nemo_path.is_file():
        raise FileNotFoundError(f"IndicConformer .nemo weights not found: {nemo_path}")

    decoder = (args.decoder or "ctc").strip().lower()
    model = _load_indicconformer_model(nemo_path, decoder)
    infer_lock = threading.Lock()
    max_bytes = 25 * 1024 * 1024

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *log_args: Any) -> None:  # noqa: A003
            return

        def _send_json(self, status: int, data: dict[str, Any]) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self._send_json(200, {"ok": True, "engine": "indicconformer", "ready": True})
                return
            self._send_json(404, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/transcribe":
                self._send_json(404, {"ok": False, "error": "Not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(400, {"ok": False, "error": "Invalid Content-Length"})
                return
            if length <= 0 or length > max_bytes:
                self._send_json(400, {"ok": False, "error": "Invalid audio size"})
                return

            raw_audio = self.rfile.read(length)
            ext = (self.headers.get("X-Audio-Ext") or ".wav").strip()
            if not re.fullmatch(r"\.[a-z0-9]{1,8}", ext):
                ext = ".wav"

            try:
                with tempfile.TemporaryDirectory(prefix="indic_srv_") as tmp_dir:
                    in_path = Path(tmp_dir) / f"input{ext}"
                    in_path.write_bytes(raw_audio)
                    with infer_lock:
                        text = _transcribe_with_indicconformer(model, in_path)
                self._send_json(200, {"ok": True, "engine": "indicconformer", "text": text})
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})

    host = args.host or "127.0.0.1"
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("IndicConformer worker server must bind strictly to loopback.")
    server = HTTPServer((host, int(args.port)), _Handler)
    print(f"IndicConformer server listening on http://{host}:{args.port}", flush=True)
    server.serve_forever()


def _resolve_piper_model(
    voices_dir: Path,
    *,
    is_telugu: bool,
    voice_en: str | None,
    voice_te: str | None,
) -> Path:
    if not voices_dir.is_dir():
        raise FileNotFoundError(f"Piper voices directory not found: {voices_dir}")

    if is_telugu:
        candidates = [
            voice_te or "te_IN-maya-medium.onnx",
            "te_IN-venkatesh-medium.onnx",
            "te_IN-padmavathi-medium.onnx",
            "te_IN-google-medium.onnx",
        ]
        glob_pat = "te_*.onnx"
    else:
        candidates = [voice_en or "en_US-lessac-medium.onnx"]
        glob_pat = "en_*.onnx"

    for name in candidates:
        cand = voices_dir / name
        if cand.is_file() and cand.with_suffix(".onnx.json").is_file():
            return cand

    for cand in sorted(voices_dir.glob(glob_pat)):
        if cand.is_file() and cand.with_suffix(".onnx.json").is_file():
            return cand

    for cand in sorted(voices_dir.glob("*.onnx")):
        if cand.is_file() and cand.with_suffix(".onnx.json").is_file():
            return cand

    raise FileNotFoundError(f"No readable Piper .onnx/.onnx.json voice found in {voices_dir}")


def _run_piper_tts(args: argparse.Namespace) -> dict[str, Any]:
    try:
        from piper_tts import PiperVoice  # type: ignore[import-not-found]
    except ImportError:
        from piper import PiperVoice  # type: ignore[import-not-found]

    text_raw = Path(args.text_file).read_text(encoding="utf-8")
    text = _normalize_tts_text(text_raw) or re.sub(r"\s+", " ", text_raw).strip()
    if not text:
        raise ValueError("TTS text input is empty.")

    voices_dir = Path(args.voices_dir or DEFAULT_PIPER_VOICES_DIR).resolve()
    is_telugu = bool(_TELUGU_CHAR_RE.search(text))
    onnx_path = _resolve_piper_model(
        voices_dir,
        is_telugu=is_telugu,
        voice_en=args.voice_en,
        voice_te=args.voice_te,
    )

    out_wav = Path(args.output).resolve()
    out_wav.parent.mkdir(parents=True, exist_ok=True)

    voice = PiperVoice.load(str(onnx_path))
    with wave.open(str(out_wav), "wb") as wf:
        voice.synthesize_wav(text, wf)

    with wave.open(str(out_wav), "rb") as rf:
        nframes = rf.getnframes()
        framerate = rf.getframerate() or 22050
    dur_sec = max(1, min(180, int(round(nframes / float(framerate)))))

    return {
        "ok": True,
        "engine": "piper",
        "voice": onnx_path.name,
        "language": "te" if is_telugu else "en",
        "mimeType": "audio/wav",
        "durationSec": dur_sec,
        "sampleRate": framerate,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Mockstra Bank local voice STT/TTS worker")
    parser.add_argument("--mode", required=True, choices=["stt", "tts", "serve-indicconformer"])
    parser.add_argument("--engine", default="")
    parser.add_argument("--input", default="")
    parser.add_argument("--text-file", default="")
    parser.add_argument("--output", default="")
    parser.add_argument("--meta-out", default="")
    parser.add_argument("--model", default="base")
    parser.add_argument("--language", default="")
    parser.add_argument("--whisper-root", default="")
    parser.add_argument("--voices-dir", default="")
    parser.add_argument("--voice-en", default="")
    parser.add_argument("--voice-te", default="")
    parser.add_argument("--nemo-path", default="")
    parser.add_argument("--decoder", default="ctc")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--allow-download", action="store_true")
    args = parser.parse_args()

    try:
        if args.mode == "serve-indicconformer":
            _serve_indicconformer(args)
            return 0
        if args.mode == "stt":
            if args.engine == "faster_whisper":
                res = _run_faster_whisper(args)
            elif args.engine == "indicconformer":
                res = _run_indicconformer(args)
            else:
                raise ValueError(f"Unsupported STT worker engine: {args.engine}")
        elif args.mode == "tts":
            if args.engine != "piper":
                raise ValueError(f"Unsupported TTS worker engine: {args.engine}")
            res = _run_piper_tts(args)
        else:
            raise ValueError(f"Unsupported mode: {args.mode}")
        _write_meta(args.meta_out or None, res)
        return 0
    except Exception as exc:
        _write_meta(args.meta_out or None, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        return 1


if __name__ == "__main__":
    sys.exit(main())
