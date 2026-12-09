"""The MLService facade: the only entrypoint the backend uses. Obtain it with ``get_ml_service()``.

All heavy dependencies are imported lazily inside methods, so importing this module is cheap.
Thread-safety: model loading is guarded by locks; PaddleOCR inference is serialised by a lock; spaCy,
sentence-transformers, sklearn and torch inference are safe to call concurrently; FAISS writes take a
per-org thread lock plus a cross-process file lock.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from intellidoc_ml.config import get_settings
from intellidoc_ml.contracts import AnswerResult as _AnswerResult
from intellidoc_ml.contracts import (
    Chunk,
    ClassificationResult,
    DocumentText,
    EntityResult,
    FieldResult,
    FieldSchema,
    PageImage,
    PageOCR,
    RetrievedChunk,
    RiskContext,
    RiskResult,
    SummaryResult,
)

log = logging.getLogger(__name__)

# model_inventory() task values == DB enum model_task (docs/architecture/03-database-schema.md) + 'ocr'
MODEL_TASKS: tuple[str, ...] = ("classifier", "ner", "anomaly", "text_risk", "embedding", "ocr")


class IntelliDocMLService:
    """Concrete implementation of ``intellidoc_ml.contracts.MLService``."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self._store: Any = None
        self._store_lock = threading.Lock()

    # ------------------------------------------------------------------ preprocessing + OCR
    def preprocess(self, data: bytes, mime_type: str) -> list[PageImage]:
        from intellidoc_ml.preprocessing import preprocess

        return preprocess(data, mime_type, dpi=self.settings.pdf_dpi)

    def ocr_page(self, page: PageImage) -> PageOCR:
        from intellidoc_ml.ocr import ocr_page

        return ocr_page(page, lang=self.settings.ocr_lang)

    # ------------------------------------------------------------------ classification + extraction
    def classify(self, text: DocumentText) -> ClassificationResult:
        from intellidoc_ml.classification.predictor import classify

        return classify(text)

    def extract_entities(self, text: DocumentText) -> list[EntityResult]:
        from intellidoc_ml.nlp.spacy_pipeline import extract_entities

        return extract_entities(text)

    def field_schemas(self) -> dict[str, list[FieldSchema]]:
        from intellidoc_ml.nlp.field_extractors import field_schemas

        return field_schemas()

    def extract_fields(self, doc_type: str, text: DocumentText, entities: Sequence[EntityResult]) -> list[FieldResult]:
        from intellidoc_ml.nlp.field_extractors import extract_fields

        return extract_fields(doc_type, text, entities)

    # ------------------------------------------------------------------ embeddings + vector store
    @property
    def embedding_model(self) -> str:
        return self.settings.embedding_model

    @property
    def embedding_dim(self) -> int:
        from intellidoc_ml.embeddings.encoder import get_encoder

        return get_encoder().dim

    def chunk(self, text: DocumentText) -> list[Chunk]:
        from intellidoc_ml.embeddings.chunker import chunk_document

        return chunk_document(text)

    def embed(self, texts: Sequence[str]) -> Any:
        from intellidoc_ml.embeddings.encoder import get_encoder

        return get_encoder().encode(list(texts))

    def embed_query(self, text: str) -> Any:
        """Convenience (not in the Protocol): encode a search query (adds 'query:' prefix for e5 models)."""
        from intellidoc_ml.embeddings.encoder import get_encoder

        return get_encoder().encode([text], kind="query")[0]

    def _vector_store(self) -> Any:
        with self._store_lock:
            if self._store is None:
                from intellidoc_ml.vector.faiss_store import FaissStore

                self._store = FaissStore(self.settings.faiss_dir, dim=self.embedding_dim)
            return self._store

    def index_add(self, org_id: str, ids: Sequence[int], vectors: Any) -> None:
        self._vector_store().add(org_id, ids, vectors)

    def index_remove(self, org_id: str, ids: Sequence[int]) -> None:
        self._vector_store().remove(org_id, ids)

    def index_search(
        self, org_id: str, query_vector: Any, k: int, allow_ids: set[int] | None = None
    ) -> list[tuple[int, float]]:
        return self._vector_store().search(org_id, query_vector, k, allow_ids)  # type: ignore[no-any-return]

    # ------------------------------------------------------------------ risk
    def default_risk_rules(self) -> list[dict[str, Any]]:
        import copy

        from intellidoc_ml.risk.scorer import default_rules

        return copy.deepcopy(default_rules())

    def validate_rule(self, definition: dict[str, Any]) -> list[str]:
        from intellidoc_ml.risk.rules.engine import validate_rule

        return validate_rule(definition)

    def assess_risk(self, ctx: RiskContext, rules: Sequence[dict[str, Any]]) -> RiskResult:
        from intellidoc_ml.risk.scorer import assess

        return assess(ctx, rules)

    def risk_features(self, ctx: RiskContext) -> dict[str, float] | None:
        """Convenience (not in the Protocol): the anomaly feature row to persist for numeric_history()."""
        from intellidoc_ml.risk.features import extract_features

        confs = [p.confidence for p in ctx.text.pages if p.text.strip()] or [0.0]
        vendor = ctx.fields.get("vendor_name")
        stats = None
        if vendor is not None and vendor.value:
            try:
                stats = ctx.history.vendor_amount_stats(str(vendor.value))
            except Exception:
                stats = None
        return extract_features(ctx.doc_type, dict(ctx.fields), sum(confs) / len(confs), stats)

    # ------------------------------------------------------------------ generative AI
    def summarize(
        self,
        text: DocumentText,
        fields: dict[str, FieldResult],
        risk: RiskResult | None,
        provider: str | None = None,
        redact: bool | None = None,
    ) -> SummaryResult:
        from intellidoc_ml.genai.rag import summarize

        return summarize(text, fields, risk, provider, redact=redact)

    def answer(
        self,
        question: str,
        chunks: Sequence[RetrievedChunk],
        history: Sequence[tuple[str, str]] = (),
        provider: str | None = None,
        redact: bool | None = None,
    ) -> _AnswerResult:
        from intellidoc_ml.genai.rag import answer

        return answer(question, chunks, history, provider, redact=redact)

    def answer_stream(
        self,
        question: str,
        chunks: Sequence[RetrievedChunk],
        history: Sequence[tuple[str, str]] = (),
        provider: str | None = None,
        redact: bool | None = None,
    ) -> Iterator[str]:
        from intellidoc_ml.genai.rag import answer_stream

        return answer_stream(question, chunks, history, provider, redact=redact)

    def explain_finding(self, finding: dict[str, Any], provider: str | None = None, redact: bool | None = None) -> str:
        from intellidoc_ml.genai.rag import explain_finding

        return explain_finding(finding, provider, redact=redact)

    def redact(self, text: str, entities: Sequence[EntityResult]) -> str:
        from intellidoc_ml.genai.redaction import redact

        return redact(text, entities)

    def resolve_provider(self, requested: str | None) -> str:
        """Provider name that would actually be used: gemini | openai | extractive (no key configured)."""
        from intellidoc_ml.genai.providers import resolve_name

        return resolve_name(requested)

    # ------------------------------------------------------------------ hot reload
    def reload_model(self, name: str, version: str) -> None:
        """Hot-reload a trained model version (doc-classifier | anomaly-iforest | clause-risk).

        The new version is fully loaded first and then swapped in under the model's lock; calls already in
        flight finish on the old object. Raises ValueError for an unknown name or a missing/incomplete artefact.
        The selection is per process (call it in every worker, e.g. on the models.activated event and at start-up).
        """
        from intellidoc_ml import model_store

        if name not in model_store.RELOADABLE:
            raise ValueError(f"unknown model {name!r}; reloadable models: {', '.join(model_store.RELOADABLE)}")
        model_store.require_artefact(name, version)
        if name == "doc-classifier":
            from intellidoc_ml.classification import predictor

            predictor.reload(version)
        elif name == "anomaly-iforest":
            from intellidoc_ml.risk import anomaly

            anomaly.reload(version)
        else:
            from intellidoc_ml.risk import text_risk_model

            text_risk_model.reload(version)

    def active_model_versions(self) -> dict[str, str]:
        """Convenience (not in the Protocol): the version each reloadable model serves now."""
        from intellidoc_ml import model_store

        return {n: model_store.active_version(n) for n in model_store.RELOADABLE}

    # ------------------------------------------------------------------ model inventory
    def model_inventory(self) -> list[dict[str, Any]]:
        from importlib.metadata import PackageNotFoundError, version

        def ver(pkg: str) -> str:
            try:
                return version(pkg)
            except PackageNotFoundError:
                return "not-installed"

        from intellidoc_ml import model_store

        models_dir = self.settings.models_dir
        out: list[dict[str, Any]] = []

        def trained(name: str, task: str, framework_default: str) -> None:
            root = models_dir / name
            if not root.exists():
                return
            for d in sorted(
                p for p in root.iterdir() if (p / "metrics.json").exists() and model_store.is_complete(name, p)
            ):
                m: dict[str, Any] = json.loads((d / "metrics.json").read_text())
                out.append(
                    {
                        "name": name,
                        "task": task,
                        "version": d.name,
                        "framework": m.get("framework", framework_default),
                        "metrics": _metric_summary(m),
                        "artifact_uri": d.resolve().as_uri(),
                        "is_active": d.name == model_store.active_version(name),
                    }
                )

        from intellidoc_ml.embeddings.encoder import KNOWN_DIMS

        trained("doc-classifier", "classifier", "scikit-learn")
        trained("anomaly-iforest", "anomaly", "scikit-learn")
        trained("clause-risk", "text_risk", "pytorch")
        out.append(
            {
                "name": self.settings.embedding_model,
                "task": "embedding",
                "version": "pretrained",
                "framework": f"sentence-transformers {ver('sentence-transformers')}",
                "metrics": {"dim": KNOWN_DIMS.get(self.settings.embedding_model)},
                "artifact_uri": self.settings.hf_cache_dir.resolve().as_uri(),
            }
        )
        spacy_model_ver = ver("en_core_web_sm")
        out.append(
            {
                "name": "en_core_web_sm",
                "task": "ner",
                "version": spacy_model_ver,
                "framework": f"spacy {ver('spacy')} + rule patterns",
                "metrics": {"installed": spacy_model_ver != "not-installed"},
                "artifact_uri": "pip://en_core_web_sm",
            }
        )
        out.append(
            {
                "name": "PP-OCRv5_mobile (det) + en_PP-OCRv5_mobile_rec",
                "task": "ocr",
                "version": ver("paddleocr"),
                "framework": f"paddlepaddle {ver('paddlepaddle')}",
                "metrics": {},
                "artifact_uri": (Path.home() / ".paddlex" / "official_models").as_uri(),
            }
        )
        return out


