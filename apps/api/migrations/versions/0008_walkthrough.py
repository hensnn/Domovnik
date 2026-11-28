"""Obchůzka: průvodce plněním databáze místnost po místnosti

Tabulka ``walkthrough_marks`` drží, která umístění už uživatel při obchůzce prošel
(``done``) nebo vědomě vynechal (``skipped``). Umístění bez řádku ještě čeká. Postup je
společný pro celou domácnost a jde kdykoli přerušit – žádné „relace“ nejsou potřeba.

Revision ID: 0008
Revises: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE walkthrough_marks (
          id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          location_id  uuid NOT NULL UNIQUE REFERENCES locations(id) ON DELETE CASCADE,
          state        text NOT NULL CHECK (state IN ('done', 'skipped')),
          marked_by    uuid REFERENCES users(id) ON DELETE SET NULL,
          marked_at    timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE TRIGGER walkthrough_marks_audit_trg AFTER INSERT OR UPDATE OR DELETE "
        "ON walkthrough_marks FOR EACH ROW EXECUTE FUNCTION audit_row()"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS walkthrough_marks")
