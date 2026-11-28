"""Úvodní dotazník (přizpůsobení aplikace)

Tabulka ``onboarding_responses`` drží odpovědi na dotazník a to, co se podle nich nastavilo
(včetně předchozích hodnot nastavení, aby šla změna vrátit). ``scope = 'household'`` vyplňuje
admin za celou domácnost, ``scope = 'user'`` každý uživatel za sebe.

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE onboarding_responses (
          id                     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          scope                  text NOT NULL CHECK (scope IN ('household', 'user')),
          user_id                uuid REFERENCES users(id) ON DELETE CASCADE,
          questionnaire_version  int NOT NULL,
          status                 text NOT NULL DEFAULT 'applied'
                                 CHECK (status IN ('applied', 'skipped', 'reverted')),
          answers                jsonb NOT NULL DEFAULT '{}'::jsonb,
          profile                jsonb NOT NULL DEFAULT '{}'::jsonb,
          applied                jsonb NOT NULL DEFAULT '{}'::jsonb,
          created_by             uuid REFERENCES users(id) ON DELETE SET NULL,
          created_at             timestamptz NOT NULL DEFAULT now(),
          CHECK ((scope = 'household' AND user_id IS NULL)
              OR (scope = 'user' AND user_id IS NOT NULL))
        )
        """
    )
    op.execute(
        "CREATE INDEX onboarding_responses_latest_idx "
        "ON onboarding_responses (scope, user_id, created_at DESC)"
    )
    op.execute(
        "CREATE TRIGGER onboarding_responses_audit_trg AFTER INSERT OR UPDATE OR DELETE "
        "ON onboarding_responses FOR EACH ROW EXECUTE FUNCTION audit_row()"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS onboarding_responses")
