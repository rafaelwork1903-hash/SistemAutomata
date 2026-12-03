"""Async engine, session factory and tenant (RLS) context helpers."""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import AsyncAdaptedQueuePool, NullPool

from app.core.config import settings
from app.db.base import RLS_ORG_SETTING, RLS_USER_SETTING


def _pool_class() -> type:
    # Test suites (TestClient) spin a new event loop per case; pooled
    # connections cannot cross loops, so tests run connectionless.
    return NullPool if settings.app_env == "test" else AsyncAdaptedQueuePool


engine: AsyncEngine = create_async_engine(
    settings.database_url,
    echo=settings.db_echo,
    pool_pre_ping=True,
    poolclass=_pool_class(),
    **({} if _pool_class() is NullPool else {"pool_size": 10, "max_overflow": 20}),
)

SessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def _set_config(session: AsyncSession, name: str, value: str | None) -> None:
    """Set a transaction-scoped custom GUC (pgbouncer/asyncpg-safe)."""
    await session.execute(
        text(f"SELECT set_config('{name}', :value, true)"),
        {"value": value or ""},
    )


async def set_rls_org(session: AsyncSession, org_id: str | uuid.UUID | None) -> None:
    """Bind the current transaction to a tenant.

    Passing ``None`` sets an empty value that matches no organization, so
    RLS denies every tenant row (deny-by-default).
    """
    await _set_config(session, RLS_ORG_SETTING, str(org_id) if org_id else None)


async def set_rls_user(session: AsyncSession, user_id: str | uuid.UUID | None) -> None:
    """Bind the current transaction to a user identity (auth lookups)."""
    await _set_config(session, RLS_USER_SETTING, str(user_id) if user_id else None)


@asynccontextmanager
async def tenant_session(
    org_id: str | uuid.UUID | None,
    *,
    user_id: str | uuid.UUID | None = None,
) -> AsyncIterator[AsyncSession]:
    """Scoped session bound to one tenant inside a single transaction.

    Used by ARQ workers and services that operate outside the request
    lifecycle. The transaction commits on success and rolls back on error.
    """
    async with SessionLocal() as session, session.begin():
        await set_rls_org(session, org_id)
        if user_id:
            await set_rls_user(session, user_id)
        yield session


async def get_db() -> AsyncIterator[AsyncSession]:
    """Plain (non-tenant) session dependency for public endpoints."""
    async with SessionLocal() as session:
        yield session


async def dispose_engine() -> None:
    """Release pooled connections (app shutdown)."""
    await engine.dispose()


__all__ = [
    "SessionLocal",
    "dispose_engine",
    "engine",
    "get_db",
    "set_rls_org",
    "set_rls_user",
    "tenant_session",
]
