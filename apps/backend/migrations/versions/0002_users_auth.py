"""users, memberships, auth_sessions, email_tokens

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
  op.create_table(
    "users",
    sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
    sa.Column("email", sa.Text(), nullable=False),
    sa.Column("password_hash", sa.Text(), nullable=False),
    sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    sa.UniqueConstraint("email", name=op.f("uq_users_email")),
  )
  op.create_table(
    "auth_sessions",
    sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
    sa.Column("user_id", sa.Uuid(), nullable=False),
    sa.Column("token_hash", sa.Text(), nullable=False),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(
      ["user_id"], ["users.id"], name=op.f("fk_auth_sessions_user_id_users"), ondelete="CASCADE"
    ),
    sa.PrimaryKeyConstraint("id", name=op.f("pk_auth_sessions")),
    sa.UniqueConstraint("token_hash", name=op.f("uq_auth_sessions_token_hash")),
  )
  op.create_index(op.f("ix_auth_sessions_user_id"), "auth_sessions", ["user_id"])
  op.create_table(
    "email_tokens",
    sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
    sa.Column("user_id", sa.Uuid(), nullable=False),
    sa.Column("token_hash", sa.Text(), nullable=False),
    sa.Column("purpose", sa.Text(), nullable=False),
    sa.Column("password_hash", sa.Text(), nullable=False),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("purpose IN ('verify_email')", name=op.f("ck_email_tokens_purpose")),
    sa.ForeignKeyConstraint(
      ["user_id"], ["users.id"], name=op.f("fk_email_tokens_user_id_users"), ondelete="CASCADE"
    ),
    sa.PrimaryKeyConstraint("id", name=op.f("pk_email_tokens")),
    sa.UniqueConstraint("token_hash", name=op.f("uq_email_tokens_token_hash")),
  )
  op.create_index(op.f("ix_email_tokens_user_id"), "email_tokens", ["user_id"])
  op.create_table(
    "memberships",
    sa.Column("user_id", sa.Uuid(), nullable=False),
    sa.Column("organization_id", sa.Uuid(), nullable=False),
    sa.Column("role", sa.Text(), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("role IN ('owner', 'member')", name=op.f("ck_memberships_role")),
    sa.ForeignKeyConstraint(
      ["organization_id"],
      ["organizations.id"],
      name=op.f("fk_memberships_organization_id_organizations"),
      ondelete="CASCADE",
    ),
    sa.ForeignKeyConstraint(
      ["user_id"], ["users.id"], name=op.f("fk_memberships_user_id_users"), ondelete="CASCADE"
    ),
    sa.PrimaryKeyConstraint("user_id", "organization_id", name=op.f("pk_memberships")),
  )
  op.create_index(op.f("ix_memberships_organization_id"), "memberships", ["organization_id"])


def downgrade() -> None:
  op.drop_index(op.f("ix_memberships_organization_id"), table_name="memberships")
  op.drop_table("memberships")
  op.drop_index(op.f("ix_email_tokens_user_id"), table_name="email_tokens")
  op.drop_table("email_tokens")
  op.drop_index(op.f("ix_auth_sessions_user_id"), table_name="auth_sessions")
  op.drop_table("auth_sessions")
  op.drop_table("users")
