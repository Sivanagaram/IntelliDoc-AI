# IntelliDoc AI sample documents

These are synthetic, deterministic documents for end-to-end testing by the ML, backend and frontend teams.
All names, companies, IBANs and numbers are fictitious. The IBANs are standard published examples that pass mod-97.
Regenerate them with `ml/.venv/Scripts/python ml/samples/generate_samples.py`.

"Expected risk" assumes `today = 2026-12-08` and that documents are processed in file order within one org,
so 01 is already in the history when 03 is processed.

| File | Expected class | Expected risk / findings | Notes |
|---|---|---|---|
| `01_invoice_clean.pdf` | invoice | **low**, no rule findings | Native PDF text. Subtotal 1,982.40 + tax 198.24 = total 2,180.64 USD. IBAN GB82 WEST 1234 5698 7654 32. |
| `02_invoice_total_mismatch.pdf` | invoice | **high**: `INV_TOTAL_MISMATCH` (4,200 + 420 ≠ 5,000), `INV_ROUND_AMOUNT` (5,000.00), anomaly finding | Different vendor (Acme Consulting). |
| `03_invoice_duplicate_number.pdf` | invoice | **critical**: `INV_DUP_NUMBER` (same number INV-2026-0042 as 01) and `INV_BANK_CHANGED` (vendor IBAN differs from 01) | Both findings need org history containing 01. With empty history it is low. |
| `04_contract_auto_renewal.pdf` | contract | **critical**: `CTR_AUTO_RENEWAL` (no notice period), `CTR_UNLIMITED_LIABILITY`, clause-model findings (auto-renewal, unlimited liability, exclusivity, data transfer) | It has a termination clause, so `CTR_MISSING_TERMINATION` must NOT fire. Governing law is New York. |
| `05_bank_statement.pdf` | bank_statement | **low** (balances reconcile: 12,450.00 + 6,700.00 − 3,826.49 = 15,323.51) | 8 transactions in a Debit/Credit/Balance table. |
| `06_receipt.pdf` | receipt | **low** | Narrow thermal-receipt page. Total 24.65, VISA ending 4821 (masked, so it is not PII exposure). |
| `07_invoice_scanned.jpg` | invoice | **low** | Rasterised at 200 DPI, rotated 1.3°, blurred, with Gaussian noise, JPEG q72. Exercises PaddleOCR (about 6 s/page on CPU after warm-up). Total 1,365.32. |
| `08_letter.docx` | letter | **low** | DOCX. The page image is rendered with Pillow, and the text comes natively from python-docx. |
| `09_purchase_order.pdf` | purchase_order | **low** | PO-78110, total 2,007.14. |
| `10_insurance_claim.pdf` | insurance_claim | **low** | Claim CLM-2026-118734, policy POL-HO-4471920, amount USD 7,850.00. Contains PII (name, phone, email). |
| `11_id_card_expired.pdf` | id_document | **high**: `ID_EXPIRED` (expired 2025-06-02) | Driver licence card. |

`generate_samples.py` is the generator. The content is fixed (no randomness except the seeded scan noise).
