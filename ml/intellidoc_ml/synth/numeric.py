"""Synthetic numeric feature rows (normal + injected anomalies) for training the anomaly detector."""

from __future__ import annotations

import math

import numpy as np

from intellidoc_ml.risk.features import FEATURES

TAX_RATES = [0.0, 0.05, 0.07, 0.075, 0.08, 0.1, 0.12, 0.18, 0.2]
DUE_DAYS = [0, 7, 14, 15, 30, 30, 30, 30, 45, 60, 60, 90]


def _normal_invoice(rng: np.random.Generator, n: int) -> np.ndarray:
    total = rng.lognormal(7.2, 1.1, n)
    rows = np.column_stack(
        [
            np.log1p(total),
            np.clip(rng.normal(0, 1, n), -3, 3),
            (rng.random(n) < 0.04).astype(float),
            np.array(rng.choice(DUE_DAYS, n), dtype=float) + rng.integers(-2, 3, n),
            np.clip(rng.poisson(4, n) + 1, 1, 25).astype(float),
            np.array(rng.choice(TAX_RATES, n)) + rng.normal(0, 0.002, n),
            (rng.random(n) < 0.03).astype(float),
            np.clip(rng.beta(30, 1.2, n), 0.7, 1.0),
            np.where(rng.random(n) < 0.95, 0.0, rng.uniform(0, 0.002, n)),
            np.where(rng.random(n) < 0.9, 0.0, rng.uniform(0, 0.01, n)),
        ]
    )
    return rows


def _anomalous_invoice(rng: np.random.Generator, n: int) -> np.ndarray:
    rows = _normal_invoice(rng, n)
    for r in rows:
        for j in rng.choice(10, size=int(rng.integers(1, 4)), replace=False):
            if j == 0:
                r[0] = math.log1p(math.expm1(r[0]) * rng.uniform(15, 80))
            elif j == 1:
                r[1] = rng.choice([-1, 1]) * rng.uniform(4, 9)
            elif j == 2:
                r[2] = 1.0
                r[1] = max(r[1], rng.uniform(1.5, 3))
            elif j == 3:
                r[3] = rng.choice([rng.uniform(-60, -1), rng.uniform(150, 365)])
            elif j == 4:
                r[4] = rng.uniform(40, 120)
            elif j == 5:
                r[5] = rng.uniform(0.3, 0.9)
            elif j == 6:
                r[6] = 1.0
                r[0] = math.log1p(rng.choice([5000, 10000, 25000, 50000]))
            elif j == 7:
                r[7] = rng.uniform(0.3, 0.6)
            elif j == 8:
                r[8] = rng.uniform(0.03, 0.5)
            else:
                r[9] = rng.uniform(0.05, 0.6)
    return rows


def _normal_bank(rng: np.random.Generator, n: int) -> np.ndarray:
    opening = rng.lognormal(8.5, 1.2, n)
    n_tx = np.clip(rng.poisson(18, n), 3, 80).astype(float)
    credits = opening * rng.uniform(0.05, 0.8, n)
    debits = credits * rng.uniform(0.6, 1.3, n)
    closing = opening + credits - debits
    rows = np.column_stack(
        [
            np.log1p(opening),
            np.sign(closing) * np.log1p(np.abs(closing)),
            n_tx,
            np.log1p(credits),
            np.log1p(debits),
            np.where(rng.random(n) < 0.95, 0.0, rng.uniform(0, 0.0005, n)),
            rng.uniform(2, 6, n) * np.sqrt(n_tx / 18),
            (closing < 0).astype(float),
            np.clip(rng.beta(30, 1.2, n), 0.7, 1.0),
        ]
    )
    return rows


def _anomalous_bank(rng: np.random.Generator, n: int) -> np.ndarray:
    rows = _normal_bank(rng, n)
    for r in rows:
        for j in rng.choice(5, size=int(rng.integers(1, 3)), replace=False):
            if j == 0:
                r[5] = rng.uniform(0.02, 0.6)
            elif j == 1:
                r[6] = rng.uniform(15, 60)
            elif j == 2:
                r[4] = r[3] + rng.uniform(1.5, 3.5)
                r[7] = 1.0
            elif j == 3:
                r[8] = rng.uniform(0.3, 0.6)
            else:
                r[3] = r[0] + rng.uniform(1.5, 3)
    return rows


def generate(doc_type: str, n_normal: int, n_anomalous: int, seed: int = 7) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    if doc_type in ("invoice", "purchase_order"):
        x_n, x_a = _normal_invoice(rng, n_normal), _anomalous_invoice(rng, n_anomalous)
        if doc_type == "purchase_order":  # POs: delivery lead times and fewer tax-free lines
            x_n[:, 3] = np.abs(x_n[:, 3]) + 7
    else:
        x_n, x_a = _normal_bank(rng, n_normal), _anomalous_bank(rng, n_anomalous)
    assert x_n.shape[1] == len(FEATURES[doc_type])
    x = np.vstack([x_n, x_a]) if n_anomalous else x_n
    y = np.concatenate([np.zeros(n_normal), np.ones(n_anomalous)])
    return x.astype(np.float64), y
