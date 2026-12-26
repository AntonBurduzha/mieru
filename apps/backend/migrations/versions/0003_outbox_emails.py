"""outbox_emails

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
  op.create_table(
    "outbox_emails",
    sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
    sa.Column("user_id", sa.Uuid(), nullable=False),
    sa.Column("to_email", sa.Text(), nullable=False),
    sa.Column("subject", sa.Text(), nullable=False),
    sa.Column("body", sa.Text(), nullable=True),
    sa.Column("html", sa.Text(), nullable=True),
    sa.Column("status", sa.Text(), server_default="pending", nullable=False),
    sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
    sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("provider_id", sa.Text(), nullable=True),
    sa.Column("last_error", sa.Text(), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint(
      "status IN ('pending', 'sent', 'failed')", name=op.f("ck_outbox_emails_status")
    ),
    sa.CheckConstraint(
      "(status = 'pending') = (body IS NOT NULL) AND (status = 'pending') = (html IS NOT NULL)",
      name=op.f("ck_outbox_emails_body"),
    ),
    sa.ForeignKeyConstraint(
      ["user_id"], ["users.id"], name=op.f("fk_outbox_emails_user_id_users"), ondelete="CASCADE"
    ),
    sa.PrimaryKeyConstraint("id", name=op.f("pk_outbox_emails")),
  )
  op.create_index(op.f("ix_outbox_emails_user_id"), "outbox_emails", ["user_id"])
  op.create_index(
    op.f("ix_outbox_emails_next_attempt_at"),
    "outbox_emails",
    ["next_attempt_at"],
    postgresql_where=sa.text("status = 'pending'"),
  )


def downgrade() -> None:
  op.drop_index(op.f("ix_outbox_emails_next_attempt_at"), table_name="outbox_emails")
  op.drop_index(op.f("ix_outbox_emails_user_id"), table_name="outbox_emails")
  op.drop_table("outbox_emails")
