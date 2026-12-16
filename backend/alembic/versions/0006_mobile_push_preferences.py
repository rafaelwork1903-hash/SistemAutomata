"""mobile push devices & notification preferences — tables, grants and RLS

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-16

Idempotent by design: fresh installs create ``mobile_push_devices`` and
``notification_preferences`` via 0001's metadata-driven ``create_all``, while
existing deployments running upgrades get the tables, constraints, indexes,
DML role grants, and ``FORCE ROW LEVEL SECURITY`` here.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db import rls

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DEVICES_TABLE = "mobile_push_devices"
_PREFS_TABLE = "notification_preferences"


def _table_exists(table: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table)


def upgrade() -> None:
    if not _table_exists(_DEVICES_TABLE):
        op.create_table(
            _DEVICES_TABLE,
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column(
                "org_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "user_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("platform", sa.String(length=16), nullable=False),
            sa.Column("token", sa.Text(), nullable=False),
            sa.Column("device_name", sa.String(length=120), nullable=True),
            sa.Column("app_version", sa.String(length=40), nullable=True),
            sa.Column(
                "is_active",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("true"),
            ),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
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
            sa.UniqueConstraint("org_id", "token", name="uq_mobile_push_devices_org_token"),
        )

    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_{_DEVICES_TABLE}_org_id ON {_DEVICES_TABLE} (org_id)"
    )
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_{_DEVICES_TABLE}_user_id ON {_DEVICES_TABLE} (user_id)"
    )
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_{_DEVICES_TABLE}_org_user_active "
        f"ON {_DEVICES_TABLE} (org_id, user_id, is_active)"
    )

    if not _table_exists(_PREFS_TABLE):
        op.create_table(
            _PREFS_TABLE,
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column(
                "org_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "user_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "channels_enabled",
                pg.JSONB(),
                nullable=False,
                server_default=sa.text(
                    '\'{"in_app": true, "email": true, "slack": true, "push": true}\'::jsonb'
                ),
            ),
            sa.Column(
                "quiet_hours_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            ),
            sa.Column(
                "quiet_start",
                sa.String(length=5),
                nullable=False,
                server_default="22:00",
            ),
            sa.Column(
                "quiet_end",
                sa.String(length=5),
                nullable=False,
                server_default="08:00",
            ),
            sa.Column(
                "timezone",
                sa.String(length=64),
                nullable=False,
                server_default="UTC",
            ),
            sa.Column(
                "bypass_critical_hitl",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("true"),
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
            sa.UniqueConstraint("org_id", "user_id", name="uq_notification_preferences_org_user"),
        )

    op.execute(f"CREATE INDEX IF NOT EXISTS ix_{_PREFS_TABLE}_org_id ON {_PREFS_TABLE} (org_id)")
    op.execute(f"CREATE INDEX IF NOT EXISTS ix_{_PREFS_TABLE}_user_id ON {_PREFS_TABLE} (user_id)")

    app_role = rls.quote_ident(rls.APP_ROLE)
    for table in (_DEVICES_TABLE, _PREFS_TABLE):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {app_role}")
        for statement in rls.table_rls_statements(table):
            op.execute(statement)


def downgrade() -> None:
    for table in (_PREFS_TABLE, _DEVICES_TABLE):
        if _table_exists(table):
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
            op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
            op.drop_table(table)
