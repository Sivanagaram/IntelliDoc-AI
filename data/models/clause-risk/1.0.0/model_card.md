# Model card: clause-risk 1.0.0

Multi-label clause risk classifier over frozen `sentence-transformers/all-MiniLM-L6-v2` embeddings. Labels: auto_renewal, unlimited_liability, penalty, exclusivity, non_compete, data_transfer, termination_for_convenience, unusual_payment_terms.

Held-out macro-F1 0.9774, micro-F1 0.9776 (synthetic). Thresholds per label tuned on validation for precision >= 0.8.

Limitations: trained on template-generated clauses only (no CUAD yet); expect lower recall on real legal drafting. Used as one component of the risk score, never alone.
