"""billing & enterprise sso — billing_subscriptions and org_sso_configs with RLS

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-15

Idempotent by design: fresh installs create both tables via 0001's
metadata-driven ``create_all``, while existing deployments running upgrades
get both tables, unique constraints, indexes, DML role grants, and
``FORCE ROW LEVEL SECURITY`` here.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db import rls

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BILLING_TABLE = "billing_subscriptions"
_SSO_TABLE = "org_sso_configs"


def _table_exists(table_name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table_name)


def upgrade() -> None:
    if not _table_exists(_BILLING_TABLE):
        op.create_table(
            _BILLING_TABLE,
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column(
                "org_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("plan", sa.String(length=20), nullable=False, server_default="free"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
            sa.Column("stripe_customer_id", sa.String(length=120), nullable=True),
            sa.Column("stripe_subscription_id", sa.String(length=120), nullable=True),
            sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "cancel_at_period_end",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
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
            sa.UniqueConstraint("org_id", name="uq_billing_subscriptions_org_id"),
        )

    op.execute(
        f"CREATE UNIQUE INDEX IF NOT EXISTS uq_{_BILLING_TABLE}_org_id_idx "
        f"ON {_BILLING_TABLE} (org_id)"
    )
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_{_BILLING_TABLE}_stripe_customer_id "
        f"ON {_BILLING_TABLE} (stripe_customer_id)"
    )
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_{_BILLING_TABLE}_stripe_subscription_id "
        f"ON {_BILLING_TABLE} (stripe_subscription_id)"
    )

    if not _table_exists(_SSO_TABLE):
        op.create_table(
            _SSO_TABLE,
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column(
                "org_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("protocol", sa.String(length=16), nullable=False, server_default="oidc"),
            sa.Column("provider_name", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("issuer_url", sa.String(length=500), nullable=False, server_default=""),
            sa.Column("client_id", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("client_secret_envelope", sa.Text(), nullable=True),
            sa.Column(
                "allowed_domains",
                pg.JSONB(),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column(
                "default_role",
                sa.String(length=20),
                nullable=False,
                server_default="MEMBER",
            ),
            sa.Column(
                "auto_provision",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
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
            sa.UniqueConstraint("org_id", name="uq_org_sso_configs_org_id"),
        )

    op.execute(
        f"CREATE UNIQUE INDEX IF NOT EXISTS uq_{_SSO_TABLE}_org_id_idx ON {_SSO_TABLE} (org_id)"
    )

    app_role = rls.quote_ident(rls.APP_ROLE)
    for table_name in (_BILLING_TABLE, _SSO_TABLE):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table_name} TO {app_role}")
        for statement in rls.table_rls_statements(table_name):
            op.execute(statement)


def downgrade() -> None:
    for table_name in (_SSO_TABLE, _BILLING_TABLE):
        if _table_exists(table_name):
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table_name}")
            op.execute(f"ALTER TABLE {table_name} NO FORCE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY")
            op.drop_table(table_name)
