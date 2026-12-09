# How IntelliDoc AI works

Open this file in VS Code's Markdown preview (Ctrl+Shift+V) or on GitHub to see the diagrams rendered.

## 1. End-to-end flow

```mermaid
flowchart TD
    U([User in browser]) -->|1. log in| FE[React app<br/>localhost:5173]
    FE -->|2. upload PDF / image / DOCX| API[FastAPI backend<br/>:8000]
    API -->|validate type and size,<br/>SHA-256 duplicate check| ST[(File storage)]
    API -->|create document + job| DB[(PostgreSQL)]
    API -.->|live progress via SSE| FE

    DB -->|worker claims the job| W[Pipeline worker]

    subgraph PIPE [7-stage processing pipeline]
        direction TB
        S1[1 Preprocess<br/>PDF→page images, deskew, denoise] --> S2[2 OCR<br/>PaddleOCR, or the native PDF text]
        S2 --> S3[3 Classify<br/>invoice / contract / bank statement …]
        S3 --> S4[4 Extract<br/>spaCy entities + key fields + PII]
        S4 --> S5[5 Embed & index<br/>MiniLM vectors → FAISS]
        S5 --> S6[6 Risk<br/>rules + anomaly model + clause model]
        S6 --> S7[7 Summarize<br/>Gemini / OpenAI, or the local extractive fallback]
    end

    W --> S1
    S7 --> DONE{Needs human review?}
    DONE -->|low confidence or critical risk| RV[Status: needs_review]
    DONE -->|no| OK[Status: completed]

    RV --> REV[Reviewer corrects fields / class<br/>in the Review screen]
    REV -->|corrections saved| DB
    REV -.->|exported for retraining| TR[ML training scripts]

    OK --> USE
    REV --> USE
    subgraph USE [What the user can do next]
        direction LR
        D1[Dashboard<br/>KPIs & risk trends]
        D2[Viewer<br/>highlights on the page]
        D3[Risk findings<br/>confirm / dismiss]
        D4[Semantic search<br/>FAISS + keyword]
        D5[Chat Q&A<br/>answers with citations]
    end
```

## 2. How the risk score is computed

```mermaid
flowchart LR
    F[Extracted fields,<br/>entities, text] --> R1[Rule engine<br/>15 rules: total mismatch,<br/>duplicate invoice, expired ID …]
    F --> R2[Anomaly model<br/>IsolationForest on amounts,<br/>dates, vendor history]
    F --> R3[Clause model<br/>PyTorch: auto-renewal,<br/>unlimited liability …]
    R1 --> FU[Weighted fusion<br/>0–100 score]
    R2 --> FU
    R3 --> FU
    FU --> L{Level}
    L -->|under 30| LOW[low]
    L -->|30–59| MED[medium]
    L -->|60–84| HIGH[high]
    L -->|85+ or any critical rule| CRIT[critical → review]
```

## 3. How a chat question is answered (RAG)

```mermaid
flowchart LR
    Q[User question] --> E[Embed question<br/>MiniLM]
    E --> S[Hybrid search<br/>FAISS + keyword, this org only]
    S --> C[Top matching chunks]
    C --> P{LLM key configured?}
    P -->|yes| LLM[Gemini / OpenAI<br/>PII redacted before sending]
    P -->|no| EX[Extractive answer<br/>best sentences from your docs]
    LLM --> A[Answer with n citations]
    EX --> A
    A -->|streamed| UI[Chat screen<br/>click a citation → viewer]
```
