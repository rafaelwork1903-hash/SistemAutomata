"""sandbox runs — sandbox_runs table, indexes, grants and RLS

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-15

Idempotent by design: fresh installs create ``sandbox_runs`` via 0001's
metadata-driven ``create_all``, while existing deployments running upgrades
get the table, indexes, role grants and FORCE ROW LEVEL SECURITY here.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db import rls

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "sandbox_runs"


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
            sa.Column(
                "requested_by",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "task_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("tasks.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "agent_run_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("agent_runs.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("image", sa.String(length=200), nullable=False),
            sa.Column("repo_url", sa.String(length=500), nullable=True),
            sa.Column("ref", sa.String(length=120), nullable=True),
            sa.Column("commands", pg.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("exit_code", sa.Integer(), nullable=True),
            sa.Column("stdout", sa.Text(), nullable=False, server_default=""),
            sa.Column("stderr", sa.Text(), nullable=False, server_default=""),
            sa.Column("truncated", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("container_name", sa.String(length=120), nullable=True),
            sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default=sa.text("120")),
            sa.Column("duration_ms", sa.Integer(), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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

    op.execute(f"CREATE INDEX IF NOT EXISTS ix_{_TABLE}_org_id ON {_TABLE} (org_id)")
    op.execute(f"CREATE INDEX IF NOT EXISTS ix_{_TABLE}_status ON {_TABLE} (status)")
    op.execute(f"CREATE INDEX IF NOT EXISTS ix_{_TABLE}_task_id ON {_TABLE} (task_id)")
    op.execute(f"CREATE INDEX IF NOT EXISTS ix_{_TABLE}_agent_run_id ON {_TABLE} (agent_run_id)")
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_{_TABLE}_org_status ON {_TABLE} (org_id, status)"
    )

    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {_TABLE} TO {rls.quote_ident(rls.APP_ROLE)}")

    for statement in rls.table_rls_statements(_TABLE):
        op.execute(statement)


def downgrade() -> None:
    if _table_exists():
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {_TABLE}")
        op.execute(f"ALTER TABLE {_TABLE} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {_TABLE} DISABLE ROW LEVEL SECURITY")
        op.drop_table(_TABLE)
