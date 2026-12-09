"""v2 document classifier (PyTorch): MLP over mean-pooled MiniLM chunk embeddings + 12 layout/keyword features.

Architecture (05-ml-architecture §3): MLP(384+12 -> 256 -> 128 -> n_classes), dropout 0.2, label smoothing 0.05,
AdamW, early stopping on validation macro-F1, temperature scaling for calibration.
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from intellidoc_ml.contracts import DOC_TYPES

log = logging.getLogger(__name__)

MODEL_NAME = "doc-classifier"
VERSION = "2.0.0"
SEED = 2024
MAX_CHARS = 12000  # ~ first 3 pages
MAX_CHUNKS = 8
CHUNK_TOKENS = 256

KEYWORDS: dict[str, str] = {
    "kw_invoice": r"\b(invoice|bill\s+to|amount\s+due|tax\s+invoice)\b",
    "kw_agreement": r"\b(agreement|hereby|whereas|governed\s+by|party|parties)\b",
    "kw_statement": r"\b(statement|opening\s+balance|closing\s+balance|withdrawal|deposit)\b",
    "kw_receipt": r"\b(receipt|cash|change|thank\s+you|visa|mastercard)\b",
    "kw_po": r"\b(purchase\s+order|p\.?o\.?\s*(no|number|#)|ship\s+to|delivery\s+date)\b",
    "kw_claim": r"\b(claim|policy|insured|incident|loss)\b",
    "kw_id": r"\b(passport|licen[cs]e|date\s+of\s+birth|dob|nationality|expiry|expires)\b",
    "kw_letter": r"\b(dear|sincerely|regards|yours\s+faithfully)\b",
}
FEATURE_NAMES: list[str] = ["has_table", "n_money", "n_dates", "log_lines", "digit_ratio", "has_iban", *KEYWORDS]
_MONEY = re.compile(r"(?:[$€£₹]|\b(?:USD|EUR|GBP|INR)\b)\s?\d|\b\d{1,3}(?:,\d{3})*\.\d{2}\b")
_DATE = re.compile(
    r"\b\d{1,4}[-/.]\d{1,2}[-/.]\d{2,4}\b|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d", re.I
)
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}")


def layout_features(text: str) -> np.ndarray:
    t = text[:MAX_CHARS]
    lines = [ln for ln in t.split("\n") if ln.strip()]
    table_rows = sum(1 for ln in lines if len(re.split(r"\s{2,}", ln.strip())) >= 3 and re.search(r"\d", ln))
    low = t.lower()
    feats = [
        1.0 if table_rows >= 2 else 0.0,
        math.log1p(len(_MONEY.findall(t))),
        math.log1p(len(_DATE.findall(t))),
        math.log1p(len(lines)),
        sum(ch.isdigit() for ch in t) / max(1, len(t)),
        1.0 if _IBAN.search(t) else 0.0,
    ]
    feats += [math.log1p(len(re.findall(rx, low))) for rx in KEYWORDS.values()]
    return np.asarray(feats, dtype=np.float32)


def text_chunks(text: str) -> list[str]:
    """Same chunking for training text and DocumentText.full_text(): rows packed into <= 256 approx-tokens."""
    from intellidoc_ml.embeddings.chunker import count_tokens

    chunks: list[str] = []
    cur: list[str] = []
    n = 0
    for line in text[:MAX_CHARS].split("\n"):
        if not line.strip():
            continue
        t = count_tokens(line)
        if cur and n + t > CHUNK_TOKENS:
            chunks.append("\n".join(cur))
            cur, n = [], 0
            if len(chunks) >= MAX_CHUNKS:
                break
        cur.append(line)
        n += t
    if cur and len(chunks) < MAX_CHUNKS:
        chunks.append("\n".join(cur))
    return chunks or [" "]


def doc_vectors(texts: Sequence[str], batch_size: int = 64) -> np.ndarray:
    """Mean-pooled, re-normalised MiniLM embeddings of each text's chunks."""
    from intellidoc_ml.embeddings.encoder import get_encoder

    enc = get_encoder()
    owners: list[int] = []
    flat: list[str] = []
    for i, t in enumerate(texts):
        for c in text_chunks(t):
            owners.append(i)
            flat.append(c)
    vecs = enc.encode(flat, batch_size=batch_size)
    out = np.zeros((len(texts), vecs.shape[1]), dtype=np.float32)
    counts = np.zeros(len(texts), dtype=np.float32)
    np.add.at(out, np.asarray(owners), vecs)
    np.add.at(counts, np.asarray(owners), 1.0)
    out /= np.maximum(counts, 1.0)[:, None]
    out /= np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-8)
    return out


