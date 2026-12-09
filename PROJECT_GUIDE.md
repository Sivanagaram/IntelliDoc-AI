# IntelliDoc AI: Project Guide

A plain-language guide to what this application is, how it works, how to run it, and how to test it with the documents in `test-documents/`.

---

## 1. What is IntelliDoc AI?

IntelliDoc AI reads business documents (invoices, contracts, bank statements, receipts, ID cards, purchase orders, insurance claims and letters) and automatically:

1. **Reads the text**, including scanned images (OCR).
2. **Works out the document type** (invoice, contract …).
3. **Pulls out the important data**: totals, dates, invoice numbers, names, IBANs, and personal data (PII).
4. **Detects risk**: wrong totals, duplicate invoices, a changed bank account, expired IDs, risky contract clauses, and unusual amounts.
5. **Lets you search** all documents by meaning, not just keywords.
6. **Answers questions** about your documents in a chat, citing the page each answer came from.
7. **Sends uncertain documents to a human reviewer**, whose corrections can be used to retrain the models.

---

## 2. What's inside

| Part | Folder | What it does |
|---|---|---|
| **Frontend** | `frontend/` | The website you use (React + TypeScript + Vite), on http://localhost:5173 |
| **Backend** | `backend/` | The API (FastAPI) on :8000, the database (PostgreSQL), and the background worker that processes documents |
| **ML engine** | `ml/` | OCR, classification, extraction, risk models, search and Q&A |
| **Data** | `data/` | Database files, uploaded files, the search index and trained models (created automatically) |
| **Test files** | `test-documents/` | Documents to upload for testing (see section 6) |
| **Docs** | `docs/` | Architecture, flowcharts, QA report |

### Screens in the app
- **Dashboard:** totals, risk distribution, risk trend, top findings, processing speed.
- **Documents:** upload (drag and drop), live progress, filter and search the list.
- **Document viewer:** the page image with coloured boxes on fields, entities and risk evidence; tabs for Summary, Fields, Entities, Risk, Text and Similar.
- **Review:** documents that need a human check; fix fields, change the type, mark as reviewed.
- **Risk findings:** all detected risks; confirm or dismiss them, ask for an explanation.
- **Risk rules:** view, enable or disable, edit and test rules.
- **Search:** search by meaning across all documents.
- **Chat:** ask questions and get answers with clickable citations.
- **Admin:** users and invitations, organisation settings, AI models, audit log, job queue.

---

## 3. How the app works

```
 You upload a file
        │
        ▼
 Backend checks it (type, size, duplicate) ──► saves it ──► queues a job
        │
        ▼
 Worker runs 7 steps (you see live progress on screen):
   1. Preprocess ─ convert pages to images, straighten and clean them
   2. OCR        ─ read the text (PaddleOCR for scans, built-in text for normal PDFs)
   3. Classify   ─ decide the document type (machine-learning model)
   4. Extract    ─ find totals, dates, numbers, names, PII (spaCy + rules)
   5. Index      ─ turn text into vectors for meaning-based search (FAISS)
   6. Risk       ─ 15 rules + anomaly model + contract-clause model → score 0–100
   7. Summary    ─ short summary of the document
        │
        ▼
 Uncertain or critical risk? ── yes ─► "Needs review" (a person checks it)
        │ no
        ▼
 "Completed" → shown in Dashboard, Viewer, Risk, Search and Chat
```

**Risk levels:** under 30 = low · 30–59 = medium · 60–84 = high · 85+ = critical (also forced when a critical rule fires).

Diagrams with more detail: `docs/architecture/flowchart.md` (press Ctrl+Shift+V in VS Code to view).

---

## 4. Is everything free? (yes)

Everything the app uses right now is **free and open source**, and **no paid service is called**. This was checked twice: by the license of every installed package, and by scanning the code for external services.

