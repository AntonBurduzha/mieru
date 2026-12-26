"""password reset: the reset_password purpose and outbox_emails.expires_at

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
  op.drop_constraint(op.f("ck_email_tokens_purpose"), "email_tokens", type_="check")
  op.create_check_constraint(
    op.f("ck_email_tokens_purpose"), "email_tokens", "purpose IN ('verify_email', 'reset_password')"
  )
  # The default keeps the api of the release before working: it inserts without the column
  op.add_column(
    "outbox_emails",
    sa.Column(
      "expires_at",
      sa.DateTime(timezone=True),
      server_default=sa.text("now() + interval '24 hours'"),
      nullable=False,
    ),
  )
  # Every row queued so far carries a verify link or none: they lived 24 h from their queueing
  op.execute("UPDATE outbox_emails SET expires_at = created_at + interval '24 hours'")


def downgrade() -> None:
  op.drop_column("outbox_emails", "expires_at")
  # The old CHECK can't hold with them, and the old code can't use them
  op.execute("DELETE FROM email_tokens WHERE purpose = 'reset_password'")
  op.drop_constraint(op.f("ck_email_tokens_purpose"), "email_tokens", type_="check")
  op.create_check_constraint(
    op.f("ck_email_tokens_purpose"), "email_tokens", "purpose IN ('verify_email')"
  )
