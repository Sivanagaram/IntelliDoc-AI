# 03 — Database Schema (PostgreSQL 16)

Conventions:
- Primary keys are `UUID` (`gen_random_uuid()`, via `pgcrypto`).
- All tables have `created_at timestamptz NOT NULL DEFAULT now()`. Mutable tables also have `updated_at`.
- Tenant tables have `org_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE` plus an index whose leading column is `org_id`.
- Enums are Postgres `ENUM` types, mirrored in `backend/app/contracts/enums.py` and the generated TS types.
- Soft delete only on `documents` (`deleted_at`). Everything else cascades.
- The **Owner** column shows which agent's `models.py` declares the ORM class. A0 writes the whole of migration `0001`.

## Entity-relationship overview

```
organizations 1─* users 1─* refresh_tokens
organizations 1─* documents 1─* document_pages
                  documents 1─* processing_jobs 1─* job_stage_runs
                  documents 1─1 document_classifications (current)  [history kept, is_current flag]
                  documents 1─* extracted_entities  (page_id FK)
                  documents 1─* extracted_fields    (page_id FK)
                  documents 1─* document_chunks     (faiss_id unique per org)
                  documents 1─* risk_assessments 1─* risk_findings ─* risk_rules
                  documents 1─* document_summaries
organizations 1─* chat_sessions 1─* chat_messages (citations jsonb → chunks)
organizations 1─* review_corrections (polymorphic target)
ml_models (global)        audit_logs (per org)
```

## Enum types

```sql
CREATE TYPE user_role        AS ENUM ('admin','analyst','reviewer','viewer');
CREATE TYPE document_status  AS ENUM ('uploaded','queued','processing','needs_review','completed','failed');
CREATE TYPE doc_type         AS ENUM ('invoice','contract','bank_statement','id_document','purchase_order',
                                      'insurance_claim','receipt','letter','other');
CREATE TYPE job_status       AS ENUM ('queued','running','succeeded','failed','cancelled');
CREATE TYPE stage_key        AS ENUM ('preprocess','ocr','classify','extract','embed_index','risk','summarize');
CREATE TYPE risk_level       AS ENUM ('low','medium','high','critical');
CREATE TYPE finding_source   AS ENUM ('rule','anomaly_model','text_model','llm');
CREATE TYPE finding_status   AS ENUM ('open','confirmed','dismissed');
CREATE TYPE chat_role        AS ENUM ('user','assistant','system');
CREATE TYPE correction_target AS ENUM ('classification','field','entity','risk_finding');
CREATE TYPE model_task       AS ENUM ('classifier','ner','anomaly','text_risk','embedding');
```

## Tables

### Identity & tenancy — owner A1

```sql
CREATE TABLE organizations (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name          text NOT NULL,
  slug          text NOT NULL UNIQUE,
  settings      jsonb NOT NULL DEFAULT '{}',   -- {llm_provider, redact_pii, review_threshold, retention_days}
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE users (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id          uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  email           citext NOT NULL UNIQUE,
  full_name       text NOT NULL,
  password_hash   text NOT NULL,
  role            user_role NOT NULL DEFAULT 'analyst',
  is_active       boolean NOT NULL DEFAULT true,
  last_login_at   timestamptz,
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_users_org ON users(org_id);

CREATE TABLE refresh_tokens (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash  text NOT NULL UNIQUE,
  expires_at  timestamptz NOT NULL,
  revoked_at  timestamptz,
  replaced_by uuid REFERENCES refresh_tokens(id),
  user_agent  text,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE invitations (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  email       citext NOT NULL,
  role        user_role NOT NULL,
  token_hash  text NOT NULL UNIQUE,
  expires_at  timestamptz NOT NULL,
  accepted_at timestamptz,
  invited_by  uuid REFERENCES users(id),
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE audit_logs (
  id            bigserial PRIMARY KEY,
  org_id        uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  actor_user_id uuid REFERENCES users(id) ON DELETE SET NULL,   -- null = system/worker
  action        text NOT NULL,          -- 'document.upload', 'llm.call', 'risk.finding.dismiss' …
  target_type   text,
  target_id     uuid,
  metadata      jsonb NOT NULL DEFAULT '{}',  -- for llm.call: provider, model, prompt_sha256, tokens, redacted
  ip_address    inet,
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_audit_org_time ON audit_logs(org_id, created_at DESC);
-- Append-only: a trigger rejects UPDATE/DELETE (except cascade from org deletion).
```

