"""Rychlý příjem: zachyť teď, roztřiď později

Tabulka ``captures`` je fronta fotek a nadiktovaných / napsaných poznámek, které uživatel
uložil jedním klepnutím. AI je zpracuje později v dávce (šetří limity free tieru): z fotky
vznikne analýza ke kontrole, z textu návrh změn. Cizí klíče jsou ``ON DELETE SET NULL``,
aby smazání souboru, umístění nebo konverzace nikdy nezablokovala fronta.

Revision ID: 0009
Revises: 0008
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE captures (
          id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          kind                 text NOT NULL CHECK (kind IN ('photo', 'text')),
          file_id              uuid REFERENCES files(id) ON DELETE SET NULL,
          note                 text,
          context_location_id  uuid REFERENCES locations(id) ON DELETE SET NULL,
          status               text NOT NULL DEFAULT 'new' CHECK (status IN
                               ('new', 'processing', 'ready', 'done', 'failed', 'discarded')),
          analysis_id          uuid REFERENCES photo_analyses(id) ON DELETE SET NULL,
          change_set_id        uuid REFERENCES ai_change_sets(id) ON DELETE SET NULL,
          conversation_id      uuid REFERENCES ai_conversations(id) ON DELETE SET NULL,
          result               jsonb NOT NULL DEFAULT '{}'::jsonb,
          error                text,
          created_by           uuid REFERENCES users(id) ON DELETE SET NULL,
          created_at           timestamptz NOT NULL DEFAULT now(),
          claimed_at           timestamptz,
          processed_at         timestamptz
        )
        """
    )
    op.execute("CREATE INDEX captures_queue_idx ON captures (status, created_at)")
    op.execute("CREATE INDEX captures_owner_idx ON captures (created_by, created_at DESC)")
    op.execute(
        "CREATE TRIGGER captures_audit_trg AFTER INSERT OR UPDATE OR DELETE "
        "ON captures FOR EACH ROW EXECUTE FUNCTION audit_row()"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS captures")
