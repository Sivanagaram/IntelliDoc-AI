# 05 — ML Module Architecture

The ML layer is the standalone package `ml/intellidoc_ml`. It has **no imports from FastAPI, SQLAlchemy, or `app.*`**. Inputs and outputs are plain dataclasses from `intellidoc_ml/contracts.py`. Backend stages (in `backend/app/modules/*/stage*.py`) are thin adapters: they load data from the DB, call ML, and persist results.

```
                 ┌────────────── intellidoc_ml ──────────────────────────────────────────┐
 file bytes ───► │ preprocessing ─► ocr ─► classification ─► nlp(NER+fields+PII)          │
                 │                    │                          │                         │
                 │                    └──► embeddings ─► vector (FAISS)                    │
                 │                                               │                         │
                 │                     risk (rules + anomaly + text model + fusion) ◄──────┤
                 │                                               │                         │
                 │                     genai (redaction ► provider ► prompts ► RAG)        │
                 └────────────────────────────────────────────────────────────────────────┘
```

## 1. Contracts (`contracts.py`, owner A0)

```python
BBox = tuple[float, float, float, float]            # normalised 0..1

@dataclass(frozen=True) class PageImage:   page_number:int; image: np.ndarray; dpi:int; native_text: str | None
@dataclass(frozen=True) class OCRLine:     text:str; bbox:BBox; confidence:float
@dataclass(frozen=True) class OCRBlock:    type:str; bbox:BBox; lines:list[OCRLine]
@dataclass(frozen=True) class PageOCR:     page_number:int; text:str; blocks:list[OCRBlock]; confidence:float; engine:str; language:str|None
@dataclass(frozen=True) class DocumentText: pages:list[PageOCR]
    def full_text(self) -> str: ...                 # pages joined with "\n\f\n"
    def locate(self, char_start:int, char_end:int) -> tuple[int, BBox|None]: ...  # global offset → page + bbox

@dataclass(frozen=True) class ClassificationResult: doc_type:str; confidence:float; probabilities:dict[str,float]; model_version:str
@dataclass(frozen=True) class EntityResult: label:str; text:str; normalized:str|None; page_number:int; char_start:int; char_end:int; bbox:BBox|None; confidence:float; is_pii:bool; source:str
@dataclass(frozen=True) class FieldResult:  key:str; value:Any; value_type:str; page_number:int|None; bbox:BBox|None; confidence:float
@dataclass(frozen=True) class Chunk:        index:int; page_number:int; text:str; token_count:int; bbox:BBox|None
@dataclass(frozen=True) class RiskContext:  doc_type:str; text:DocumentText; fields:dict[str,FieldResult]; entities:list[EntityResult];
                                            history: "HistoryLookup"   # callbacks into DB, provided by backend adapter
@dataclass(frozen=True) class Finding:      code:str; title:str; category:str; severity:str; source:str; score:float; evidence:list[dict]; explanation:str|None
@dataclass(frozen=True) class RiskResult:   score:float; level:str; component_scores:dict[str,float]; findings:list[Finding]; model_versions:dict[str,str]

class Preprocessor(Protocol):    def to_pages(self, data:bytes, mime:str) -> list[PageImage]: ...
class OCREngine(Protocol):       def recognize(self, page:PageImage) -> PageOCR: ...
class DocClassifier(Protocol):   def predict(self, text:DocumentText) -> ClassificationResult: ...
class EntityExtractor(Protocol): def extract(self, text:DocumentText) -> list[EntityResult]: ...
class FieldExtractor(Protocol):  def extract(self, doc_type:str, text:DocumentText, entities:list[EntityResult]) -> list[FieldResult]: ...
class Chunker(Protocol):         def chunk(self, text:DocumentText) -> list[Chunk]: ...
class Encoder(Protocol):         dim:int; model_name:str; def encode(self, texts:list[str]) -> np.ndarray: ...  # L2-normalised float32
class VectorStore(Protocol):     def add(self, org_id, ids:np.ndarray, vecs:np.ndarray)->None; def search(self, org_id, q:np.ndarray, k:int, allow_ids:set[int]|None=None) -> list[tuple[int,float]]; def remove(self, org_id, ids)->None
class RiskScorer(Protocol):      def assess(self, ctx:RiskContext, rules:list[dict]) -> RiskResult: ...
class LLMProvider(Protocol):     name:str; def complete(self, messages, *, model=None, temperature=0.2, max_tokens=1024, json_schema=None) -> LLMResponse; def stream(self, messages, **kw) -> Iterator[str]
class HistoryLookup(Protocol):   # implemented by backend risk stage adapter
    def entity_occurrences(self, label:str, normalized:str) -> list[dict]: ...
    def field_occurrences(self, key:str, value:Any) -> list[str]: ...
    def vendor_amount_stats(self, vendor:str) -> dict | None: ...  # {mean, std, n}
    def vendor_bank_accounts(self, vendor:str) -> set[str]: ...    # IBANs previously seen for vendor
    def near_duplicates(self, threshold:float=0.97) -> list[tuple[str,float]]: ...  # (document_id, cosine) same doc_type
```