def featurize(texts: Sequence[str]) -> np.ndarray:
    emb = doc_vectors(texts)
    lay = np.stack([layout_features(t) for t in texts])
    return np.hstack([emb, lay]).astype(np.float32)


def _build(in_dim: int, n_classes: int) -> Any:
    import torch.nn as nn

    return nn.Sequential(
        nn.Linear(in_dim, 256), nn.GELU(), nn.Dropout(0.2),
        nn.Linear(256, 128), nn.GELU(), nn.Dropout(0.2),
        nn.Linear(128, n_classes),
    )  # fmt: skip


def _fit_temperature(logits: Any, y: Any) -> float:
    import torch

    log_t = torch.zeros(1, requires_grad=True)
    opt = torch.optim.LBFGS([log_t], lr=0.1, max_iter=200)
    nll = torch.nn.CrossEntropyLoss()

    def closure() -> Any:
        opt.zero_grad()
        loss = nll(logits / log_t.exp(), y)
        loss.backward()
        return loss

    opt.step(closure)
    return float(log_t.exp().item())


def train(
    out_dir: Path, n_per_class: int = 450, seed: int = 13, epochs: int = 80, patience: int = 10
) -> dict[str, Any]:
    """Train v2 on the SAME synthetic data + held-out split as v1 and compare both on it."""
    import torch
    from sklearn.metrics import classification_report, f1_score
    from sklearn.model_selection import train_test_split

    from intellidoc_ml.classification.sklearn_baseline import SklearnDocClassifier, expected_calibration_error
    from intellidoc_ml.synth.documents import generate

    t0 = time.time()
    torch.manual_seed(SEED)
    np.random.seed(SEED)
    texts, labels = generate(n_per_class, seed=seed)
    idx = np.arange(len(texts))
    tr_idx, te_idx = train_test_split(idx, test_size=0.2, stratify=labels, random_state=seed)  # == v1 split
    classes = list(DOC_TYPES)
    y = np.array([classes.index(lbl) for lbl in labels])
    log.info("featurising %d documents (MiniLM chunk embeddings)...", len(texts))
    x = featurize(texts)
    tr_in, va_in = train_test_split(tr_idx, test_size=0.1, stratify=y[tr_idx], random_state=SEED)
    mean, std = x[tr_in].mean(0), x[tr_in].std(0) + 1e-6
    xn = (x - mean) / std
    model = _build(x.shape[1], len(classes))
    opt = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
    loss_fn = torch.nn.CrossEntropyLoss(label_smoothing=0.05)
    xt, yt = torch.tensor(xn[tr_in]), torch.tensor(y[tr_in])
    xv, yv = torch.tensor(xn[va_in]), torch.tensor(y[va_in])
    best_f1, best_state, bad, used_epochs = -1.0, None, 0, 0
    for ep in range(epochs):
        model.train()
        perm = torch.randperm(len(tr_in))
        for b in range(0, len(tr_in), 64):
            bi = perm[b : b + 64]
            opt.zero_grad()
            loss_fn(model(xt[bi]), yt[bi]).backward()
            opt.step()
        model.eval()
        with torch.no_grad():
            f1 = f1_score(y[va_in], model(xv).argmax(1).numpy(), average="macro")
        used_epochs = ep + 1
        if f1 > best_f1 + 1e-6:
            best_f1, best_state, bad = f1, {k: v.clone() for k, v in model.state_dict().items()}, 0
        else:
            bad += 1
            if bad >= patience:
                break
    assert best_state is not None
    model.load_state_dict(best_state)
    model.eval()
    with torch.no_grad():
        temperature = _fit_temperature(model(xv), yv)
        logits_te = model(torch.tensor(xn[te_idx]))
        p_raw = torch.softmax(logits_te, 1).numpy()
        p_te = torch.softmax(logits_te / temperature, 1).numpy()
    y_te = y[te_idx]
    pred = p_te.argmax(1)

    # fresh-seed heavy-noise set (same recipe as v1's metrics)
    t_hard, l_hard = generate(max(40, n_per_class // 5), seed=seed + 1000, noise=(0.08, 0.15))
    with torch.no_grad():
        ph = model(torch.tensor((featurize(t_hard) - mean) / std)).argmax(1).numpy()
    yh = np.array([classes.index(lbl) for lbl in l_hard])

    v2 = {
        "macro_f1": round(float(f1_score(y_te, pred, average="macro")), 4),
        "accuracy": round(float((pred == y_te).mean()), 4),
        "ece": round(expected_calibration_error(p_te, y_te), 4),
        "ece_before_temperature": round(expected_calibration_error(p_raw, y_te), 4),
        "macro_f1_heavy_noise_fresh_seed": round(float(f1_score(yh, ph, average="macro")), 4),
    }
    # v1 on exactly the same held-out split and heavy-noise set
    v1_metrics: dict[str, Any] = {}
    v1_dir = out_dir.parent / "1.0.0"
    if (v1_dir / "model.joblib").exists():
        v1 = SklearnDocClassifier(v1_dir)
        p1 = np.array([[v1.predict_proba(texts[i])[c] for c in classes] for i in te_idx])
        p1h = np.array([[v1.predict_proba(t)[c] for c in classes] for t in t_hard]).argmax(1)
        v1_metrics = {
            "macro_f1": round(float(f1_score(y_te, p1.argmax(1), average="macro")), 4),
            "accuracy": round(float((p1.argmax(1) == y_te).mean()), 4),
            "ece": round(expected_calibration_error(p1, y_te), 4),
            "macro_f1_heavy_noise_fresh_seed": round(float(f1_score(yh, p1h, average="macro")), 4),
        }
    v2_wins = bool(v1_metrics) and v2["macro_f1"] >= v1_metrics["macro_f1"] and v2["ece"] <= v1_metrics["ece"]
    default_version = VERSION if (v2_wins or not v1_metrics) else "1.0.0"
    metrics: dict[str, Any] = {
        "model": MODEL_NAME, "version": VERSION, "framework": f"pytorch {torch.__version__}",
        "encoder": "sentence-transformers/all-MiniLM-L6-v2 (frozen, mean-pooled over <=8 chunks)",
        "features": FEATURE_NAMES, "n_train": len(tr_in), "n_val": len(va_in), "n_test": len(te_idx),
        **v2, "temperature": round(temperature, 4), "epochs_trained": used_epochs,
        "per_class": classification_report(y_te, pred, target_names=classes, output_dict=True, zero_division=0),
        "comparison_vs_v1_same_split": {"v1": v1_metrics, "v2": v2, "v2_at_least_as_good_on_f1_and_ece": v2_wins},
        "default_active_version": default_version,
        "train_seconds": round(time.time() - t0, 1),
        "data": "synthetic (intellidoc_ml.synth.documents), identical generator/seed/split to v1",
    }  # fmt: skip
    out_dir.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": model.state_dict(), "in_dim": int(x.shape[1]), "classes": classes,
                "mean": mean.tolist(), "std": std.tolist(), "temperature": temperature, "version": VERSION},
               out_dir / "model.pt")  # fmt: skip
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    (out_dir / "config.json").write_text(json.dumps({
        "arch": "MLP(384+12->256->128->9), GELU, dropout 0.2", "label_smoothing": 0.05,
        "optimizer": "AdamW(1e-3, wd 1e-4)",
        "batch": 64, "max_epochs": epochs, "patience": patience, "early_stopping": "val macro-F1 (10% of train)",
        "calibration": "temperature scaling (LBFGS on val NLL)", "seed": SEED, "data_seed": seed,
        "n_per_class": n_per_class, "max_chunks": MAX_CHUNKS, "chunk_tokens": CHUNK_TOKENS}, indent=2))  # fmt: skip
    (out_dir / "model_card.md").write_text(_card(metrics), encoding="utf-8")
    (out_dir.parent / "ACTIVE").write_text(default_version + "\n", encoding="utf-8")
    log.info("trained %s %s: %s; default active -> %s", MODEL_NAME, VERSION, v2, default_version)
    return metrics


