"""Učení ze zvyků: opakované opravy návrhů AI

Tabulka ``ai_habits`` je počítadlo. Když uživatel při kontrole nálezů z fotky opakovaně
opraví totéž (AI navrhla kategorii A, on zvolil B; věci z kategorie C ukládá do umístění L),
nabídne se z toho pravidlo do knihovny znalostí. Audit trigger tu záměrně není – řádek se
mění při každé opravě a v auditu by byl jen šum; přijetí pravidla audituje ``ai_knowledge``.

Revision ID: 0010
Revises: 0009
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE ai_habits (
          id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          kind          text NOT NULL CHECK (kind IN ('category', 'location')),
          from_key      text NOT NULL,
          to_key        text NOT NULL,
          from_label    text NOT NULL,
          to_label      text NOT NULL,
          to_id         uuid,
          count         int NOT NULL DEFAULT 1 CHECK (count > 0),
          last_seen_at  timestamptz NOT NULL DEFAULT now(),
          status        text NOT NULL DEFAULT 'open'
                        CHECK (status IN ('open', 'accepted', 'dismissed')),
          knowledge_id  uuid REFERENCES ai_knowledge(id) ON DELETE SET NULL,
          UNIQUE (kind, from_key, to_key)
        )
        """
    )
    op.execute("CREATE INDEX ai_habits_open_idx ON ai_habits (status, count DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ai_habits")