### Documents & pipeline — owner A2 (pages' OCR columns written by A3)

```sql
CREATE TABLE documents (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id          uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  uploaded_by     uuid REFERENCES users(id) ON DELETE SET NULL,
  filename        text NOT NULL,
  mime_type       text NOT NULL,
  size_bytes      bigint NOT NULL,
  sha256          char(64) NOT NULL,
  storage_key     text NOT NULL,
  page_count      int,
  language        text,                      -- ISO 639-1, dominant
  status          document_status NOT NULL DEFAULT 'uploaded',
  doc_type        doc_type,                  -- denormalised from current classification
  risk_score      numeric(5,2),              -- denormalised from latest assessment
  risk_level      risk_level,
  tags            text[] NOT NULL DEFAULT '{}',
  error_message   text,
  full_text_tsv   tsvector,                  -- maintained by worker after OCR (keyword search)
  processed_at    timestamptz,
  deleted_at      timestamptz,
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, sha256)
);
CREATE INDEX ix_documents_org_status ON documents(org_id, status) WHERE deleted_at IS NULL;
CREATE INDEX ix_documents_org_type   ON documents(org_id, doc_type);
CREATE INDEX ix_documents_org_risk   ON documents(org_id, risk_level);
CREATE INDEX ix_documents_fts        ON documents USING gin(full_text_tsv);

CREATE TABLE document_pages (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id          uuid NOT NULL,
  document_id     uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  page_number     int NOT NULL,              -- 1-based
  width_px        int NOT NULL,
  height_px       int NOT NULL,
  dpi             int NOT NULL DEFAULT 300,
  image_key       text NOT NULL,             -- storage key of rendered PNG
  has_text_layer  boolean NOT NULL DEFAULT false,
  rotation_deg    int NOT NULL DEFAULT 0,
  -- written by OCR stage (A3):
  text            text,
  ocr_json        jsonb,     -- {blocks:[{type, bbox:[x0,y0,x1,y1], lines:[{text,bbox,conf}]}]}  bbox normalised 0..1
  ocr_confidence  numeric(4,3),
  ocr_engine      text,      -- 'paddleocr-2.x' | 'native'
  created_at      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (document_id, page_number)
);
CREATE INDEX ix_pages_org ON document_pages(org_id);

CREATE TABLE processing_jobs (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  status         job_status NOT NULL DEFAULT 'queued',
  stages         stage_key[] NOT NULL,       -- requested stages (full run or partial re-run)
  priority       smallint NOT NULL DEFAULT 5,
  attempts       int NOT NULL DEFAULT 0,
  max_attempts   int NOT NULL DEFAULT 3,
  locked_by      text,                       -- worker id
  locked_at      timestamptz,
  run_after      timestamptz NOT NULL DEFAULT now(),   -- backoff
  error          text,
  requested_by   uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  finished_at    timestamptz
);
CREATE INDEX ix_jobs_claim ON processing_jobs(status, priority, run_after) WHERE status = 'queued';
CREATE INDEX ix_jobs_doc   ON processing_jobs(document_id);

CREATE TABLE job_stage_runs (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id         uuid NOT NULL REFERENCES processing_jobs(id) ON DELETE CASCADE,
  stage          stage_key NOT NULL,
  status         job_status NOT NULL,
  progress_pct   smallint NOT NULL DEFAULT 0,
  message        text,
  model_versions jsonb NOT NULL DEFAULT '{}',   -- {"classifier":"1.2.0"}
  metrics        jsonb NOT NULL DEFAULT '{}',   -- {"duration_ms":1234,"pages":10}
  error          text,
  started_at     timestamptz,
  finished_at    timestamptz,
  UNIQUE (job_id, stage)
);
```

### Extraction — owner A4

