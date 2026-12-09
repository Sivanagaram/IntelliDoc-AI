# Status: ml-engineer

_Last updated: 2026-12-08. **Done**: all components implemented and tested. Details are in `docs/modules/ml.md`._

## Done
- `ml/pyproject.toml`: extras `preprocess, ocr, nlp, classify, torch, embeddings, genai, synth, all, dev`. `ml/.venv` on Python 3.12.
- Facade `intellidoc_ml.service.get_ml_service()` satisfies `MLService`; `isinstance` is tested. Importing the package or the contracts loads nothing heavy (tested in a subprocess).
- Preprocessing (PDF/images/TIFF/DOCX), OCR (PaddleOCR 3.4 + native text), layout.
- Classification: TF-IDF + calibrated LogisticRegression, artefact `data/models/doc-classifier/1.0.0`.
- NER/PII (spaCy + validated rules), normaliser, field extractors for all 9 doc types.
- Chunker, MiniLM encoder, per-org FAISS store (atomic save + file lock).
- Risk:
  - JSON rule DSL + `validate_rule` + 15 default rules.
  - IsolationForest anomaly model (global + per-org once n ≥ 50).
  - PyTorch clause-risk model.
  - Fusion with a severity floor.
- GenAI: Gemini/OpenAI adapters, redaction, versioned prompts, map-reduce summaries, grounded answers and streaming with citation clean-up, and the extractive fallback.
- `model_inventory()`, samples in `ml/samples/` (11 documents + README), tests in `ml/tests/` (90 passing), `ml/scripts/smoke.py`.
- Fixed: `default_risk_rules()` raised on PII_EXPOSURE. Regression test: `tests/test_risk.py::test_every_default_rule_is_valid`.

## How to run
```bash
cd ml
.venv/Scripts/python -m pytest -q
.venv/Scripts/python scripts/smoke.py
.venv/Scripts/ruff check intellidoc_ml tests scripts training samples
.venv/Scripts/mypy intellidoc_ml --ignore-missing-imports
```

## Deviations / notes for integration
- **paddlepaddle pinned to 3.2.2** (not 3.3.x). On 3.3.1, oneDNN is broken on Windows CPU (5x slower OCR).
- **Windows DLL order:** torch must load before paddle. The package handles this, so do not import paddle in the backend.
- **Entity offsets** are page-local, per the contract.
- **`answer_stream`** markers refer to positions in the chunks you pass. Use `genai.rag.finalize_citations` to renumber before persisting.
- **Extra helpers (not in the Protocol):**
  - `svc.risk_features(ctx)`: persist it for `numeric_history`.
  - `svc.embed_query(text)`.
  - `intellidoc_ml.service.warmup()`.

## Not done
- Classifier v2 (torch MLP)
- PP-Structure table model
- Multi-language OCR detection
- IVF auto-migration
- Hybrid BM25/RRF retrieval (the backend owns full-text search)
- Training on real datasets

All models are trained on synthetic data only.

## Integration fixes (round 2)
- `en_core_web_sm` is now a PEP 508 direct-URL dependency of the `nlp` extra. A fresh `uv pip install -e ".[all]"` was verified to install it, and `spacy.load()` then works.
- If the model is missing anyway, the loader raises `SpacyModelMissingError` with the install command. `extract_entities` logs a warning once and returns rule-only entities. Set `ML_SPACY_REQUIRED=1` to raise instead.
- `model_inventory()` tasks now match the DB enum: `classifier`, `ner`, `anomaly`, `text_risk`, `embedding`, plus `ocr`. The full set is `intellidoc_ml.service.MODEL_TASKS`.

## QA fix (round 3): placeholders in GenAI output
- Redaction now happens only for external providers. The extractive provider works on the original text.
- All genai outputs are re-hydrated, and unresolvable placeholders become `[redacted]`. Streamed tokens use `StreamRehydrator`, which handles placeholders split across tokens.
- `svc.redact()` registers placeholders in a process-wide registry, so text pre-redacted by the backend is restored before local processing.
- **Recommendation for the backend:** stop pre-redacting in `genai/service.py`, because ML already redacts internally for external providers. If the backend keeps pre-redacting but runs the redact call and the summarize/answer call in different processes, the placeholders cannot be restored and the output shows `[redacted]`.

## Final round (contract v1.1)
All seven items have been addressed. Details are in `docs/modules/ml.md` under "Contract v1.1".
- `redact` kwarg, `resolve_provider`, and a thread-safe `reload_model` with ValueError on bad input.
- Classifier v2 trained; `ACTIVE` = 2.0.0.
- FAISS IVF auto-migration.
- Extractive best-document selection.
- PP-Structure skipped, with the reason documented.