| What | Used for | Cost |
|---|---|---|
| React, Vite, TypeScript, Tailwind and 101 frontend packages | Website | Free (MIT / ISC / Apache / BSD) |
| FastAPI, SQLAlchemy and ~157 Python packages | Backend | Free (MIT / BSD / Apache; 2 small LGPL libraries, also free) |
| PostgreSQL 16 (embedded via `pgserver`) | Database | Free (PostgreSQL License, Apache-2.0) |
| PaddleOCR (PP-OCRv5 models) | Reading scanned text | Free (Apache-2.0), runs on your PC |
| spaCy + `en_core_web_sm` | Names, dates, organisations | Free (MIT), runs on your PC |
| Sentence-Transformers `all-MiniLM-L6-v2` | Meaning-based search | Free (Apache-2.0), runs on your PC |
| FAISS, scikit-learn, PyTorch | Search index, classifier, anomaly and clause models | Free (MIT / BSD), runs on your PC |
| Classifier, anomaly and clause models | Trained by this project | Free (our own files in `data/models/`) |

**Gemini and OpenAI.** The code contains *optional* connectors for them, but they are **switched off**: no API key exists on this machine, and the app only calls them when a key is added to `backend/.env`. Without a key, summaries and chat use a **local, free "extractive" method** (it picks the best sentences from your documents, and the answers are labelled `extractive`). The audit log confirms every AI call so far was `extractive`.
**Project rule: no API keys are ever added.** OpenAI is paid and Gemini is metered, so this project stays on the free local method permanently. The rule is recorded in `CLAUDE.md`.

**Will it ever produce a bill, even after years of use?** No. Nothing here is a trial, subscription or time-limited edition, and none of the licenses (MIT, BSD, Apache-2.0, PostgreSQL License, LGPL) expire or charge per use. The app runs entirely on your own computer: no cloud server, cloud database or paid API is involved, so there is nothing that *could* send you a bill. By project rule, no paid API keys are ever added, and the app is never moved to a paid cloud host or a cloud database.

**The database:** **PostgreSQL 16.2 community edition**, the standard open-source PostgreSQL, run locally through `pgserver` (Apache-2.0). The PostgreSQL License lets you use it free forever, with no user or data limits and no "enterprise" upgrade required. Your data stays in `data/pg/` on your disk.

**Internet use:** only once, to download the free models (MiniLM from Hugging Face, PaddleOCR models, the spaCy model from GitHub). They're already downloaded on this PC, so the app runs offline.

---

## 5. How to run

### First time only
```powershell
cd d:\work\AI-ML-Project\IntelliDoc-AI
pwsh -File scripts/setup.ps1
```

### Every time (two terminals)
**Terminal 1: backend** (database + API + worker)
```powershell
cd d:\work\AI-ML-Project\IntelliDoc-AI\backend
.\.venv\Scripts\python.exe scripts\dev.py
```
Wait for `[dev] API on http://127.0.0.1:8000/api/v1`. Check http://127.0.0.1:8000/health → `{"status":"ok"}`.

**Terminal 2: frontend** (website)
```powershell
cd d:\work\AI-ML-Project\IntelliDoc-AI\frontend
npm run dev
```
Open **http://localhost:5173**.

Or start both at once: `pwsh -File scripts/run_dev.ps1`.

**Stop:** press **Ctrl+C** in each terminal.

**First login:** click **Register**, enter an organisation name, your name, email and password. You become the admin.

---

## 6. Test documents (`test-documents/`)

Upload them on the **Documents** page (Upload → drag the files in). **Upload them in the order listed.** Duplicate detection compares a document with ones uploaded earlier, so 03 needs 01 first, and 17 needs 16 first.
These results were checked against the real models.