```sql
CREATE TABLE document_classifications (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  doc_type       doc_type NOT NULL,
  confidence     numeric(4,3) NOT NULL,
  probabilities  jsonb NOT NULL,            -- {"invoice":0.91,"receipt":0.05,...}
  model_name     text NOT NULL,
  model_version  text NOT NULL,
  is_current     boolean NOT NULL DEFAULT true,
  is_manual      boolean NOT NULL DEFAULT false,   -- set by reviewer correction
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_class_current ON document_classifications(document_id) WHERE is_current;

CREATE TABLE extracted_entities (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  page_id        uuid REFERENCES document_pages(id) ON DELETE CASCADE,
  label          text NOT NULL,            -- PERSON, ORG, DATE, MONEY, GPE, IBAN, PAN, EMAIL, PHONE …
  text           text NOT NULL,
  normalized     text,                     -- ISO date, decimal amount, uppercase IBAN …
  char_start     int, char_end int,        -- offsets in page text
  bbox           numeric[4],               -- normalised 0..1
  confidence     numeric(4,3) NOT NULL,
  is_pii         boolean NOT NULL DEFAULT false,
  source         text NOT NULL,            -- 'spacy' | 'rule' | 'manual'
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_entities_doc ON extracted_entities(document_id);
CREATE INDEX ix_entities_org_label_norm ON extracted_entities(org_id, label, normalized);  -- cross-doc risk lookups

CREATE TABLE extracted_fields (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  page_id        uuid REFERENCES document_pages(id) ON DELETE SET NULL,
  field_key      text NOT NULL,            -- per-doctype schema, e.g. 'invoice_total'
  value_text     text,
  value_number   numeric(18,4),
  value_date     date,
  value_json     jsonb,                    -- for line_items and other composite values
  bbox           numeric[4],
  confidence     numeric(4,3) NOT NULL,
  is_manual      boolean NOT NULL DEFAULT false,
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (document_id, field_key)
);
CREATE INDEX ix_fields_org_key ON extracted_fields(org_id, field_key);

CREATE TABLE review_corrections (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  target_type    correction_target NOT NULL,
  target_id      uuid,                     -- field/entity/finding id; null for classification
  old_value      jsonb,
  new_value      jsonb NOT NULL,
  reviewer_id    uuid REFERENCES users(id) ON DELETE SET NULL,
  exported_at    timestamptz,              -- set when included in a training export
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_corrections_export ON review_corrections(target_type, exported_at);
```

### Search / embeddings — owner A6

```sql
CREATE TABLE document_chunks (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  page_number    int NOT NULL,
  chunk_index    int NOT NULL,
  text           text NOT NULL,
  token_count    int NOT NULL,
  bbox           numeric[4],               -- union bbox on page (for highlight)
  faiss_id       bigint NOT NULL,          -- int64 id inside the org's FAISS index
  embedding_model text NOT NULL,
  text_tsv       tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
  created_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, faiss_id),
  UNIQUE (document_id, chunk_index)
);
CREATE INDEX ix_chunks_doc ON document_chunks(document_id);
CREATE INDEX ix_chunks_tsv ON document_chunks USING gin(text_tsv);
CREATE SEQUENCE faiss_id_seq;              -- global monotonic id source

CREATE TABLE ml_models (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name           text NOT NULL,            -- 'doc-classifier', 'spacy-ner', 'risk-anomaly', 'risk-text'
  task           model_task NOT NULL,
  version        text NOT NULL,            -- semver
  framework      text NOT NULL,            -- 'sklearn' | 'pytorch' | 'spacy' | 'sentence-transformers'
  artifact_uri   text NOT NULL,            -- models/<name>/<version>/
  metrics        jsonb NOT NULL DEFAULT '{}',
  training_data  jsonb NOT NULL DEFAULT '{}',  -- {"export_id":..., "n_samples":...}
  is_active      boolean NOT NULL DEFAULT false,
  activated_by   uuid REFERENCES users(id),
  activated_at   timestamptz,
  created_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (name, version)
);
CREATE UNIQUE INDEX ux_models_active ON ml_models(name) WHERE is_active;
```

### Risk — owner A5

