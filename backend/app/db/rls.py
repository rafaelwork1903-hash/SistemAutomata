"""RLS policy + role definitions shared by migrations and tooling.

Isolation model
---------------
* The database owner (e.g. ``automata``) is the DDL/migration principal.
* The application connects with a dedicated non-superuser role
  (``sistemautomata_app``) that only gets DML grants; RLS is enforced.
* A NOLOGIN role ``sistemautomata_rls_bypass`` exists so maintenance
  sessions can explicitly opt out via membership; the app role never
  receives it and cannot grant it to itself.
* Superusers always bypass RLS — by design, only for the DB owner.
"""

import re

from app.db.base import RLS_BYPASS_ROLE, RLS_ORG_SETTING, RLS_USER_SETTING

# Tables carrying org_id and therefore protected by the tenant_isolation policy.
RLS_TABLES: tuple[str, ...] = (
    "memberships",
    "workflows",
    "tasks",
    "workflow_runs",
    "workflow_run_steps",
    "agent_runs",
    "agent_run_steps",
    "approvals",
    "notifications",
    "integrations",
    "audit_logs",
    "push_subscriptions",
    "webhook_deliveries",
    "sandbox_runs",
    "billing_subscriptions",
    "org_sso_configs",
    "workflow_templates",
    "mobile_push_devices",
    "notification_preferences",
)

APP_ROLE = "sistemautomata_app"

_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,62}$")


def quote_ident(identifier: str) -> str:
    """Validate a SQL identifier coming from configuration."""
    if not _IDENTIFIER_RE.match(identifier):
        raise ValueError(f"Unsafe SQL identifier: {identifier!r}")
    return identifier


def quote_literal(value: str) -> str:
    """Quote a string literal, escaping embedded single quotes."""
    return "'" + value.replace("'", "''") + "'"


def create_roles_statements(app_user: str = APP_ROLE, app_password: str = "") -> list[str]:
    """Idempotent role creation: app login role + NOLOGIN bypass role."""
    user = quote_ident(app_user)
    stmts = [
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = {quote_literal(RLS_BYPASS_ROLE)}) THEN CREATE ROLE {quote_ident(RLS_BYPASS_ROLE)} NOLOGIN; END IF; END $$",
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = {quote_literal(app_user)}) THEN CREATE ROLE {user} LOGIN PASSWORD {quote_literal(app_password)} NOSUPERUSER NOCREATEDB NOCREATEROLE; END IF; END $$",
        # Hardening in case the role pre-existed with excess privileges.
        f"ALTER ROLE {user} NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS",
    ]
    return stmts


def grants_statements(app_user: str = APP_ROLE) -> list[str]:
    """DML-only grants for the app role on the public schema."""
    user = quote_ident(app_user)
    return [
        f"GRANT USAGE ON SCHEMA public TO {user}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {user}",
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {user}",
        (
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {user}"
        ),
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO " + user,
    ]


def _predicate(org_only: bool = True) -> str:
    """Boolean SQL predicate deciding row visibility.

    ``memberships`` also honors ``app.current_user_id`` so the auth flow can
    list a user's organizations before any org context is established.
    """
    org_match = f"org_id = NULLIF(current_setting('{RLS_ORG_SETTING}', true), '')::uuid"
    user_match = (
        f" OR user_id = NULLIF(current_setting('{RLS_USER_SETTING}', true), '')::uuid"
        if not org_only
        else ""
    )
    bypass = f" OR pg_has_role(current_user, '{RLS_BYPASS_ROLE}', 'USAGE')"
    return f"({org_match}{user_match}{bypass})"


def _policy(table: str) -> str:
    predicate = _predicate(org_only=(table != "memberships"))
    return f"CREATE POLICY tenant_isolation ON {table} USING {predicate} WITH CHECK {predicate}"


def table_rls_statements(table: str) -> list[str]:
    """Idempotent RLS activation statements for a single org-scoped table."""
    return [
        f"DROP POLICY IF EXISTS tenant_isolation ON {table}",
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
        _policy(table),
    ]


def enable_rls_statements() -> list[str]:
    """Ordered DDL to activate tenant isolation on every org-scoped table."""
    stmts: list[str] = []
    for table in RLS_TABLES:
        stmts.extend(table_rls_statements(table))
    return stmts


def disable_rls_statements() -> list[str]:
    """Inverse of :func:`enable_rls_statements` (for downgrades)."""
    stmts: list[str] = []
    for table in reversed(RLS_TABLES):
        stmts.append(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        stmts.append(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        stmts.append(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    return stmts


__all__ = [
    "APP_ROLE",
    "RLS_BYPASS_ROLE",
    "RLS_TABLES",
    "create_roles_statements",
    "disable_rls_statements",
    "enable_rls_statements",
    "grants_statements",
    "quote_ident",
    "quote_literal",
    "table_rls_statements",
]
