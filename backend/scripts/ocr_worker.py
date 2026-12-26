"""Isolated PaddleOCR worker script executed inside backend/.venv_ocr.

Directs PaddleX and HuggingFace caches to user-writable directories under
LOCALAPPDATA (never touching restricted user-profile caches) and disables
PaddlePaddle 3.3 PIR/oneDNN paths that raise ConvertPirAttribute2RuntimeAttribute
on Windows CPU hosts.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import traceback
from pathlib import Path
from typing import Any


def _configure_safe_environment() -> tuple[str, str]:
    local_app_data = (
        os.environ.get("LOCALAPPDATA")
        or os.environ.get("TEMP")
        or str(Path.home() / "AppData" / "Local")
    )
    paddlex_cache = (
        os.environ.get("PADDLE_PDX_CACHE_HOME")
        or str(Path(local_app_data) / "mockstra_paddlex_cache")
    )
    hf_cache = (
        os.environ.get("HF_HOME")
        or str(Path(local_app_data) / "mockstra_hf_cache")
    )
    Path(paddlex_cache).mkdir(parents=True, exist_ok=True)
    Path(hf_cache).mkdir(parents=True, exist_ok=True)

    os.environ["PADDLE_PDX_CACHE_HOME"] = paddlex_cache
    os.environ["HF_HOME"] = hf_cache
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    os.environ.setdefault("FLAGS_enable_pir_api", "0")
    os.environ.setdefault("FLAGS_use_mkldnn", "0")
    return paddlex_cache, hf_cache


_PADDLEX_CACHE, _HF_CACHE = _configure_safe_environment()

import numpy as np  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

DEFAULT_OCR_VERSION = "PP-OCRv4"


def _build_ocr_engine(ocr_version: str | None = None):
    from paddleocr import PaddleOCR

    chosen_version = (ocr_version or os.environ.get("PADDLEOCR_VERSION") or DEFAULT_OCR_VERSION).strip()
    kwargs: dict[str, Any] = {
        "enable_mkldnn": False,
        "cpu_threads": min(8, max(2, os.cpu_count() or 4)),
        "use_doc_orientation_classify": False,
        "use_doc_unwarping": False,
        "use_textline_orientation": False,
        "text_det_limit_side_len": 960,
        "text_det_limit_type": "max",
        "lang": "en",
    }
    if chosen_version and chosen_version.lower() != "default":
        kwargs["ocr_version"] = chosen_version
    return PaddleOCR(**kwargs)


def _extract_lines_from_predict_result(results: Any) -> tuple[list[str], float | None]:
    lines: list[str] = []
    scores: list[float] = []
    for item in results or []:
        rec_texts = item.get("rec_texts") if hasattr(item, "get") else None
        rec_scores = item.get("rec_scores") if hasattr(item, "get") else None
        if isinstance(rec_texts, list):
            for idx, text_val in enumerate(rec_texts):
                cleaned = str(text_val or "").strip()
                if cleaned:
                    lines.append(cleaned)
                    if isinstance(rec_scores, list) and idx < len(rec_scores):
                        try:
                            scores.append(float(rec_scores[idx]))
                        except (TypeError, ValueError):
                            pass
    avg_score = round(sum(scores) / len(scores), 4) if scores else None
    return lines, avg_score


def _pil_to_bgr_array(pil_img: Image.Image, max_side: int = 1600) -> np.ndarray:
    transposed = ImageOps.exif_transpose(pil_img)
    rgb = transposed.convert("RGB")
    w, h = rgb.size
    longest = max(w, h)
    if longest > max_side > 0:
        ratio = max_side / float(longest)
        rgb = rgb.resize(
            (max(1, int(round(w * ratio))), max(1, int(round(h * ratio)))),
            Image.Resampling.LANCZOS,
        )
    arr = np.asarray(rgb, dtype=np.uint8)
    # PaddleX/OpenCV expects BGR ordering for numpy arrays
    return np.ascontiguousarray(arr[:, :, ::-1])


def run_image_ocr(ocr_engine: Any, image_path: Path) -> dict[str, Any]:
    with Image.open(image_path) as img:
        img.load()
        bgr = _pil_to_bgr_array(img)
    with contextlib.redirect_stdout(sys.stderr):
        results = ocr_engine.predict(bgr)
    lines, avg_conf = _extract_lines_from_predict_result(results)
    return {
        "ok": True,
        "engine": "paddleocr",
        "kind": "image",
        "pages": [
            {
                "page": 1,
                "text": "\n".join(lines),
                "lines": lines,
                "avgConfidence": avg_conf,
            }
        ],
    }


def run_pdf_ocr(
    ocr_engine: Any,
    pdf_path: Path,
    *,
    page_numbers: list[int] | None = None,
    target_max_side: int = 1280,
) -> dict[str, Any]:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf_path))
    pages_out: list[dict[str, Any]] = []
    try:
        total_pages = len(doc)
        selected = (
            [p for p in page_numbers if 1 <= p <= total_pages]
            if page_numbers
            else list(range(1, total_pages + 1))
        )
        for page_num in selected:
            page = doc[page_num - 1]
            try:
                width, height = page.get_size()
                longest = max(float(width), float(height), 1.0)
                scale = min(2.0, max(1.0, float(target_max_side) / longest))
                bitmap = page.render(scale=scale)
                pil_img = bitmap.to_pil()
                bgr = _pil_to_bgr_array(pil_img, max_side=max(target_max_side, 1600))
                with contextlib.redirect_stdout(sys.stderr):
                    results = ocr_engine.predict(bgr)
                lines, avg_conf = _extract_lines_from_predict_result(results)
                pages_out.append(
                    {
                        "page": page_num,
                        "text": "\n".join(lines),
                        "lines": lines,
                        "avgConfidence": avg_conf,
                    }
                )
            finally:
                page.close()
    finally:
        doc.close()

    return {
        "ok": True,
        "engine": "paddleocr",
        "kind": "pdf",
        "pageCount": len(pages_out),
        "pages": pages_out,
    }


def _handle_request(ocr_engine: Any, req: dict[str, Any]) -> dict[str, Any]:
    raw_path = str(req.get("path") or "").strip()
    if not raw_path:
        return {"ok": False, "error": "missing_path"}
    target = Path(raw_path)
    if not target.is_file():
        return {"ok": False, "error": "file_not_found"}
    kind = str(req.get("kind") or "").strip().lower()
    if not kind:
        kind = "pdf" if target.suffix.lower() == ".pdf" else "image"
    if kind == "pdf":
        raw_pages = req.get("pages")
        page_nums = (
            [int(p) for p in raw_pages if isinstance(p, int) or str(p).isdigit()]
            if isinstance(raw_pages, list)
            else None
        )
        return run_pdf_ocr(ocr_engine, target, page_numbers=page_nums)
    return run_image_ocr(ocr_engine, target)


def _emit_json(stdout_stream: Any, payload: dict[str, Any]) -> None:
    stdout_stream.write(json.dumps(payload) + "\n")
    stdout_stream.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mockstra Bank isolated PaddleOCR worker")
    parser.add_argument("--check", action="store_true", help="Verify runtime imports and cache directories")
    parser.add_argument("--init-check", action="store_true", help="Verify PaddleOCR model load")
    parser.add_argument("--input", type=str, help="Path to image or PDF file")
    parser.add_argument("--kind", choices=["image", "pdf"], default=None)
    parser.add_argument("--pages", type=str, default="", help="Comma-separated 1-indexed PDF pages")
    parser.add_argument("--ocr-version", type=str, default=os.environ.get("PADDLEOCR_VERSION", DEFAULT_OCR_VERSION))
    parser.add_argument("--serve", action="store_true", help="Run persistent JSONL stdin/stdout worker")
    args = parser.parse_args(argv)

    json_out = sys.stdout

    if args.check:
        try:
            with contextlib.redirect_stdout(sys.stderr):
                import paddleocr  # noqa: F401
                import pypdfium2  # noqa: F401

            _emit_json(
                json_out,
                {
                    "ok": True,
                    "engine": "paddleocr",
                    "paddleOcrVersion": getattr(paddleocr, "__version__", "unknown"),
                    "ocrModelVersion": (args.ocr_version or DEFAULT_OCR_VERSION).strip(),
                    "paddlexCache": _PADDLEX_CACHE,
                    "hfCache": _HF_CACHE,
                },
            )
            return 0
        except Exception as exc:
            _emit_json(json_out, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            return 1

    ocr_version = args.ocr_version.strip() or DEFAULT_OCR_VERSION
    try:
        with contextlib.redirect_stdout(sys.stderr):
            ocr_engine = _build_ocr_engine(ocr_version=ocr_version)
    except Exception as exc:
        _emit_json(
            json_out,
            {
                "ok": False,
                "error": f"init_failed: {type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(),
            },
        )
        return 1

    if args.init_check:
        _emit_json(
            json_out,
            {
                "ok": True,
                "engine": "paddleocr",
                "ocrModelVersion": ocr_version,
                "paddlexCache": _PADDLEX_CACHE,
            },
        )
        return 0

    if args.serve:
        _emit_json(json_out, {"ok": True, "ready": True, "engine": "paddleocr", "ocrModelVersion": ocr_version})
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
                if req.get("cmd") == "quit":
                    _emit_json(json_out, {"ok": True, "bye": True})
                    return 0
                resp = _handle_request(ocr_engine, req)
            except Exception as exc:
                resp = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            _emit_json(json_out, resp)
        return 0

    if not args.input:
        _emit_json(json_out, {"ok": False, "error": "missing_input_argument"})
        return 2

    page_nums = (
        [int(tok) for tok in args.pages.split(",") if tok.strip().isdigit()]
        if args.pages.strip()
        else None
    )
    try:
        resp = _handle_request(
            ocr_engine,
            {"path": args.input, "kind": args.kind, "pages": page_nums},
        )
        _emit_json(json_out, resp)
        return 0 if resp.get("ok") else 1
    except Exception as exc:
        _emit_json(
            json_out,
            {
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(),
            },
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