```sql
CREATE TABLE risk_rules (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid REFERENCES organizations(id) ON DELETE CASCADE,  -- NULL = global default rule
  code           text NOT NULL,            -- 'INV_DUP_NUMBER', 'CTR_AUTO_RENEWAL'
  name           text NOT NULL,
  description    text,
  category       text NOT NULL,            -- fraud | compliance | financial | pii | contractual
  applies_to     doc_type[] NOT NULL,      -- empty = all
  severity       risk_level NOT NULL,
  weight         numeric(4,2) NOT NULL DEFAULT 1.0,
  definition     jsonb NOT NULL,           -- rule DSL, see 05-ml-architecture.md §5.2
  is_enabled     boolean NOT NULL DEFAULT true,
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE NULLS NOT DISTINCT (org_id, code)
);

CREATE TABLE risk_assessments (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  score          numeric(5,2) NOT NULL,    -- 0..100
  level          risk_level NOT NULL,
  component_scores jsonb NOT NULL,         -- {"rules":62,"anomaly":40,"text_model":71}
  model_versions jsonb NOT NULL,
  is_current     boolean NOT NULL DEFAULT true,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_risk_current ON risk_assessments(document_id) WHERE is_current;

CREATE TABLE risk_findings (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  assessment_id  uuid NOT NULL REFERENCES risk_assessments(id) ON DELETE CASCADE,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  rule_id        uuid REFERENCES risk_rules(id) ON DELETE SET NULL,
  source         finding_source NOT NULL,
  code           text NOT NULL,
  title          text NOT NULL,
  severity       risk_level NOT NULL,
  score_contribution numeric(5,2) NOT NULL,
  evidence       jsonb NOT NULL,           -- [{text, page_number, bbox, field_key?, related_document_id?}]
  explanation    text,                     -- template or LLM-generated
  status         finding_status NOT NULL DEFAULT 'open',
  status_by      uuid REFERENCES users(id),
  status_note    text,
  status_at      timestamptz,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_findings_org_status ON risk_findings(org_id, status, severity);
CREATE INDEX ix_findings_doc ON risk_findings(document_id);
```

### GenAI — owner A7

```sql
CREATE TABLE document_summaries (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  kind           text NOT NULL DEFAULT 'executive',  -- executive | key_points | risk_explanation
  content        text NOT NULL,
  key_points     jsonb,
  provider       text NOT NULL,
  model          text NOT NULL,
  prompt_version text NOT NULL,
  input_tokens   int, output_tokens int,
  created_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (document_id, kind)
);

CREATE TABLE chat_sessions (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  user_id        uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title          text,
  document_ids   uuid[] NOT NULL DEFAULT '{}',   -- empty = whole org corpus
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_chat_sessions_user ON chat_sessions(org_id, user_id, updated_at DESC);

CREATE TABLE chat_messages (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id     uuid NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
  role           chat_role NOT NULL,
  content        text NOT NULL,
  citations      jsonb NOT NULL DEFAULT '[]',    -- [{chunk_id, document_id, page_number, score, snippet}]
  provider       text, model text,
  input_tokens   int, output_tokens int,
  latency_ms     int,
  feedback       smallint,                       -- -1 / 1 thumbs
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_chat_messages_session ON chat_messages(session_id, created_at);
```

### Dashboard support — owner A10 (views only, created in 0001)

```sql
CREATE VIEW v_org_document_stats AS
SELECT org_id, status, doc_type, risk_level, date_trunc('day', created_at) AS day, count(*) AS n
FROM documents WHERE deleted_at IS NULL GROUP BY 1,2,3,4,5;

CREATE VIEW v_stage_latency AS
SELECT j.org_id, s.stage, date_trunc('day', s.finished_at) AS day,
       percentile_cont(0.5)  WITHIN GROUP (ORDER BY (s.metrics->>'duration_ms')::int) AS p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY (s.metrics->>'duration_ms')::int) AS p95_ms
FROM job_stage_runs s JOIN processing_jobs j ON j.id = s.job_id
WHERE s.status = 'succeeded' GROUP BY 1,2,3;
```

## Data retention & deletion
- `DELETE /documents/{id}` sets `deleted_at`. A nightly job hard-deletes after `organizations.settings.retention_days` (default 30). That removes storage objects and the document's FAISS ids (`index.remove_ids`), and cascades to rows.
- `audit_logs` are kept for 1 year (partition by month once volume justifies it).
