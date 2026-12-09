# Model card: doc-classifier 2.0.0 (PyTorch)

**Model:** MLP(384 + 12 → 256 → 128 → 9) over mean-pooled, frozen all-MiniLM-L6-v2 embeddings of the first
≤8 chunks plus 12 layout/keyword features (has_table, n_money, n_dates, log_lines, digit_ratio, has_iban, kw_invoice, kw_agreement, kw_statement, kw_receipt, kw_po, kw_claim, kw_id, kw_letter). Label smoothing 0.05, AdamW,
early stopping on val macro-F1 (12 epochs), temperature scaling T=0.0742.
**Data:** synthetic (intellidoc_ml.synth.documents), identical generator/seed/split to v1. 2916 train / 324 val / 810 held-out.

## v1 vs v2 on the same held-out split
| metric | v1 (TF-IDF+LR) | v2 (MLP) |
|---|---|---|
| macro_f1 | 1.0 | 1.0 |
| accuracy | 1.0 | 1.0 |
| ece | 0.0022 | 0.0004 |
| macro_f1_heavy_noise_fresh_seed | 1.0 | 0.9938 |

ECE before temperature scaling: 0.0532.
v2 at least as good on macro-F1 AND ECE: **True**, so the default active version is
**2.0.0** (written to `../ACTIVE`; override with `reload_model` or `ML_CLASSIFIER_VERSION`).

## Limitations
Synthetic English-dominant training data only; real-world accuracy will be lower. Needs the MiniLM encoder
(≈25 s first load). Inference ≈ 50-100 ms per document on CPU.