def _metric_summary(m: dict[str, Any]) -> dict[str, Any]:
    keep = (
        "macro_f1",
        "accuracy",
        "ece",
        "macro_f1_heavy_noise_fresh_seed",
        "micro_f1",
        "roc_auc_mean",
        "n_train",
        "n_test",
    )
    s = {k: m[k] for k in keep if k in m}
    if "per_doc_type" in m:
        s["per_doc_type"] = {
            k: {kk: v[kk] for kk in ("roc_auc", "precision_at_60", "recall_at_60")}
            for k, v in m["per_doc_type"].items()
        }
    if "per_label" in m:
        s["per_label_f1"] = {k: v["f1"] for k, v in m["per_label"].items()}
    return s


_SERVICE: IntelliDocMLService | None = None
_SERVICE_LOCK = threading.Lock()


def get_ml_service() -> IntelliDocMLService:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None:
            _SERVICE = IntelliDocMLService()
        return _SERVICE


def warmup(ocr: bool = True) -> None:
    """Optional: pre-load all models (call from a worker start-up hook to avoid first-request latency)."""
    import numpy as np

    from intellidoc_ml.contracts import OCRBlock, OCRLine

    svc = get_ml_service()
    line = OCRLine("Invoice INV-1 total $10.00 due 2026-01-01", (0.1, 0.1, 0.9, 0.12), 1.0)
    doc = DocumentText((PageOCR(1, line.text, (OCRBlock("text", line.bbox, (line,)),), 1.0, "native"),))
    svc.classify(doc)
    svc.extract_entities(doc)
    svc.embed(["warmup"])
    from intellidoc_ml.risk.anomaly import _global
    from intellidoc_ml.risk.text_risk_model import get_text_model

    _global()
    get_text_model()
    if ocr:
        import cv2

        from intellidoc_ml.ocr.paddle_engine import recognize_lines

        img = np.full((200, 600, 3), 255, np.uint8)
        cv2.putText(img, "WARMUP 123", (20, 120), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 3)
        recognize_lines(img, svc.settings.ocr_lang)