### `test-documents/samples/` (11 files)
| File | Expected type | Expected risk | What it tests |
|---|---|---|---|
| 01_invoice_clean.pdf | invoice | low | Normal invoice; total 2,180.64 |
| 02_invoice_total_mismatch.pdf | invoice | **high** | 4,200 + 420 ≠ 5,000 · round amount · anomaly |
| 03_invoice_duplicate_number.pdf | invoice | **critical** | Same invoice number as 01 + vendor bank account changed |
| 04_contract_auto_renewal.pdf | contract | **critical** | Auto-renewal with no notice period, unlimited liability, exclusivity, data transfer |
| 05_bank_statement.pdf | bank_statement | low | Balances reconcile |
| 06_receipt.pdf | receipt | low | Small shop receipt |
| 07_invoice_scanned.jpg | invoice | low | **Scanned image**: tests OCR (total 1,365.32) |
| 08_letter.docx | letter | low | Word document |
| 09_purchase_order.pdf | purchase_order | low | PO-78110 |
| 10_insurance_claim.pdf | insurance_claim | low | Contains personal data (name, phone, email) |
| 11_id_card_expired.pdf | id_document | **high** | ID expired in 2025 |

### `test-documents/new-tests/` (6 new files, covering rules the samples don't)
| File | Expected type | Expected risk | Findings you should see |
|---|---|---|---|
| 12_invoice_future_date.pdf | invoice | medium (47) | `INV_FUTURE_DATE`, `INV_DUE_BEFORE_ISSUE` |
| 13_invoice_card_number.pdf | invoice | medium (41) | `PII_EXPOSURE`: full card number and SSN printed |
| 14_contract_no_termination.pdf | contract | medium (50) | `CTR_MISSING_TERMINATION`, penalty clause, non-compete clause* |
| 15_bank_statement_mismatch.pdf | bank_statement | **high** (72) | `BANK_BALANCE_INCONSISTENT` (closing balance off by 1,500) + anomaly |
| 16_invoice_clean_marketing.pdf | invoice | low (4) | Clean GBP invoice, total 7,428.00 |
| 17_invoice_duplicate_of_16.pdf | invoice | **critical** (85) | `INV_DUP_NUMBER` + `INV_BANK_CHANGED` (needs 16 uploaded first) |

\* The clause model also flags an "auto-renewal" clause on file 14, which the contract does not contain. This is a known false positive (the models are trained on synthetic data), and you can **Dismiss** it on the Risk tab.

### Things to try after uploading
1. **Dashboard:** counts and charts update.
2. Open **02_invoice_total_mismatch.pdf** → **Risk** tab → red boxes on the page show the wrong numbers.
3. **Review** page → open a document → change a field → **Complete review**.
4. **Risk findings** → **Confirm** or **Dismiss** a finding, or click **Explain**.
5. **Search** → type `automatic renewal of the agreement` → the contract appears.
6. **Chat** → ask *"What is the total due on the clean invoice?"* → answer **2,180.64** with a citation; click it to jump to the page.
7. Make the browser narrow (phone size): the menu becomes a ☰ drawer.

---

## 7. Common problems

| Problem | Fix |
|---|---|
| Website shows "Network error" or login fails | The backend isn't running; start Terminal 1 and wait for the "API on" line |
| `Port 8000 is already in use` | An old backend is still open; close it or run `Get-Process python \| Stop-Process` |
| First search or upload is slow | AI models load on first use (~1 min). http://127.0.0.1:8000/health/ready shows `"warm": true` when ready |
| "waiting for PostgreSQL (crash recovery?)" at start | Normal after the window was closed without Ctrl+C; wait up to a minute |
| Too many login attempts → error | Login is limited to 5 per minute per IP, and an account locks for 15 min after 10 wrong passwords |
| Red error in `tsconfig.app.json` in VS Code | Ctrl+Shift+P → "TypeScript: Restart TS Server" (the file is already fixed) |

---

## 8. Known limitations
- The AI models were trained on **synthetic (generated) documents**, so accuracy on real documents will be lower than in testing. Corrections made in Review can be exported to retrain them.
- Because the project uses only free local AI (no paid LLM), chat and summary answers are **sentences taken from your documents**, not written explanations.
- Built and tested on Windows 11, on CPU (no GPU needed).

More detail: `docs/coordination/final-qa-report.md` (full test results), `docs/architecture/` (design), `README.md`.
