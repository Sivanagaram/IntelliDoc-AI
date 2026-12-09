# Model card: anomaly-iforest 1.0.0

IsolationForest(n_estimators=300) per doc type (invoice, purchase_order, bank_statement), trained on synthetic 'normal' feature rows. Evaluated on held-out normal rows plus injected anomalies (amount spikes, vendor z-score outliers, weekend issue, odd due dates, tax ratio, round amounts, low OCR confidence, arithmetic residuals).

Mean ROC-AUC: 0.9296

Per type: ```{
 "invoice": {
  "features": [
   "log_amount",
   "vendor_z",
   "is_weekend",
   "days_to_due",
   "n_line_items",
   "tax_ratio",
   "round_flag",
   "ocr_confidence",
   "arithmetic_residual",
   "items_residual"
  ],
  "n_train": 4000,
  "n_test_normal": 1000,
  "n_test_anomalous": 400,
  "roc_auc": 0.9286,
  "precision_at_60": 0.9388,
  "recall_at_60": 0.575,
  "normal_score_p50": 10.32,
  "normal_score_p95": 47.82
 },
 "purchase_order": {
  "features": [
   "log_amount",
   "vendor_z",
   "is_weekend",
   "days_to_due",
   "n_line_items",
   "tax_ratio",
   "round_flag",
   "ocr_confidence",
   "arithmetic_residual",
   "items_residual"
  ],
  "n_train": 4000,
  "n_test_normal": 1000,
  "n_test_anomalous": 400,
  "roc_auc": 0.9529,
  "precision_at_60": 0.9288,
  "recall_at_60": 0.62,
  "normal_score_p50": 10.01,
  "normal_score_p95": 47.25
 },
 "bank_statement": {
  "features": [
   "log_opening",
   "log_closing",
   "n_tx",
   "log_credits",
   "log_debits",
   "balance_residual",
   "max_tx_ratio",
   "negative_balance",
   "ocr_confidence"
  ],
  "n_train": 4000,
  "n_test_normal": 1000,
  "n_test_anomalous": 400,
  "roc_auc": 0.9072,
  "precision_at_60": 0.8596,
  "recall_at_60": 0.3825,
  "normal_score_p50": 10.25,
  "normal_score_p95": 49.1
 }
}```

Limitations: synthetic distribution only; per-org models replace it once an org has >= 50 historical rows for the doc type.
