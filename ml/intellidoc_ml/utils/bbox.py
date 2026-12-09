"""Bounding-box helpers. All boxes are normalised (x0, y0, x1, y1) in 0..1, origin top-left."""

from __future__ import annotations

from collections.abc import Iterable

from intellidoc_ml.contracts import BBox


def clamp01(v: float) -> float:
    return 0.0 if v < 0.0 else 1.0 if v > 1.0 else float(v)


def normalise(x0: float, y0: float, x1: float, y1: float, width: float, height: float) -> BBox:
    if width <= 0 or height <= 0:
        return (0.0, 0.0, 0.0, 0.0)
    xa, xb = sorted((x0, x1))
    ya, yb = sorted((y0, y1))
    return (
        round(clamp01(xa / width), 5),
        round(clamp01(ya / height), 5),
        round(clamp01(xb / width), 5),
        round(clamp01(yb / height), 5),
    )


def union(boxes: Iterable[BBox | None]) -> BBox | None:
    bs = [b for b in boxes if b is not None]
    if not bs:
        return None
    return (
        min(b[0] for b in bs),
        min(b[1] for b in bs),
        max(b[2] for b in bs),
        max(b[3] for b in bs),
    )


def height(b: BBox) -> float:
    return max(0.0, b[3] - b[1])


def width(b: BBox) -> float:
    return max(0.0, b[2] - b[0])


def y_center(b: BBox) -> float:
    return (b[1] + b[3]) / 2.0


def x_overlap(a: BBox, b: BBox) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0]))


def y_overlap(a: BBox, b: BBox) -> float:
    return max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def x_slice(b: BBox, frac_start: float, frac_end: float) -> BBox:
    """Approximate the bbox of a substring by slicing the line box horizontally."""
    w = b[2] - b[0]
    fs, fe = clamp01(frac_start), clamp01(frac_end)
    return (round(b[0] + w * fs, 5), b[1], round(b[0] + w * max(fe, fs), 5), b[3])
