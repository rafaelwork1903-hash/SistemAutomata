"""webhook DLQ — webhook_deliveries table, indexes, grants and RLS

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-14

Idempotent by design: fresh installs already create ``webhook_deliveries``
via 0001's metadata-driven ``create_all`` (the model is registered there),
while deployments that ran 0001 before this revision get the table created
here. Re-running is safe either way.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db import rls

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "webhook_deliveries"


def _table_exists() -> bool:
    return sa.inspect(op.get_bind()).has_table(_TABLE)


def upgrade() -> None:
    if not _table_exists():
        op.create_table(
            _TABLE,
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column(
                "org_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("provider", sa.String(length=30), nullable=False, server_default="workflow"),
            sa.Column("event_type", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("endpoint_path", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("headers", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("payload", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column(
                "status",
                sa.String(length=20),
                nullable=False,
                server_default="pending",
            ),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("max_attempts", sa.Integer(), nullable=False, server_default=sa.text("5")),
            sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )

    # Indexes (IF NOT EXISTS keeps this idempotent across install paths).
    op.execute(f"CREATE INDEX IF NOT EXISTS ix_{_TABLE}_org_id ON {_TABLE} (org_id)")
    op.execute(f"CREATE INDEX IF NOT EXISTS ix_{_TABLE}_status ON {_TABLE} (status)")
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_{_TABLE}_retry_due "
        f"ON {_TABLE} (org_id, status, next_retry_at)"
    )

    # DML grants for the non-superuser application role (GRANT is idempotent).
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {_TABLE} TO {rls.quote_ident(rls.APP_ROLE)}")

    # Tenant isolation: ENABLE/FORCE RLS + tenant_isolation policy.
    for statement in rls.table_rls_statements(_TABLE):
        op.execute(statement)


def downgrade() -> None:
    if _table_exists():
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {_TABLE}")
        op.execute(f"ALTER TABLE {_TABLE} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {_TABLE} DISABLE ROW LEVEL SECURITY")
        op.drop_table(_TABLE)