`registry.py` maps names to factories (e.g. `"ocr.paddle": "intellidoc_ml.ocr.paddle_engine:PaddleOCREngine"`), so the backend never imports concrete classes. All heavy models are **lazy-loaded singletons**, and `ModelCache` (backend) holds them for the lifetime of the worker.

## 2. Preprocessing & OCR — A3

| Step | Tooling | Detail |
|------|---------|--------|
| PDF rasterise | `pypdfium2` | 300 DPI (configurable). Extract the native text layer. If the text layer has ≥ 50 chars/page and ≥ 90 % printable characters, mark it `native` and **skip OCR** for that page (bboxes come from pdfium char boxes). |
| DOCX | `python-docx` → text; `docx2pdf`/LibreOffice headless → PDF for page images | |
| Image ops | OpenCV | Grayscale → orientation (PaddleOCR angle classifier) → deskew (Hough / minAreaRect) → denoise (fastNlMeans) → adaptive threshold only if contrast is low. |
| OCR | PaddleOCR (PP-OCRv4, `use_angle_cls=True`) | `lang` comes from settings (default `en`). Multi-language is supported by detecting the script on a 1st-pass crop. Batched per page. GPU if available. |
| Layout | PaddleOCR PP-Structure (layout + table) | Blocks: text/title/table/list/figure. Tables → cell grid kept in the block for line-item extraction. |
| Post-process | own | Reading-order sort (column detection via x-histogram), line merge, hyphenation fix, bbox normalisation to 0..1, page confidence = mean line confidence. |

Evaluation: CER/WER on `ml/tests/fixtures/ocr/*` (synthetic invoices rendered with noise). Target CER ≤ 5 %.

## 3. Classification — A4

**v1 baseline (sklearn), shipped first:**
- Features: TF-IDF (word 1–2-grams, 50k, sublinear) ∪ char 3–5-grams on the first 3 pages, plus 12 handcrafted layout/keyword features (has_table, n_money_entities, keyword hits like "invoice", "agreement", "IBAN"…).
- Model: `LogisticRegression(C=4, class_weight="balanced")`, calibrated with `CalibratedClassifierCV(method="isotonic")` → reliable confidence for the review threshold.
- Artefact: `joblib` pipeline.

**v2 (PyTorch):**
- Input: mean-pooled sentence-transformer embeddings of the first N chunks (reusing the A6 encoder, so no extra model) ⊕ the layout feature vector.
- Model: `MLP(384+12 → 256 → 128 → n_classes)`, dropout 0.2, label smoothing 0.05, AdamW, early stopping on val macro-F1. Temperature scaling for calibration.
- Exported as TorchScript. `predictor.py` chooses v1 or v2 based on the active `ml_models` entry.

Data: synthetic generator (`training/classification/synth.py`, Faker + templates) + public datasets (RVL-CDIP subset, CUAD for contracts) + review feedback exports. Stratified 80/10/10 split. Metrics: macro-F1, per-class confusion, ECE.

