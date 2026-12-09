# Model card: doc-classifier 1.0.0

**Task:** document type classification into 9 classes (invoice, contract, bank_statement, id_document, purchase_order, insurance_claim, receipt, letter, other).
**Model:** TF-IDF word 1-2-grams + char_wb 3-5-grams -> LogisticRegression(C=4, balanced), isotonic calibration (cv=3).
**Framework:** scikit-learn 1.9.1
**Data:** synthetic (intellidoc_ml.synth.documents, Faker multi-locale + OCR noise). 3240 train / 810 held-out (stratified 80/20). Config: `config.json`.

## Metrics (held-out)
- macro-F1: **0.9975**, accuracy 0.9975, ECE 0.0038
- macro-F1 on a fresh-seed, heavier-OCR-noise set: 1.0

| class | precision | recall | F1 |
|---|---|---|---|
| invoice | 1.000 | 0.989 | 0.994 |
| contract | 1.000 | 1.000 | 1.000 |
| bank_statement | 1.000 | 1.000 | 1.000 |
| id_document | 1.000 | 1.000 | 1.000 |
| purchase_order | 1.000 | 0.989 | 0.994 |
| insurance_claim | 1.000 | 1.000 | 1.000 |
| receipt | 1.000 | 1.000 | 1.000 |
| letter | 0.978 | 1.000 | 0.989 |
| other | 1.000 | 1.000 | 1.000 |

## Intended use and limitations
Routing documents to field extractors and risk rules; the calibrated confidence drives the review queue.
Trained only on synthetic, English-dominant text, so real-world accuracy will be lower than the numbers above,
especially for unusual layouts or non-English documents. Retrain with review-corrected exports when available.
