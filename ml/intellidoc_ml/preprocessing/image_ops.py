"""Image decoding and cleanup (OpenCV): grayscale, deskew, denoise, contrast-adaptive threshold."""

from __future__ import annotations

import io
import logging
from typing import Any

import numpy as np

from intellidoc_ml.contracts import PageImage

log = logging.getLogger(__name__)

MAX_SIDE = 3000  # keep OCR latency bounded


def decode_images(data: bytes) -> list[np.ndarray]:
    """Decode PNG/JPG/TIFF (multi-page) bytes into RGB uint8 arrays."""
    from PIL import Image, ImageSequence

    frames: list[np.ndarray] = []
    with Image.open(io.BytesIO(data)) as im:
        for frame in ImageSequence.Iterator(im):
            frames.append(np.array(frame.convert("RGB")))
    return frames


def estimate_skew(gray: np.ndarray) -> float:
    """Skew angle in degrees (positive = counter-clockwise text) from text-pixel minAreaRect."""
    import cv2

    inv = cv2.bitwise_not(gray)
    thr = cv2.threshold(inv, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]
    # join characters into line blobs, then use Hough-free minAreaRect per blob (median of angles)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(15, gray.shape[1] // 60), 3))
    dil = cv2.dilate(thr, kernel, iterations=1)
    contours, _ = cv2.findContours(dil, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    angles: list[float] = []
    weights: list[float] = []
    for c in contours:
        (_, _), (w, h), ang = cv2.minAreaRect(c)
        if w < h:
            w, h = h, w
            ang = ang - 90
        if w < gray.shape[1] * 0.08 or h <= 0 or w / h < 4:
            continue
        if ang < -45:
            ang += 90
        if ang > 45:
            ang -= 90
        angles.append(float(ang))
        weights.append(float(w))
    if not angles:
        return 0.0
    order = np.argsort(angles)
    a = np.array(angles)[order]
    wts = np.array(weights)[order]
    cum = np.cumsum(wts)
    return float(a[int(np.searchsorted(cum, cum[-1] / 2))])


def rotate(img: np.ndarray, angle: float) -> np.ndarray:
    import cv2

    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def clean_image(rgb: np.ndarray) -> tuple[np.ndarray, dict[str, Any]]:
    """Return a cleaned grayscale image and a dict describing what was done."""
    import cv2

    info: dict[str, Any] = {}
    h, w = rgb.shape[:2]
    scale = min(1.0, MAX_SIDE / max(h, w))
    if scale < 1.0:
        rgb = cv2.resize(rgb, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        info["resized"] = scale
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    angle = estimate_skew(gray)
    if 0.3 <= abs(angle) <= 15:
        gray = rotate(gray, angle)
        info["deskew_deg"] = round(angle, 2)
    noise = float(np.std(cv2.Laplacian(gray, cv2.CV_64F)))
    if noise > 25:
        gray = cv2.fastNlMeansDenoising(gray, None, h=12, templateWindowSize=7, searchWindowSize=21)
        info["denoised"] = True
    contrast = float(np.percentile(gray, 95) - np.percentile(gray, 5))
    if contrast < 80:
        gray = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15)
        info["thresholded"] = True
    return gray, info


def images_to_pages(data: bytes, dpi: int = 200) -> list[PageImage]:
    import cv2

    pages: list[PageImage] = []
    for i, rgb in enumerate(decode_images(data)):
        gray, info = clean_image(rgb)
        ok, enc = cv2.imencode(".png", gray)
        if not ok:
            raise ValueError("failed to encode page image")
        log.debug("page %d cleanup: %s", i + 1, info)
        pages.append(
            PageImage(
                page_number=i + 1,
                width_px=int(gray.shape[1]),
                height_px=int(gray.shape[0]),
                dpi=dpi,
                png_bytes=enc.tobytes(),
            )
        )
    return pages