## 4. NLP: entities, fields, PII — A4

**spaCy pipeline** (`spacy_pipeline.py`):
```
tokenizer → [en_core_web_trf | en_core_web_sm] ner → EntityRuler(domain patterns, overwrite_ents=False)
          → custom "normalizer" component (dates → ISO via dateparser, money → Decimal+currency, IBAN uppercase/checksum)
          → custom "pii_flagger" component
```
- Domain patterns (`nlp/patterns/*.jsonl`): IBAN (with mod-97 validation), SWIFT/BIC, credit card (Luhn), PAN (India), GSTIN, VAT IDs (EU), US SSN, email, phone (via `phonenumbers`), invoice/PO/policy numbers (regex near keyword anchors).
- An optional fine-tuned NER component (`training/ner/`) trained on corrected entities from review exports.
- Char offsets are mapped back to page and bbox through `DocumentText.locate()` using OCR line spans.

**Field extraction** (`nlp/field_extractors/<doc_type>.py`), one extractor per doc type, all sharing a base:
1. **Anchor-based key-value** search over OCR layout: find a label ("Total", "Amount Due", "Invoice Date") → take the value right of or below it within a geometric window → type-check against entities found there.
2. **Entity-role resolution**: e.g. `vendor_name` = ORG nearest the top of page 1 or near "From/Bill from".
3. **Table parsing** for `line_items` from PP-Structure table blocks (header-synonym mapping: qty/description/unit price/amount).
4. **Consistency boosters**: confidence rises when Σ line_items ≈ subtotal and subtotal + tax ≈ total.
5. Fallback (configurable, off by default): an LLM JSON-schema extraction via `genai` for fields still missing. The backend adapter passes in a callable, so `nlp` never imports `genai` directly.

Field schemas per doc type are defined once in `nlp/field_extractors/schemas.py` and served by `GET /field-schemas`.

## 5. Risk engine — A5

### 5.1 Components and fusion
```
           ┌─ RuleEngine ───────────► rule_score  (0..100) + rule findings
RiskContext├─ AnomalyDetector ──────► anomaly_score (0..100) + anomaly findings
           └─ TextRiskModel ────────► text_score  (0..100) + clause findings
                         │
                Fusion:  score = w_r·rule + w_a·anomaly + w_t·text   (weights per doc_type, config)
                         score = max(score, max_severity_floor)       # a critical rule forces ≥ 85
                level:   <30 low · <60 medium · <85 high · ≥85 critical
```
Weights default to `rules 0.5, anomaly 0.25, text 0.25`. For doc types without an anomaly model, its weight is redistributed across the other components.

### 5.2 Rule engine (`risk/rules/engine.py`)
Declarative JSON/YAML DSL stored in `risk_rules.definition`, so rules are safe to edit through the API (no `eval`):
```yaml
code: INV_TOTAL_MISMATCH
category: financial
applies_to: [invoice]
severity: high
definition:
  all:
    - { field: subtotal, op: exists }
    - { expr: { abs_diff: [ {sum: [subtotal, tax_amount]}, invoice_total ] }, op: gt, value: 0.01 }
  evidence: [subtotal, tax_amount, invoice_total]
  message: "Subtotal + tax ({subtotal}+{tax_amount}) does not equal total ({invoice_total})"
```
Operators: `exists, missing, eq, ne, gt, gte, lt, lte, in, regex, contains_any, date_before, date_after, days_between`. Functions: `sum, abs_diff, count, lookup_history`. Combinators: `all, any, not`.

**Default rule pack** (`default_rules.yaml`, seeded as global rules):

