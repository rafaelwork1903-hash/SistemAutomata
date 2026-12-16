"""workflow marketplace — workflow_templates table, indexes, grants and RLS

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-15

Idempotent by design: fresh installs create ``workflow_templates`` via 0001's
metadata-driven ``create_all``, while existing deployments running upgrades
get the table, unique constraint, indexes, DML role grants, and
``FORCE ROW LEVEL SECURITY`` here.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db import rls

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "workflow_templates"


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
            sa.Column("slug", sa.String(length=80), nullable=False),
            sa.Column("name", sa.String(length=200), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("category", sa.String(length=32), nullable=False, server_default="custom"),
            sa.Column(
                "trigger_type", sa.String(length=20), nullable=False, server_default="manual"
            ),
            sa.Column(
                "tags",
                pg.JSONB(),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column("version", sa.String(length=32), nullable=False, server_default="1.0.0"),
            sa.Column(
                "definition",
                pg.JSONB(),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column(
                "required_integrations",
                pg.JSONB(),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column(
                "is_published",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("true"),
            ),
            sa.Column(
                "install_count",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("0"),
            ),
            sa.Column(
                "created_by",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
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
            sa.UniqueConstraint("org_id", "slug", name="uq_workflow_templates_org_slug"),
        )

    op.execute(f"CREATE INDEX IF NOT EXISTS ix_{_TABLE}_org_id ON {_TABLE} (org_id)")
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_{_TABLE}_org_category ON {_TABLE} (org_id, category)"
    )
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_{_TABLE}_org_published ON {_TABLE} (org_id, is_published)"
    )

    app_role = rls.quote_ident(rls.APP_ROLE)
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {_TABLE} TO {app_role}")
    for statement in rls.table_rls_statements(_TABLE):
        op.execute(statement)


def downgrade() -> None:
    if _table_exists():
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {_TABLE}")
        op.execute(f"ALTER TABLE {_TABLE} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {_TABLE} DISABLE ROW LEVEL SECURITY")
        op.drop_table(_TABLE)
