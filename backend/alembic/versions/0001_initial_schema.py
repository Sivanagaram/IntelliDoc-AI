"""initial schema (docs/architecture/03-database-schema.md)

Revision ID: 0001
Revises:
Create Date: 2026-12-08

Notes / deliberate deviations (see docs/modules/backend.md):
- `citext` is used for emails when the extension is available. The embedded pgserver build has no
  contrib extensions, so we fall back to `text` + CHECK (email = lower(email)); the app lower-cases emails.
- `pgcrypto` is created when available; `gen_random_uuid()` is core since PG13 so it is not required.
- `risk_findings.category text` added (the API `Finding.category` and the `?category` filter need it).
"""
from sqlalchemy import text

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


ENUMS = """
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
"""

TABLES = """
CREATE TABLE organizations (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name          text NOT NULL,
  slug          text NOT NULL UNIQUE,
  settings      jsonb NOT NULL DEFAULT '{{}}',
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE users (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id          uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  email           {email_type} NOT NULL UNIQUE {email_check},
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
CREATE INDEX ix_refresh_tokens_user ON refresh_tokens(user_id);

CREATE TABLE invitations (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  email       {email_type} NOT NULL {email_check},
  role        user_role NOT NULL,
  token_hash  text NOT NULL UNIQUE,
  expires_at  timestamptz NOT NULL,
  accepted_at timestamptz,
  invited_by  uuid REFERENCES users(id),
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_invitations_org ON invitations(org_id);

CREATE TABLE audit_logs (
  id            bigserial PRIMARY KEY,
  org_id        uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  actor_user_id uuid REFERENCES users(id) ON DELETE SET NULL,
  action        text NOT NULL,
  target_type   text,
  target_id     uuid,
  metadata      jsonb NOT NULL DEFAULT '{{}}',
  ip_address    inet,
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_audit_org_time ON audit_logs(org_id, created_at DESC);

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
  language        text,
  status          document_status NOT NULL DEFAULT 'uploaded',
  doc_type        doc_type,
  risk_score      numeric(5,2),
  risk_level      risk_level,
  tags            text[] NOT NULL DEFAULT '{{}}',
  error_message   text,
  full_text_tsv   tsvector,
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
  page_number     int NOT NULL,
  width_px        int NOT NULL,
  height_px       int NOT NULL,
  dpi             int NOT NULL DEFAULT 300,
  image_key       text NOT NULL,
  has_text_layer  boolean NOT NULL DEFAULT false,
  rotation_deg    int NOT NULL DEFAULT 0,
  text            text,
  ocr_json        jsonb,
  ocr_confidence  numeric(4,3),
  ocr_engine      text,
  created_at      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (document_id, page_number)
);
CREATE INDEX ix_pages_org ON document_pages(org_id);

CREATE TABLE processing_jobs (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  status         job_status NOT NULL DEFAULT 'queued',
  stages         stage_key[] NOT NULL,
  priority       smallint NOT NULL DEFAULT 5,
  attempts       int NOT NULL DEFAULT 0,
  max_attempts   int NOT NULL DEFAULT 3,
  locked_by      text,
  locked_at      timestamptz,
  run_after      timestamptz NOT NULL DEFAULT now(),
  error          text,
  requested_by   uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  finished_at    timestamptz
);
CREATE INDEX ix_jobs_claim ON processing_jobs(status, priority, run_after) WHERE status = 'queued';
CREATE INDEX ix_jobs_doc   ON processing_jobs(document_id);
CREATE INDEX ix_jobs_org   ON processing_jobs(org_id, created_at DESC);

CREATE TABLE job_stage_runs (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id         uuid NOT NULL REFERENCES processing_jobs(id) ON DELETE CASCADE,
  stage          stage_key NOT NULL,
  status         job_status NOT NULL,
  progress_pct   smallint NOT NULL DEFAULT 0,
  message        text,
  model_versions jsonb NOT NULL DEFAULT '{{}}',
  metrics        jsonb NOT NULL DEFAULT '{{}}',
  error          text,
  started_at     timestamptz,
  finished_at    timestamptz,
  UNIQUE (job_id, stage)
);

CREATE TABLE document_classifications (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  doc_type       doc_type NOT NULL,
  confidence     numeric(4,3) NOT NULL,
  probabilities  jsonb NOT NULL,
  model_name     text NOT NULL,
  model_version  text NOT NULL,
  is_current     boolean NOT NULL DEFAULT true,
  is_manual      boolean NOT NULL DEFAULT false,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_class_current ON document_classifications(document_id) WHERE is_current;
CREATE INDEX ix_class_org ON document_classifications(org_id);

CREATE TABLE extracted_entities (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  page_id        uuid REFERENCES document_pages(id) ON DELETE CASCADE,
  label          text NOT NULL,
  text           text NOT NULL,
  normalized     text,
  char_start     int, char_end int,
  bbox           numeric[4],
  confidence     numeric(4,3) NOT NULL,
  is_pii         boolean NOT NULL DEFAULT false,
  source         text NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_entities_doc ON extracted_entities(document_id);
CREATE INDEX ix_entities_org_label_norm ON extracted_entities(org_id, label, normalized);

CREATE TABLE extracted_fields (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  page_id        uuid REFERENCES document_pages(id) ON DELETE SET NULL,
  field_key      text NOT NULL,
  value_text     text,
  value_number   numeric(18,4),
  value_date     date,
  value_json     jsonb,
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
  target_id      uuid,
  old_value      jsonb,
  new_value      jsonb NOT NULL,
  reviewer_id    uuid REFERENCES users(id) ON DELETE SET NULL,
  exported_at    timestamptz,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_corrections_export ON review_corrections(target_type, exported_at);
CREATE INDEX ix_corrections_org ON review_corrections(org_id);

CREATE TABLE document_chunks (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  page_number    int NOT NULL,
  chunk_index    int NOT NULL,
  text           text NOT NULL,
  token_count    int NOT NULL,
  bbox           numeric[4],
  faiss_id       bigint NOT NULL,
  embedding_model text NOT NULL,
  text_tsv       tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
  created_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, faiss_id),
  UNIQUE (document_id, chunk_index)
);
CREATE INDEX ix_chunks_doc ON document_chunks(document_id);
CREATE INDEX ix_chunks_tsv ON document_chunks USING gin(text_tsv);
CREATE SEQUENCE faiss_id_seq;

CREATE TABLE ml_models (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name           text NOT NULL,
  task           model_task NOT NULL,
  version        text NOT NULL,
  framework      text NOT NULL,
  artifact_uri   text NOT NULL,
  metrics        jsonb NOT NULL DEFAULT '{{}}',
  training_data  jsonb NOT NULL DEFAULT '{{}}',
  is_active      boolean NOT NULL DEFAULT false,
  activated_by   uuid REFERENCES users(id),
  activated_at   timestamptz,
  created_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (name, version)
);
CREATE UNIQUE INDEX ux_models_active ON ml_models(name) WHERE is_active;

CREATE TABLE risk_rules (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid REFERENCES organizations(id) ON DELETE CASCADE,
  code           text NOT NULL,
  name           text NOT NULL,
  description    text,
  category       text NOT NULL,
  applies_to     doc_type[] NOT NULL,
  severity       risk_level NOT NULL,
  weight         numeric(4,2) NOT NULL DEFAULT 1.0,
  definition     jsonb NOT NULL,
  is_enabled     boolean NOT NULL DEFAULT true,
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE NULLS NOT DISTINCT (org_id, code)
);

CREATE TABLE risk_assessments (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  score          numeric(5,2) NOT NULL,
  level          risk_level NOT NULL,
  component_scores jsonb NOT NULL,
  model_versions jsonb NOT NULL,
  is_current     boolean NOT NULL DEFAULT true,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_risk_current ON risk_assessments(document_id) WHERE is_current;
CREATE INDEX ix_risk_org ON risk_assessments(org_id);

CREATE TABLE risk_findings (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  assessment_id  uuid NOT NULL REFERENCES risk_assessments(id) ON DELETE CASCADE,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  rule_id        uuid REFERENCES risk_rules(id) ON DELETE SET NULL,
  source         finding_source NOT NULL,
  code           text NOT NULL,
  title          text NOT NULL,
  category       text,
  severity       risk_level NOT NULL,
  score_contribution numeric(5,2) NOT NULL,
  evidence       jsonb NOT NULL,
  explanation    text,
  status         finding_status NOT NULL DEFAULT 'open',
  status_by      uuid REFERENCES users(id),
  status_note    text,
  status_at      timestamptz,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_findings_org_status ON risk_findings(org_id, status, severity);
CREATE INDEX ix_findings_doc ON risk_findings(document_id);
CREATE INDEX ix_findings_assessment ON risk_findings(assessment_id);

CREATE TABLE document_summaries (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  kind           text NOT NULL DEFAULT 'executive',
  content        text NOT NULL,
  key_points     jsonb,
  provider       text NOT NULL,
  model          text NOT NULL,
  prompt_version text NOT NULL,
  input_tokens   int, output_tokens int,
  created_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (document_id, kind)
);
CREATE INDEX ix_summaries_org ON document_summaries(org_id);

CREATE TABLE chat_sessions (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  user_id        uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title          text,
  document_ids   uuid[] NOT NULL DEFAULT '{{}}',
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_chat_sessions_user ON chat_sessions(org_id, user_id, updated_at DESC);

CREATE TABLE chat_messages (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id     uuid NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
  role           chat_role NOT NULL,
  content        text NOT NULL,
  citations      jsonb NOT NULL DEFAULT '[]',
  provider       text, model text,
  input_tokens   int, output_tokens int,
  latency_ms     int,
  feedback       smallint,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_chat_messages_session ON chat_messages(session_id, created_at);
"""