| Code | Doc types | What it detects |
|------|-----------|-----------------|
| `INV_DUP_NUMBER` | invoice | Same vendor + invoice number seen in another document (history lookup) |
| `INV_DUP_CONTENT` | invoice | Near-duplicate embedding (cos > 0.97) of another invoice with a different number |
| `INV_TOTAL_MISMATCH` | invoice | Arithmetic inconsistency |
| `INV_ROUND_AMOUNT` | invoice | Suspiciously round total above a threshold |
| `INV_BANK_CHANGED` | invoice | Vendor's IBAN differs from the IBAN seen on that vendor's past invoices |
| `INV_FUTURE_DATE` / `INV_DUE_BEFORE_ISSUE` | invoice | Date logic errors |
| `CTR_AUTO_RENEWAL` | contract | Auto-renewal clause without a notice period |
| `CTR_UNLIMITED_LIABILITY` | contract | Unlimited liability / uncapped indemnity |
| `CTR_MISSING_TERMINATION` | contract | No termination clause found |
| `CTR_GOVERNING_LAW_FOREIGN` | contract | Governing law outside the org's allowed jurisdictions (org setting) |
| `BANK_BALANCE_INCONSISTENT` | bank_statement | Opening + Σtx ≠ closing |
| `ID_EXPIRED` | id_document | Expiry date in the past |
| `PII_EXPOSURE` | all | Card numbers / SSNs / national IDs present in the text |
| `OCR_LOW_CONFIDENCE` | all | Page confidence < 0.6 (possible tampering or poor scan) |

### 5.3 Anomaly detector (`risk/anomaly.py`, sklearn)
- One `IsolationForest(n_estimators=300, contamination="auto")` per numeric doc type (invoice, bank_statement, purchase_order), trained on per-org historical feature vectors once n ≥ 200. Before that, a global model trained on synthetic data is used.
- Features: log(amount), z-score of amount vs the vendor history (from `HistoryLookup`), day-of-week, days to due, n_line_items, tax ratio, round-number flag, vendor age (days since first seen), OCR confidence, and the edit-distance of the vendor name to known vendors (detects look-alike vendors).
- Score = `100 · sigmoid(−k · decision_function)`. The explanation lists the top 3 features by per-feature deviation (a z-score proxy). SHAP is optional.

### 5.4 Text risk model (`risk/text_risk_model.py`, PyTorch)
- Clause segmentation: split contracts into clauses (heading regex + sentence windows).
- Model: a sentence-transformer encoder (frozen, shared with A6) → `Linear(384→256) → GELU → Dropout → Linear(256→K)` **multi-label** head over K risk categories (auto_renewal, unlimited_liability, penalty, exclusivity, non_compete, data_transfer, termination_for_convenience, unusual_payment_terms). BCE loss with pos_weight.
- Training data: CUAD clause labels mapped to these categories + review feedback. Thresholds per label are tuned for precision ≥ 0.8.
- Output: per-clause probabilities → findings (`source=text_model`), with the clause text and bbox as evidence. `text_score` = calibrated max over clauses, weighted by category severity.

### 5.5 LLM-assisted explanation (optional)
`explain.py` builds deterministic template explanations. If the org enables LLM explanations, A7's `explain-risk` endpoint rewrites them in plain language. The scoring itself never depends on an LLM (determinism and auditability).

## 6. Embeddings & vector search — A6

- **Chunker**: layout-aware. Uses OCR blocks as units, merges them up to 256 tokens with 32-token overlap, never crosses page boundaries (so citations are exact), and keeps a union bbox.
- **Encoder**: `sentence-transformers/all-MiniLM-L6-v2` (384-d, normalised). Batch size 64. Configurable to `intfloat/multilingual-e5-base` (with `query:`/`passage:` prefixes). The model name is stored on each chunk. Changing the model requires a full reindex, which is enforced.
- **FAISS store** (`vector/faiss_store.py`):
  - One index per org: `IndexIDMap2(IndexFlatIP(dim))`. Auto-migrates to `IndexIVFFlat(nlist=√N·4)` when N > 200k (train on a sample, `nprobe=16`).
  - IDs come from the Postgres sequence `faiss_id_seq` → `document_chunks.faiss_id`.
  - Writes take a file lock plus a Postgres advisory lock, use atomic save (write `*.tmp`, then `os.replace`), and run in the worker only.
  - Reads: API processes `faiss.read_index(..., IO_FLAG_MMAP)` and reload when the file mtime changes.
  - Filtered search: when filters are used, over-fetch `k·5` and then post-filter by an allowed id set from SQL. For very selective filters, use `IDSelectorBatch`.
