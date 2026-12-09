"""Clause-risk text model: frozen sentence-transformer embeddings -> PyTorch multi-label MLP head.

Linear(dim->256) -> GELU -> Dropout(0.2) -> Linear(256->K), BCEWithLogits with pos_weight. Per-label decision
thresholds are tuned on a validation split for precision >= 0.8.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from intellidoc_ml.config import get_settings
from intellidoc_ml.contracts import DocumentText
from intellidoc_ml.synth.clauses import LABELS

log = logging.getLogger(__name__)
MODEL_NAME = "clause-risk"
VERSION = "1.0.0"
SEED = 1234
SEVERITY = {
    "unlimited_liability": ("high", 1.0),
    "data_transfer": ("high", 0.8),
    "penalty": ("medium", 0.7),
    "auto_renewal": ("medium", 0.6),
    "non_compete": ("medium", 0.6),
    "unusual_payment_terms": ("medium", 0.6),
    "exclusivity": ("medium", 0.5),
    "termination_for_convenience": ("low", 0.4),
}
TITLES = {
    "auto_renewal": "Automatic renewal clause",
    "unlimited_liability": "Unlimited liability clause",
    "penalty": "Penalty / liquidated damages clause",
    "exclusivity": "Exclusivity clause",
    "non_compete": "Non-compete / non-solicit clause",
    "data_transfer": "Unrestricted data transfer clause",
    "termination_for_convenience": "Termination for convenience clause",
    "unusual_payment_terms": "Unusual payment terms",
}
_LOCK = threading.Lock()
_MODEL: TextRiskModel | None = None


def artefact_dir(version: str | None = None) -> Path:
    if version is None:
        from intellidoc_ml import model_store

        version = model_store.active_version(MODEL_NAME)
    return get_settings().models_dir / MODEL_NAME / version


def _build_head(dim: int, k: int) -> Any:
    import torch.nn as nn

    return nn.Sequential(nn.Linear(dim, 256), nn.GELU(), nn.Dropout(0.2), nn.Linear(256, k))


def train(out_dir: Path | None = None, epochs: int = 80) -> dict[str, Any]:
    import torch
    from sklearn.metrics import f1_score, precision_score, recall_score
    from sklearn.model_selection import train_test_split

    from intellidoc_ml.embeddings.encoder import get_encoder
    from intellidoc_ml.synth.clauses import generate

    out_dir = out_dir or artefact_dir(VERSION)
    t0 = time.time()
    torch.manual_seed(SEED)
    np.random.seed(SEED)
    texts, labels = generate()
    enc = get_encoder()
    x = enc.encode(texts)
    y = np.array(labels, dtype=np.float32)
    idx = np.arange(len(texts))
    tr, rest = train_test_split(idx, test_size=0.3, random_state=SEED, stratify=y.argmax(1) + y.sum(1).astype(int) * 10)
    va, te = train_test_split(rest, test_size=0.5, random_state=SEED)
    head = _build_head(x.shape[1], len(LABELS))
    pos = y[tr].sum(0)
    pos_weight = torch.tensor((len(tr) - pos) / np.maximum(pos, 1), dtype=torch.float32)
    loss_fn = torch.nn.BCEWithLogitsLoss(pos_weight=pos_weight)
    opt = torch.optim.AdamW(head.parameters(), lr=2e-3, weight_decay=1e-4)
    xt, yt = torch.tensor(x[tr]), torch.tensor(y[tr])
    xv = torch.tensor(x[va])
    best_f1, best_state = -1.0, None
    for _ in range(epochs):
        head.train()
        perm = torch.randperm(len(tr))
        for b in range(0, len(tr), 64):
            bi = perm[b : b + 64]
            opt.zero_grad()
            loss = loss_fn(head(xt[bi]), yt[bi])
            loss.backward()
            opt.step()
        head.eval()
        with torch.no_grad():
            pv = torch.sigmoid(head(xv)).numpy()
        f1 = f1_score(y[va], (pv >= 0.5).astype(int), average="macro", zero_division=0)
        if f1 > best_f1:
            best_f1, best_state = f1, {k: v.clone() for k, v in head.state_dict().items()}
    assert best_state is not None
    head.load_state_dict(best_state)
    head.eval()
    with torch.no_grad():
        pv = torch.sigmoid(head(xv)).numpy()
        pt = torch.sigmoid(head(torch.tensor(x[te]))).numpy()
    thresholds: dict[str, float] = {}
    for j, lab in enumerate(LABELS):  # best-F1 threshold in [0.5, 0.95] subject to precision >= 0.8 on validation
        chosen, best = 0.5, -1.0
        for th in np.arange(0.5, 0.951, 0.025):
            pred = pv[:, j] >= th
            if not pred.sum() or precision_score(y[va][:, j], pred, zero_division=0) < 0.8:
                continue
            f1v = f1_score(y[va][:, j], pred, zero_division=0)
            if f1v > best + 1e-9:
                chosen, best = float(round(th, 3)), f1v
        thresholds[lab] = chosen
    th_arr = np.array([thresholds[lab] for lab in LABELS])
    pred_te = (pt >= th_arr).astype(int)
    per_label = {
        lab: {
            "precision": round(float(precision_score(y[te][:, j], pred_te[:, j], zero_division=0)), 4),
            "recall": round(float(recall_score(y[te][:, j], pred_te[:, j], zero_division=0)), 4),
            "f1": round(float(f1_score(y[te][:, j], pred_te[:, j], zero_division=0)), 4),
            "threshold": thresholds[lab],
        }
        for j, lab in enumerate(LABELS)
    }
    metrics = {
        "model": MODEL_NAME,
        "version": VERSION,
        "framework": f"pytorch {torch.__version__}",
        "encoder": enc.model_name,
        "labels": list(LABELS),
        "n_train": len(tr),
        "n_val": len(va),
        "n_test": len(te),
        "macro_f1": round(float(f1_score(y[te], pred_te, average="macro", zero_division=0)), 4),
        "micro_f1": round(float(f1_score(y[te], pred_te, average="micro", zero_division=0)), 4),
        "per_label": per_label,
        "train_seconds": round(time.time() - t0, 1),
        "data": "synthetic clauses (intellidoc_ml.synth.clauses)",
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": head.state_dict(), "dim": int(x.shape[1]), "labels": list(LABELS)}, out_dir / "head.pt")
    (out_dir / "thresholds.json").write_text(json.dumps(thresholds, indent=2))
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2))
    (out_dir / "config.json").write_text(
        json.dumps(
            {
                "epochs": epochs,
                "lr": 2e-3,
                "batch": 64,
                "seed": SEED,
                "arch": "Linear(dim,256)-GELU-Dropout(0.2)-Linear(256,K)",
            },
            indent=2,
        )
    )
    (out_dir / "model_card.md").write_text(
        f"# Model card: {MODEL_NAME} {VERSION}\n\nMulti-label clause risk classifier over frozen `{enc.model_name}` "
        f"embeddings. Labels: {', '.join(LABELS)}.\n\nHeld-out macro-F1 {metrics['macro_f1']}, micro-F1 "
        f"{metrics['micro_f1']} (synthetic). Thresholds per label tuned on validation for precision >= 0.8.\n\n"
        "Limitations: trained on template-generated clauses only (no CUAD yet); expect lower recall on real legal "
        "drafting. Used as one component of the risk score, never alone.\n"
    )
    log.info("trained %s macro-F1 %.4f", MODEL_NAME, metrics["macro_f1"])
    return metrics


@dataclass(frozen=True)
class ClauseHit:
    label: str
    probability: float
    clause: str
    start: int  # global offset in DocumentText.full_text()
    end: int


class TextRiskModel:
    def __init__(self, d: Path) -> None:
        import torch

        bundle = torch.load(d / "head.pt", map_location="cpu", weights_only=True)
        self.labels: list[str] = list(bundle["labels"])
        self.head = _build_head(int(bundle["dim"]), len(self.labels))
        self.head.load_state_dict(bundle["state_dict"])
        self.head.eval()
        self.thresholds: dict[str, float] = json.loads((d / "thresholds.json").read_text())
        self.version = d.name

    def predict(self, clauses: list[str]) -> np.ndarray:
        import torch

        from intellidoc_ml.embeddings.encoder import get_encoder

        if not clauses:
            return np.zeros((0, len(self.labels)), dtype=np.float32)
        x = torch.tensor(get_encoder().encode(clauses))
        with torch.no_grad():
            return torch.sigmoid(self.head(x)).numpy()

    def analyse(self, text: DocumentText) -> list[ClauseHit]:
        segs = segment_clauses(text.full_text())
        probs = self.predict([s[0] for s in segs])
        hits: list[ClauseHit] = []
        for (clause, s, e), p in zip(segs, probs, strict=True):
            for j, lab in enumerate(self.labels):
                if p[j] >= self.thresholds.get(lab, 0.5):
                    hits.append(ClauseHit(lab, round(float(p[j]), 4), clause, s, e))
        return hits


_SENT_SPLIT = re.compile(r"(?<=[.;])\s+(?=[A-Z(])|\n\s*\n|\n(?=\s*(?:\d+(?:\.\d+)*\.?|Section|ARTICLE)\s+[A-Z])")


def segment_clauses(full: str, min_chars: int = 25) -> list[tuple[str, int, int]]:
    """Split text into sentence-level clauses with global offsets (headings stay attached to their sentence)."""
    out: list[tuple[str, int, int]] = []
    pos = 0
    for m in list(_SENT_SPLIT.finditer(full)) + [None]:
        end = m.start() if m is not None else len(full)
        seg = full[pos:end]
        stripped = seg.strip()
        if (
            len(stripped) >= min_chars
            and re.search(r"[a-z]{3}", stripped)
            and len(re.findall(r"[A-Za-z]{2,}", stripped)) >= 6
        ):
            lead = len(seg) - len(seg.lstrip())
            out.append((" ".join(stripped.split()), pos + lead, pos + lead + len(stripped)))
        pos = m.end() if m is not None else len(full)
    return out


def get_text_model() -> TextRiskModel:
    global _MODEL
    with _LOCK:
        if _MODEL is None:
            d = artefact_dir()
            if not (d / "head.pt").exists():
                if d.name != VERSION:
                    raise ValueError(f"active clause-risk version {d.name} has no artefact at {d}")
                log.warning("clause-risk artefact missing at %s; training now (~1 min)", d)
                train(d)
            _MODEL = TextRiskModel(d)
        return _MODEL


def reload(version: str) -> None:
    """Load ``version`` fully, then swap under the lock (in-flight calls keep the old model)."""
    global _MODEL
    from intellidoc_ml import model_store

    d = model_store.require_artefact(MODEL_NAME, version)
    new = TextRiskModel(d)
    with _LOCK:
        _MODEL = new
        model_store.set_active(MODEL_NAME, version)