def _card(m: dict[str, Any]) -> str:
    c = m["comparison_vs_v1_same_split"]
    v1, v2 = c["v1"], c["v2"]
    rows = "\n".join(
        f"| {k} | {v1.get(k, 'n/a')} | {v2[k]} |"
        for k in ("macro_f1", "accuracy", "ece", "macro_f1_heavy_noise_fresh_seed")
    )
    return f"""# Model card: {MODEL_NAME} {VERSION} (PyTorch)

**Model:** MLP(384 + 12 → 256 → 128 → 9) over mean-pooled, frozen all-MiniLM-L6-v2 embeddings of the first
≤8 chunks plus 12 layout/keyword features ({", ".join(FEATURE_NAMES)}). Label smoothing 0.05, AdamW,
early stopping on val macro-F1 ({m["epochs_trained"]} epochs), temperature scaling T={m["temperature"]}.
**Data:** {m["data"]}. {m["n_train"]} train / {m["n_val"]} val / {m["n_test"]} held-out.

## v1 vs v2 on the same held-out split
| metric | v1 (TF-IDF+LR) | v2 (MLP) |
|---|---|---|
{rows}

ECE before temperature scaling: {v2["ece_before_temperature"]}.
v2 at least as good on macro-F1 AND ECE: **{c["v2_at_least_as_good_on_f1_and_ece"]}**, so the default active version is
**{m["default_active_version"]}** (written to `../ACTIVE`; override with `reload_model` or `ML_CLASSIFIER_VERSION`).

## Limitations
Synthetic English-dominant training data only; real-world accuracy will be lower. Needs the MiniLM encoder
(≈25 s first load). Inference ≈ 50-100 ms per document on CPU.
"""


class TorchDocClassifier:
    def __init__(self, artefact_dir: Path) -> None:
        import torch

        b = torch.load(artefact_dir / "model.pt", map_location="cpu", weights_only=True)
        self.classes: list[str] = list(b["classes"])
        self.model = _build(int(b["in_dim"]), len(self.classes))
        self.model.load_state_dict(b["state_dict"])
        self.model.eval()
        self.mean = np.asarray(b["mean"], dtype=np.float32)
        self.std = np.asarray(b["std"], dtype=np.float32)
        self.temperature = float(b["temperature"])
        self.version: str = str(b.get("version", artefact_dir.name))
        self.artefact_dir = artefact_dir

    def predict_proba(self, text: str) -> dict[str, float]:
        import torch

        x = (featurize([text]) - self.mean) / self.std
        with torch.no_grad():
            p = torch.softmax(self.model(torch.tensor(x, dtype=torch.float32)) / self.temperature, 1)[0].numpy()
        out = {c: 0.0 for c in DOC_TYPES}
        for c, v in zip(self.classes, p, strict=True):
            out[c] = round(float(v), 6)
        return out