AUDIT_TRIGGER = """
CREATE FUNCTION audit_logs_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  -- Allow changes that are cascades from FK actions (org deletion, user deletion -> SET NULL).
  IF pg_trigger_depth() > 1 THEN
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
  END IF;
  IF TG_OP = 'DELETE' AND NOT EXISTS (SELECT 1 FROM organizations o WHERE o.id = OLD.org_id) THEN
    RETURN OLD;
  END IF;
  RAISE EXCEPTION 'audit_logs is append-only (% rejected)', TG_OP USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER trg_audit_logs_append_only BEFORE UPDATE OR DELETE ON audit_logs
  FOR EACH ROW EXECUTE FUNCTION audit_logs_append_only();
"""

VIEWS = """
CREATE VIEW v_org_document_stats AS
SELECT org_id, status, doc_type, risk_level, date_trunc('day', created_at) AS day, count(*) AS n
FROM documents WHERE deleted_at IS NULL GROUP BY 1,2,3,4,5;

CREATE VIEW v_stage_latency AS
SELECT j.org_id, s.stage, date_trunc('day', s.finished_at) AS day,
       percentile_cont(0.5)  WITHIN GROUP (ORDER BY (s.metrics->>'duration_ms')::int) AS p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY (s.metrics->>'duration_ms')::int) AS p95_ms
FROM job_stage_runs s JOIN processing_jobs j ON j.id = s.job_id
WHERE s.status = 'succeeded' GROUP BY 1,2,3;
"""


