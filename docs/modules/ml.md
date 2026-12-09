# ML module (`ml/intellidoc_ml`)

The backend calls exactly one object: `intellidoc_ml.service.get_ml_service()`. It returns an
`IntelliDocMLService` that satisfies `intellidoc_ml.contracts.MLService`. `isinstance(svc, MLService)` is True.
Importing `intellidoc_ml`, `intellidoc_ml.contracts` or `intellidoc_ml.service` loads no heavy library. All
models load lazily on first use and are cached for the process lifetime.

## Install & run

```bash
cd ml
uv venv -p 3.12 .venv
uv pip install --python .venv torch --index-url https://download.pytorch.org/whl/cpu   # CPU torch (smaller)
uv pip install --python .venv -e ".[all,dev]"   # the nlp extra pins the en_core_web_sm wheel (PEP 508 URL)

# (optional, artefacts are already in data/models; missing ones are trained on first use)
.venv/Scripts/python training/classification/train_baseline.py
.venv/Scripts/python training/risk/train_anomaly.py
.venv/Scripts/python training/risk/train_text_risk.py

.venv/Scripts/python samples/generate_samples.py   # regenerate the sample documents
.venv/Scripts/python -m pytest -q                  # ~3-4 min (real models, no network)
.venv/Scripts/python scripts/smoke.py              # full facade on every sample
.venv/Scripts/ruff check intellidoc_ml tests scripts training samples
```

Backend: `uv pip install --python backend/.venv -e "../ml[all]"`. This installs en_core_web_sm too. Install CPU torch first, as above.

If the spaCy model is missing anyway, the first `extract_entities` call logs a warning with the install command. It then returns
rule-only entities (no PERSON/ORG/GPE), so the extract stage still produces fields. Set `ML_SPACY_REQUIRED=1` to raise
`SpacyModelMissingError` instead.

`model_inventory()` task values are the DB `model_task` enum: `classifier`, `ner`, `anomaly`, `text_risk`,
`embedding`, plus `ocr` (the backend adds it in a migration). The full set is `intellidoc_ml.service.MODEL_TASKS`.

Model downloads happen once, on first use (network needed):
- all-MiniLM-L6-v2 from Hugging Face goes to `data/models/hf/`
- PP-OCRv5 mobile det + en rec go to `~/.paddlex/official_models/`

After that, set `HF_HUB_OFFLINE=1` to run fully offline.

## Settings (env)