- **Hybrid retrieval** (`vector/hybrid.py`): dense top-50 + Postgres `ts_rank_cd` top-50 → **Reciprocal Rank Fusion** (k=60) → optional cross-encoder re-rank (`cross-encoder/ms-marco-MiniLM-L-6-v2`, top-20, behind a flag).
- **Near-duplicate service** (used by risk rule `INV_DUP_CONTENT`): a document-level vector (mean of its chunk vectors), searched against the same org index restricted to the given doc_type.

Eval: a small labelled query set in `ml/tests/fixtures/search_eval.jsonl`. Targets: Recall@10 ≥ 0.85, MRR ≥ 0.6.

## 7. Generative AI — A7

- **Providers** (`genai/providers/`): `GeminiProvider` (`google-genai` SDK) and `OpenAIProvider` (`openai` SDK) implement `LLMProvider`. Both support streaming and JSON-schema structured output. They use timeouts (30 s), retries with exponential backoff on 429/5xx, and fall back to the secondary provider if configured.
- **Redaction** (`redaction.py`): replaces PII entity spans with typed placeholders (`[IBAN_1]`), keeps the mapping in memory, and re-hydrates placeholders in the output only for users who are allowed to see them. Enabled per org (`redact_pii`).
- **Prompts** (`prompts/*.jinja`): versioned (`summary_v1`, `rag_answer_v1`, `risk_explain_v1`, `field_fallback_v1`). The version is stored with each output. Every prompt has a system message with grounding rules ("answer only from the context; cite [n]; say 'not found' if absent").
- **Summarizer**: map-reduce over chunks for long documents (> 12k tokens). Output schema `{summary, key_points[], parties[], amounts[], dates[]}`.
- **RAG** (`rag.py`): retrieve (A6 `Retriever`, k=8, optionally restricted to the session's `document_ids`) → build numbered context with `[n] filename p.X` → generate → parse `[n]` markers → map them to `Citation`s. Any citation index that does not exist in the context is stripped. Chat history: last 6 turns, plus a condensed standalone question rewrite.
- **Guardrails**: max context of 12k tokens, a per-org daily token budget (org setting), and an audit log entry per call (prompt sha256, tokens, provider, redaction flag). Prompt-injection mitigation: document text is wrapped in delimiters and the system prompt says to treat it as data.
- **Eval**: `ml/tests/genai/` with mocked providers (deterministic) + an optional live eval script (faithfulness via citation overlap).

## 8. Training, registry & MLOps

```
review_corrections ──(POST /review/exports)──► data/exports/<id>.jsonl
        │
ml/training/<task>/train_*.py --export data/exports/<id>.jsonl --out models/<name>/<ver>/
        │  writes: model files + metrics.json + model_card.md
        ▼
scripts/register_model.py  → INSERT ml_models (is_active=false)
        ▼
Admin UI → POST /models/{id}/activate → event models.activated → worker ModelCache hot-reload
```

- Reproducibility: fixed seeds, the `pyproject` lock, and a training config committed next to each artefact.
- Every model ships with a model card: data, metrics, intended use, known failure modes.
- Shadow mode (v1.1): a candidate model runs alongside the active one, and its results are only logged, for comparison.

## 9. Performance budget (10-page scanned invoice, CPU, 8 cores)

| Stage | Budget |
|-------|--------|
| preprocess | 3 s |
| ocr | 30 s (≈3 s/page; GPU ≈ 0.5 s/page) |
| classify | 0.3 s |
| extract | 2 s (sm) / 6 s (trf) |
| embed_index | 2 s |
| risk | 1 s |
| summarize | 5–10 s (network-bound; does not block `completed`; see below) |

`summarize` is the last stage and may fail without failing the document. The document becomes `completed` after `risk`, and the summary arrives asynchronously.