def _split(sql: str) -> list[str]:
    """Split a SQL script on ';' while respecting '...' literals and $$ bodies."""
    out, buf, in_q, in_dollar, i = [], [], False, False, 0
    while i < len(sql):
        ch = sql[i]
        if not in_q and sql.startswith("$$", i):
            in_dollar = not in_dollar
            buf.append("$$")
            i += 2
            continue
        if ch == "'" and not in_dollar:
            in_q = not in_q
        if ch == ";" and not in_q and not in_dollar:
            stmt = "".join(buf).strip()
            if stmt:
                out.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        out.append(tail)
    return out


def _run(sql: str) -> None:
    for stmt in _split(sql):
        op.execute(text(stmt))


def _available(ext: str) -> bool:
    bind = op.get_bind()
    return bool(bind.execute(text("SELECT count(*) FROM pg_available_extensions WHERE name = :n"), {"n": ext}).scalar())


def upgrade() -> None:
    has_citext = _available("citext")
    if _available("pgcrypto"):
        op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    if has_citext:
        op.execute("CREATE EXTENSION IF NOT EXISTS citext")
        email_type, email_check = "citext", ""
    else:
        email_type, email_check = "text", "CHECK (email = lower(email))"
    _run(ENUMS)
    _run(TABLES.format(email_type=email_type, email_check=email_check))
    _run(AUDIT_TRIGGER)
    _run(VIEWS)


def downgrade() -> None:
    _run("""
DROP VIEW IF EXISTS v_stage_latency; DROP VIEW IF EXISTS v_org_document_stats;
DROP TABLE IF EXISTS chat_messages, chat_sessions, document_summaries, risk_findings, risk_assessments, risk_rules,
  ml_models, document_chunks, review_corrections, extracted_fields, extracted_entities, document_classifications,
  job_stage_runs, processing_jobs, document_pages, documents, audit_logs, invitations, refresh_tokens, users,
  organizations CASCADE;
DROP SEQUENCE IF EXISTS faiss_id_seq;
DROP FUNCTION IF EXISTS audit_logs_append_only();
DROP TYPE IF EXISTS user_role, document_status, doc_type, job_status, stage_key, risk_level, finding_source,
  finding_status, chat_role, correction_target, model_task;
""")
