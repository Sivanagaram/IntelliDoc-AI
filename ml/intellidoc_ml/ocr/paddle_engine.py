"""PaddleOCR (3.x, CPU) engine with a lazily created, process-wide cached pipeline."""

from __future__ import annotations

import logging
import os
import threading
from typing import Any

import numpy as np

from intellidoc_ml.contracts import OCRLine, PageImage, PageOCR
from intellidoc_ml.ocr.layout import make_page
from intellidoc_ml.utils.bbox import normalise

log = logging.getLogger(__name__)

_LOCK = threading.Lock()
_ENGINES: dict[str, Any] = {}
_INFER_LOCK = threading.Lock()  # paddle predictors are not guaranteed thread-safe


def paddle_version() -> str:
    try:
        from importlib.metadata import version

        return version("paddleocr")
    except Exception:  # pragma: no cover
        return "unknown"


def engine_name() -> str:
    return f"paddleocr-{paddle_version()}"


def _get_engine(lang: str) -> Any:
    with _LOCK:
        if lang in _ENGINES:
            return _ENGINES[lang]
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        # Windows: torch's DLLs must be loaded before paddle's, otherwise `import torch` later fails
        # with WinError 127 (shm.dll). Import torch first when it is installed.
        import importlib.util

        if importlib.util.find_spec("torch") is not None:
            import torch  # noqa: F401
        from paddleocr import PaddleOCR

        kwargs: dict[str, Any] = {
            "lang": lang,
            "use_doc_orientation_classify": False,
            "use_doc_unwarping": False,
            "use_textline_orientation": False,
            "device": "cpu",
            "enable_mkldnn": os.environ.get("ML_OCR_MKLDNN", "1") != "0",
            "cpu_threads": int(os.environ.get("ML_OCR_CPU_THREADS", str(min(12, os.cpu_count() or 4)))),
        }
        if lang == "en":
            kwargs.pop("lang")
            kwargs["text_detection_model_name"] = "PP-OCRv5_mobile_det"
            kwargs["text_recognition_model_name"] = "en_PP-OCRv5_mobile_rec"
        log.info("loading PaddleOCR (%s)", kwargs)
        engine = PaddleOCR(**kwargs)
        _ENGINES[lang] = engine
        return engine


def _decode(png: bytes) -> np.ndarray:
    import cv2

    arr = np.frombuffer(png, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("could not decode page image")
    return img


def recognize_lines(img_bgr: np.ndarray, lang: str = "en") -> list[OCRLine]:
    engine = _get_engine(lang)
    h, w = img_bgr.shape[:2]
    with _INFER_LOCK:
        results = list(engine.predict(img_bgr))
    lines: list[OCRLine] = []
    for res in results:
        data = res.json.get("res", res.json) if hasattr(res, "json") else dict(res)
        texts = data.get("rec_texts", []) or []
        scores = data.get("rec_scores", []) or []
        polys = data.get("rec_polys", None)
        if polys is None:
            polys = data.get("dt_polys", []) or []
        for text, score, poly in zip(texts, scores, polys, strict=False):
            if not str(text).strip():
                continue
            pts = np.asarray(poly, dtype=float).reshape(-1, 2)
            x0, y0 = float(pts[:, 0].min()), float(pts[:, 1].min())
            x1, y1 = float(pts[:, 0].max()), float(pts[:, 1].max())
            lines.append(OCRLine(text=str(text), bbox=normalise(x0, y0, x1, y1, w, h), confidence=float(score)))
    return lines


def ocr_page(page: PageImage, lang: str = "en") -> PageOCR:
    img = _decode(page.png_bytes)
    lines = recognize_lines(img, lang=lang)
    return make_page(page.page_number, lines, engine=engine_name(), language=lang)
