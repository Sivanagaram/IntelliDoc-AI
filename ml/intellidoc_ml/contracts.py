"""Frozen ML <-> backend contract for IntelliDoc AI.

Owned by the coordinator (A0). ml-engineer IMPLEMENTS these; backend-engineer CALLS them.
Changing anything here requires a change request in docs/change-requests/.

This module must stay dependency-light (stdlib + numpy only) so the backend can import it
without the heavy ML stack installed.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

BBox = tuple[float, float, float, float]  # normalised 0..1, origin top-left: (x0, y0, x1, y1)

DOC_TYPES: tuple[str, ...] = (
    "invoice", "contract", "bank_statement", "id_document", "purchase_order",
    "insurance_claim", "receipt", "letter", "other",
)
RISK_LEVELS: tuple[str, ...] = ("low", "medium", "high", "critical")


# --------------------------------------------------------------------------- preprocessing / OCR
@dataclass(frozen=True)
class PageImage:
    page_number: int                 # 1-based
    width_px: int
    height_px: int
    dpi: int
    png_bytes: bytes                 # rendered page image (backend stores it)
    native_text: str | None = None   # text layer if the PDF/DOCX has one
    native_lines: tuple["OCRLine", ...] = ()  # native text lines with bboxes, if available


@dataclass(frozen=True)
class OCRLine:
    text: str
    bbox: BBox
    confidence: float


@dataclass(frozen=True)
class OCRBlock:
    type: str                        # text | title | table | list | figure
    bbox: BBox
    lines: tuple[OCRLine, ...]


@dataclass(frozen=True)
class PageOCR:
    page_number: int
    text: str
    blocks: tuple[OCRBlock, ...]
    confidence: float
    engine: str                      # e.g. "paddleocr-3.x" | "native"
    language: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "blocks": [
                {"type": b.type, "bbox": list(b.bbox),
                 "lines": [{"text": l.text, "bbox": list(l.bbox), "confidence": l.confidence} for l in b.lines]}
                for b in self.blocks
            ]
        }


@dataclass(frozen=True)
class DocumentText:
    pages: tuple[PageOCR, ...]

    PAGE_SEP = "\n\f\n"

    def full_text(self) -> str:
        return self.PAGE_SEP.join(p.text for p in self.pages)


# --------------------------------------------------------------------------- classification / NLP
@dataclass(frozen=True)
class ClassificationResult:
    doc_type: str                    # one of DOC_TYPES
    confidence: float                # calibrated probability of doc_type
    probabilities: dict[str, float]
    model_name: str
    model_version: str


@dataclass(frozen=True)
class EntityResult:
    label: str                       # PERSON, ORG, DATE, MONEY, GPE, IBAN, EMAIL, PHONE, CARD, ...
    text: str
    normalized: str | None
    page_number: int
    char_start: int                  # offsets within that page's text
    char_end: int
    bbox: BBox | None
    confidence: float
    is_pii: bool
    source: str                      # spacy | rule


@dataclass(frozen=True)
class FieldSchema:
    key: str
    label: str
    type: str                        # string | number | date | money | line_items
    required: bool


@dataclass(frozen=True)
class FieldResult:
    key: str
    value: Any                       # str | float | ISO date str | list[dict] for line_items | None
    value_type: str                  # matches FieldSchema.type
    page_number: int | None
    bbox: BBox | None
    confidence: float


# --------------------------------------------------------------------------- embeddings / search
@dataclass(frozen=True)
class Chunk:
    index: int
    page_number: int
    text: str
    token_count: int
    bbox: BBox | None


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    document_id: str
    filename: str
    page_number: int
    text: str
    bbox: BBox | None
    score: float


# --------------------------------------------------------------------------- risk
class HistoryLookup(Protocol):
    """Implemented by the backend; gives the risk engine access to org history."""
    def field_occurrences(self, key: str, value: Any) -> list[str]: ...            # other document ids
    def vendor_amount_stats(self, vendor: str) -> dict[str, float] | None: ...     # {"mean","std","n"}
    def vendor_bank_accounts(self, vendor: str) -> set[str]: ...                   # IBANs seen before
    def numeric_history(self, doc_type: str, limit: int = 2000) -> list[dict[str, Any]]: ...  # past feature rows
    def near_duplicates(self, threshold: float = 0.97) -> list[tuple[str, float]]: ...       # (doc_id, cosine)


@dataclass(frozen=True)
class RiskContext:
    doc_type: str
    text: DocumentText
    fields: dict[str, FieldResult]
    entities: tuple[EntityResult, ...]
    history: HistoryLookup
    org_settings: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Finding:
    code: str
    title: str
    category: str                    # fraud | compliance | financial | pii | contractual | quality
    severity: str                    # one of RISK_LEVELS
    source: str                      # rule | anomaly_model | text_model
    score: float                     # contribution 0..100
    evidence: tuple[dict[str, Any], ...]  # {text, page_number, bbox, field_key?, related_document_id?}
    explanation: str


@dataclass(frozen=True)
class RiskResult:
    score: float                     # 0..100
    level: str                       # one of RISK_LEVELS
    component_scores: dict[str, float]   # {"rules":..,"anomaly":..,"text_model":..}
    findings: tuple[Finding, ...]
    model_versions: dict[str, str]


# --------------------------------------------------------------------------- generative AI
@dataclass(frozen=True)
class SummaryResult:
    content: str
    key_points: tuple[str, ...]
    provider: str                    # gemini | openai | extractive
    model: str
    prompt_version: str
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class AnswerResult:
    content: str                     # contains [n] markers referencing citations
    citations: tuple[RetrievedChunk, ...]   # citations[n-1] is marker [n]
    provider: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None


# --------------------------------------------------------------------------- the facade
@runtime_checkable
class MLService(Protocol):
    """Single entrypoint the backend uses. Obtain via `intellidoc_ml.service.get_ml_service()`.

    All methods are synchronous and CPU-bound; the backend runs them in a thread pool.
    Heavy models load lazily on first use and are cached for the process lifetime.
    """

    # preprocessing + OCR
    def preprocess(self, data: bytes, mime_type: str) -> list[PageImage]: ...
    def ocr_page(self, page: PageImage) -> PageOCR: ...           # uses native text when present

    # classification + extraction
    def classify(self, text: DocumentText) -> ClassificationResult: ...
    def extract_entities(self, text: DocumentText) -> list[EntityResult]: ...
    def field_schemas(self) -> dict[str, list[FieldSchema]]: ...  # keyed by doc_type
    def extract_fields(self, doc_type: str, text: DocumentText,
                       entities: Sequence[EntityResult]) -> list[FieldResult]: ...

    # embeddings + vector store (one FAISS index per org under ML_DATA_DIR/faiss/)
    @property
    def embedding_model(self) -> str: ...
    @property
    def embedding_dim(self) -> int: ...
    def chunk(self, text: DocumentText) -> list[Chunk]: ...
    def embed(self, texts: Sequence[str]) -> Any: ...              # np.ndarray float32 (n, dim), L2-normalised
    def index_add(self, org_id: str, ids: Sequence[int], vectors: Any) -> None: ...
    def index_remove(self, org_id: str, ids: Sequence[int]) -> None: ...
    def index_search(self, org_id: str, query_vector: Any, k: int,
                     allow_ids: set[int] | None = None) -> list[tuple[int, float]]: ...

    # risk
    def default_risk_rules(self) -> list[dict[str, Any]]: ...      # seed rules {code,name,category,applies_to,severity,weight,definition}
    def validate_rule(self, definition: dict[str, Any]) -> list[str]: ...   # error messages; empty = valid
    def assess_risk(self, ctx: RiskContext, rules: Sequence[dict[str, Any]]) -> RiskResult: ...

    # generative AI (Gemini/OpenAI per settings; falls back to provider="extractive" when no key)
    # `redact` (v1.1): ML owns PII redaction. None/True -> redact PII before sending to an EXTERNAL provider
    # (gemini/openai) and re-hydrate the output; False -> never redact (org setting redact_pii=false).
    # The local extractive provider never redacts. Callers pass RAW text, never pre-redacted text.
    def summarize(self, text: DocumentText, fields: dict[str, FieldResult],
                  risk: RiskResult | None, provider: str | None = None,
                  redact: bool | None = None) -> SummaryResult: ...
    def answer(self, question: str, chunks: Sequence[RetrievedChunk],
               history: Sequence[tuple[str, str]] = (), provider: str | None = None,
               redact: bool | None = None) -> AnswerResult: ...
    def answer_stream(self, question: str, chunks: Sequence[RetrievedChunk],
                      history: Sequence[tuple[str, str]] = (), provider: str | None = None,
                      redact: bool | None = None) -> Iterator[str]: ...
    def explain_finding(self, finding: dict[str, Any], provider: str | None = None,
                        redact: bool | None = None) -> str: ...
    def redact(self, text: str, entities: Sequence[EntityResult]) -> str: ...
    def resolve_provider(self, requested: str | None) -> str: ...   # v1.1: name actually used ("extractive" w/o key)

    # model info for the registry (name, task, version, framework, metrics, artifact_uri)
    def model_inventory(self) -> list[dict[str, Any]]: ...
    # v1.1: hot-reload a model after an admin activates a version in the registry. Thread-safe; in-flight calls
    # finish on the old model. Raises ValueError for an unknown name or a version whose artefact is missing.
    def reload_model(self, name: str, version: str) -> None: ...


ProgressFn = Callable[[int, str], None]