| Var | Default | Meaning |
|---|---|---|
| `ML_DATA_DIR` | `<repo>/data` | Root for `models/`, `faiss/`, `models/hf/` |
| `ML_OCR_LANG` | `en` | PaddleOCR language |
| `ML_PDF_DPI` | `200` | Render DPI for PDFs |
| `ML_EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Changing it requires a full reindex (dimension check on load) |
| `ML_CLASSIFIER_VERSION` | newest | Pin a `data/models/doc-classifier/<version>` |
| `ML_OCR_MKLDNN` / `ML_OCR_CPU_THREADS` | `1` / `min(12, cores)` | PaddleOCR CPU tuning |
| `LLM_PROVIDER` | `gemini` | `gemini` / `openai` (`extractive` is used automatically when there is no key) |
| `GEMINI_API_KEY` (or `GOOGLE_API_KEY`), `GEMINI_MODEL` | `gemini-2.5-flash` | |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | `gpt-4o-mini` | |
| `ML_LLM_TIMEOUT_S`, `ML_LLM_MAX_RETRIES` | `30`, `3` | Exponential backoff on 429/5xx/timeouts |

## Components

| Area | Implementation |
|---|---|
| Preprocess | `preprocessing/`: pypdfium2 (PNG + native text lines with bboxes; native is used if ≥50 chars and ≥90 % printable), OpenCV image cleanup (deskew via minAreaRect, fastNlMeans denoise, adaptive threshold when contrast is low), multi-page TIFF, DOCX via python-docx + Pillow page render with line bboxes |
| OCR | `ocr/`: PaddleOCR 3.4 (PP-OCRv5 mobile det + en_PP-OCRv5 rec, oneDNN). `layout.py` builds rows (y-overlap), detects two columns (x-histogram gutter), groups blocks (`text/title/table/list`), and computes page confidence (char-weighted mean). Page text: cells joined by two spaces, rows by `\n`, blocks by a blank line. `engine="native"` for PDF/DOCX text layers |
| Classify | `classification/`: TF-IDF word 1-2 + char_wb 3-5 → LogisticRegression(C=4, balanced) → isotonic `CalibratedClassifierCV`. Synthetic data generator: `synth/documents.py` (Faker in 5 locales, varied templates, OCR noise). Trains on first use if the artefact is missing |
| NER / PII | `nlp/`: spaCy en_core_web_sm (PERSON/ORG/GPE/LOC/DATE/MONEY/NORP) + validated rules (IBAN mod-97, card Luhn, SWIFT near anchor, SSN, EU VAT near anchor, GSTIN checksum, PAN, email, phone via `phonenumbers`, invoice/PO/policy/claim/account/ID numbers). Rule spans win overlaps. Normaliser: dates → ISO, money → `"1234.56 USD"`. `is_pii` labels: PERSON, EMAIL, PHONE, IBAN, CARD, SSN, PAN, ACCOUNT_NO, ID_NO. Offsets are page-local; bbox comes from OCR line spans |
| Fields | `nlp/field_extractors/`: schemas for all 9 types (`field_schemas()`). Label-anchor proximity (same cell → right neighbour → below), entity-role fallbacks, header-mapped table parsing (line items, bank transactions with debit/credit columns by x-position), headerless receipt items, and consistency boosters (Σ items ≈ subtotal, subtotal + tax ≈ total). Every schema key is returned; missing values are `None` with confidence 0 |
| Chunk / embed | `embeddings/`: rows as units, ≤256 approx-tokens, 32 overlap, never crosses pages, union bbox. MiniLM-L6 384-d, L2-normalised float32 |
| FAISS | `vector/faiss_store.py`: per-org `IndexIDMap2(IndexFlatIP)` at `data/faiss/<org_id>.index`. Upsert on add, atomic save (`*.tmp<pid>` + `os.replace`), `filelock` across processes, mtime-based reload, `allow_ids` post-filter with progressive over-fetch. `org_id` must match `[A-Za-z0-9_.-]{1,128}` |
| Rules | `risk/rules/engine.py`: JSON DSL, no eval (see the module docstring for the grammar). `validate_rule()` returns error strings. Default pack: `risk/rules/default_rules.json` (15 rules) |
| Anomaly | `risk/anomaly.py`: global IsolationForest(300) per invoice/purchase_order/bank_statement trained on synthetic rows. An org model is fitted from `history.numeric_history()` when there are ≥50 rows (cached by data hash). Score = `100·sigmoid(−k(df−c))`. Finding at ≥60 with the top-3 deviating features. Separate `VENDOR_AMOUNT_OUTLIER` when \|z\| ≥ 3 from `vendor_amount_stats` |
| Clause model | `risk/text_risk_model.py`: frozen MiniLM embeddings → torch `Linear(384,256)-GELU-Dropout-Linear(256,8)`, BCE with pos_weight, per-label thresholds (precision ≥ 0.8, floor 0.5). Labels: auto_renewal, unlimited_liability, penalty, exclusivity, non_compete, data_transfer, termination_for_convenience, unusual_payment_terms. Used for `contract` only |
| Fusion | `risk/scorer.py`: rule component = 100·(1−Π(1−sᵢ/100)) with sᵢ = severity score (low 15/med 40/high 70/crit 90) × weight. Weights rules .5 / anomaly .25 / text .25, renormalised over the components present (override with `org_settings["risk_weights"]`). Severity floor: critical→85, high→60, medium→30. Levels: <30 low, <60 medium, <85 high, ≥85 critical. Deterministic; no LLM |
| GenAI | `genai/`: Gemini (google-genai) and OpenAI adapters with timeout, retries and streaming. Versioned jinja prompts (`summary_v1`, `summary_map_v1`, `rag_answer_v1`, `risk_explain_v1`). PII is redacted to typed placeholders **only when the provider is external** (gemini/openai), never for `extractive`. Every returned string (summary, key points, answer, streamed tokens, explanation) is re-hydrated, so **outputs never contain `[LABEL_n]` tokens**. Unresolvable placeholders become `[redacted]`. Text pre-redacted with `svc.redact()` is restored first, because placeholders go into a process-wide registry. The backend therefore no longer needs to pre-redact, since ML redacts internally for external providers. Map-reduce summaries above 12k tokens. Answers drop invalid `[n]` markers and renumber by first use. **Extractive** fallback: real sentences chosen by 0.7·cosine + 0.3·lexical overlap (answers) or centroid + MMR (summaries) |

## Contract notes for the backend

- **`extract_entities`**: `char_start/char_end` are offsets **within that page's `PageOCR.text`**, as the contract specifies.
- **`summarize`**: has no doc_type argument, so the doc type is inferred from the field keys. Pass the `fields` dict from `extract_fields` for the classified type.
- **`answer()` vs `answer_stream()`**: `answer().citations` holds only the cited chunks, renumbered so `citations[n-1]` is `[n]`. `answer_stream()` yields text whose `[n]` refers to the position in the `chunks` you passed (invalid markers are dropped). To persist a streamed answer, call `intellidoc_ml.genai.rag.finalize_citations(full_text, chunks)` to get renumbered content and the cited chunks.
- **`assess_risk`**: `org_settings` keys used are `today` (ISO date override, useful for tests), `allowed_jurisdictions` (list[str]) and `risk_weights`. The rule dicts may carry `enabled: false`. Invalid custom rules are skipped with a warning, never raised.
- **`numeric_history` rows**: persist `svc.risk_features(ctx)` (an extra method, not in the Protocol) for each invoice/PO/bank statement and return those dicts from `HistoryLookup.numeric_history(doc_type)`.
- **`near_duplicates`**: should compare the document-level vector (mean of chunk vectors, re-normalised) against same-doc-type documents of the org.
- **`vendor_bank_accounts`**: IBAN comparison ignores spaces and case. Field `iban` is returned compact (`GB82WEST…`).
- **Extras outside the Protocol**: `embed_query(text)`, `risk_features(ctx)`, and `intellidoc_ml.service.warmup(ocr=True)` (pre-loads every model).

## Performance (this machine: 12 cores, CPU)

These are first-call latencies:
- Classifier: ~1 s
- spaCy: ~2 s
- Encoder: ~25-30 s, mostly the torch/transformers import
- PaddleOCR: ~10 s init

Steady state:
- Native PDF: preprocess ~0.3 s/page
- Scanned page: PaddleOCR ~6 s/page
- classify: <0.1 s
- entities + fields: ~0.1-0.3 s
- embed: ~0.1 s
- risk: <0.5 s (contracts ~1 s with the clause model)

Call `warmup()` at worker start.

## Thread-safety

Model loading is lock-guarded. PaddleOCR inference is serialised with a lock. sklearn, torch, spaCy and
sentence-transformers inference may run concurrently from the backend's thread pool. FAISS writes take a per-org
RLock plus a cross-process file lock.

## Windows gotchas

- **Import order:** `torch` must be imported before `paddle`, otherwise `import torch` later fails with WinError 127 (shm.dll). The package does this internally. Do not import paddle directly in the backend.
- **paddlepaddle version:** pinned to 3.2.2. On 3.3.x, oneDNN is broken on Windows CPU (`ConvertPirAttribute2RuntimeAttribute not support`), and without oneDNN OCR takes ~25 s/page.

## Model metrics (synthetic data; real-world performance will be lower)

See `data/models/*/<version>/metrics.json` and `model_card.md`, or `svc.model_inventory()`.

- **doc-classifier 1.0.0**: held-out macro-F1 0.9975, ECE 0.0038. Fresh-seed heavy-noise macro-F1 1.0. 11/11 samples correct.
- **anomaly-iforest 1.0.0**: ROC-AUC invoice 0.929, PO 0.953, bank 0.907 (mean 0.930) on injected anomalies.
- **clause-risk 1.0.0**: held-out macro-F1 0.977, micro-F1 0.978.

## Not done / known limitations

- No PP-Structure layout/table model. Tables come from geometric row/column heuristics.
- No multi-language script detection. A single `ML_OCR_LANG` is used.
- Classifier v2 (torch MLP over embeddings) is not implemented.
- No real-data training (RVL-CDIP, CUAD).
- No IVF migration above 200k vectors.
- No hybrid BM25/RRF retrieval inside ML. The backend owns Postgres full-text search.
- Clause model and classifier are trained only on synthetic template data.

## Contract v1.1 (final round)

**PII redaction (`redact` kwarg)**
- `summarize`, `answer`, `answer_stream` and `explain_finding` take `redact: bool | None`.
- None or True: PII is redacted only when the resolved provider is external (gemini or openai). The output is then re-hydrated.
- False: nothing is redacted.
- The extractive provider never redacts.
- Callers pass raw text. Text that was pre-redacted in this process is still restored, as a backward-compatible fallback.

**`resolve_provider(requested)`**
- Returns the provider name that will actually be used: gemini, openai, or extractive (when no key is configured).

**`reload_model(name, version)`**
- `name` is one of doc-classifier, anomaly-iforest or clause-risk. The artefact is loaded from `data/models/<name>/<version>/`.
- The new model loads fully first, then is swapped in under the model's lock. Calls already in flight finish on the old object.
- Raises `ValueError` for an unknown name, a missing or incomplete artefact, or an invalid version string.
- The selection applies to the current process only. Call it in every worker, at start-up and on `models.activated`.
- Active version precedence (`intellidoc_ml/model_store.py`):
  1. runtime `reload_model`
  2. env (`ML_CLASSIFIER_VERSION`, `ML_ANOMALY_VERSION`, `ML_CLAUSE_RISK_VERSION`)
  3. the `data/models/<name>/ACTIVE` file
  4. 1.0.0
  5. newest version
- `svc.active_model_versions()` shows the current selection. `model_inventory()` lists every version with `is_active`.

**Classifier v2 (`classification/torch_model.py`, `training/classification/train_torch.py`)**
- Model: MLP(384 + 12 → 256 → 128 → 9) over mean-pooled MiniLM embeddings of up to 8 chunks, plus 12 layout and keyword features.
- Training: label smoothing 0.05, AdamW, early stopping on validation macro-F1, temperature scaling.
- Trained on the same data and held-out split as v1. Results (synthetic data):

  | | macro-F1 | ECE | heavy-noise macro-F1 |
  |---|---|---|---|
  | v1, re-evaluated on that split | 1.0 | 0.0022 | 1.0 |
  | v2 | 1.0 | 0.0004 (0.0532 before temperature scaling) | 0.9938 |

- v2 is at least as good on macro-F1 and ECE, so `ACTIVE` = 2.0.0. Pin v1 with `reload_model("doc-classifier", "1.0.0")`.
- v2 needs the MiniLM encoder, which the embed stage loads anyway.

**FAISS IVF**
- Once N exceeds `ML_FAISS_IVF_THRESHOLD` (default 200000), an org index auto-migrates to `IndexIDMap2(IndexIVFFlat)`.
  - nlist = min(4·√N, N/39), so each list has enough training points.
  - nprobe = `ML_FAISS_NPROBE` (default 16).
- The migration keeps ids, runs under the write lock and file lock, and is saved atomically.
- Filtered searches (`allow_ids`) on IVF use an `IDSelectorBatch` with full probing, so they are exact within the allowed set.
- Measured recall@10 against exact search:
  - 0.991 at N=2000, d=32 (the test case)
  - 0.872 at N=20000, d=384 on noisy synthetic clusters with nprobe 16. Raise `ML_FAISS_NPROBE` for higher recall.

**Extractive RAG**
- When chunks come from several documents and the question is not comparative, the answerer first picks the best document and answers only from it.
  - Document score = best sentence score + 0.1 × best chunk score + 0.25 × filename-token match.
  - Filename tokens are weighted by how rare they are among both the filenames and the documents' text.
- Comparative or aggregate questions (compare, all, each, list, which invoices, total of all, highest, …) take the best sentence from each document.

**PP-Structure: not adopted**
- `PPStructureV3` and `TableRecognitionPipelineV2` are importable in paddleocr 3.4.1.
- The geometric table parser already extracts every line item and transaction correctly on all table-bearing samples, including the scanned JPG. PP-Structure would add several model downloads and multiple seconds per page of CPU time without improving the samples.
