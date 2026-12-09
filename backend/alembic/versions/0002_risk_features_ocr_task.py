"""risk_assessments.features (anomaly feature rows for HistoryLookup.numeric_history) + model_task 'ocr'

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08

Additive only.
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE risk_assessments ADD COLUMN IF NOT EXISTS features jsonb")
    op.execute("CREATE INDEX IF NOT EXISTS ix_risk_org_current_features ON risk_assessments (org_id, created_at DESC) "
               "WHERE is_current AND features IS NOT NULL")
    op.execute("ALTER TYPE model_task ADD VALUE IF NOT EXISTS 'ocr'")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_risk_org_current_features")
    op.execute("ALTER TABLE risk_assessments DROP COLUMN IF EXISTS features")
    # enum values cannot be dropped in PostgreSQL; 'ocr' stays.
