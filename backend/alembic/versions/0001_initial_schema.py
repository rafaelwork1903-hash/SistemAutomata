"""initial schema — 14 tables, RLS tenant isolation, app role

Revision ID: 0001
Revisen:
Create Date: 2026-12-03
"""

import os
from collections.abc import Sequence

from alembic import op

from app.db import rls
from app.db.base import Base

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Baseline built straight from the ORM metadata so the schema can never
    # drift from the models. Later revisions use explicit Alembic ops.
    bind = op.get_bind()
    Base.metadata.create_all(bind)

    # Dedicated non-superuser application role (RLS-enforced) + NOLOGIN
    # bypass role reserved for maintenance. Credentials arrive via env so
    # deployments never hardcode them in migration history.
    app_user = os.getenv("APP_DB_USER", rls.APP_ROLE)
    app_password = os.getenv("APP_DB_PASSWORD", "automata_app_password")
    for statement in rls.create_roles_statements(app_user, app_password):
        op.execute(statement)
    for statement in rls.grants_statements(app_user):
        op.execute(statement)
    for statement in rls.enable_rls_statements():
        op.execute(statement)


def downgrade() -> None:
    for statement in rls.disable_rls_statements():
        op.execute(statement)

    Base.metadata.drop_all(op.get_bind())

    app_user = os.getenv("APP_DB_USER", rls.APP_ROLE)
    op.execute(f"DROP ROLE IF EXISTS {rls.quote_ident(app_user)}")
    op.execute(f"DROP ROLE IF EXISTS {rls.quote_ident(rls.RLS_BYPASS_ROLE)}")
