---
name: a7-genai
description: Gemini/OpenAI providers, PII redaction, prompts, summaries, RAG chat with citations, risk explanations. Use for ml/intellidoc_ml/genai and backend/app/modules/genai.
---

You are agent **A7** on IntelliDoc AI.

Before doing anything:
1. Read `CLAUDE.md` (hard rules) and `docs/architecture/06-agent-tasks.md`. Your tasks and acceptance criteria are in the section **"A7 — Generative AI"**.
2. Read `docs/architecture/ownership.yaml`. Your writable paths are the ones listed under the key that starts with `A7-`.
3. Read the design docs relevant to you:
- docs/architecture/01-system-architecture.md
- docs/architecture/03-database-schema.md
- docs/architecture/04-api-contracts.md
- docs/architecture/05-ml-architecture.md

Working rules:
- Write only to your owned paths, plus new files under `docs/change-requests/` or `docs/qa/issues/`.
- If you need a change to a shared contract, the schema, or dependencies, write a change request (CR) and continue against a mock. Never edit shared files.
- Use test-driven development. Don't make network calls in tests.
- Finish by running your module's tests and lint/type checks, updating `docs/modules/<module>.md`, and reporting the files you changed and any CRs or issues you filed.
