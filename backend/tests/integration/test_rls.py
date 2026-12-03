"""Integration tests: Postgres RLS tenant isolation (real database)."""

import uuid

import pytest
from sqlalchemy import text

from app.db.session import SessionLocal, set_rls_org, set_rls_user


@pytest.fixture
async def seeded_two_orgs():
    """Two orgs with one task each, seeded through the DB owner."""
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.core.config import settings

    org_a, org_b = uuid.uuid4(), uuid.uuid4()
    owner = create_async_engine(settings.alembic_database_url or settings.database_url)
    try:
        async with owner.begin() as conn:
            for org in (org_a, org_b):
                await conn.execute(
                    text(
                        "INSERT INTO organizations (id, name, slug) VALUES (:i, 'Org', :slug)"
                    ),
                    {"i": org, "slug": f"rls-{str(org)[:8]}"},
                )
                await conn.execute(
                    text("INSERT INTO tasks (id, org_id, title) VALUES (:i, :o, :t)"),
                    {"i": uuid.uuid4(), "o": org, "t": f"task-{str(org)[:8]}"},
                )
    finally:
        await owner.dispose()
    return org_a, org_b


async def test_org_context_sees_only_own_rows(seeded_two_orgs) -> None:
    org_a, org_b = seeded_two_orgs
    for org in (org_a, org_b):
        async with SessionLocal() as session, session.begin():
            await set_rls_org(session, org)
            rows = (await session.execute(text("SELECT org_id FROM tasks"))).fetchall()
            assert rows, "org must see its own row"
            assert all(row.org_id == org for row in rows)


async def test_without_context_rows_are_invisible(seeded_two_orgs) -> None:
    _org_a, _org_b = seeded_two_orgs
    async with SessionLocal() as session, session.begin():
        count = (await session.execute(text("SELECT count(*) FROM tasks"))).scalar_one()
        assert count == 0, "RLS must deny-by-default without org context"


async def test_cross_tenant_insert_blocked(seeded_two_orgs) -> None:
    org_a, org_b = seeded_two_orgs
    async with SessionLocal() as session, session.begin():
        await set_rls_org(session, org_a)
        with pytest.raises(Exception):  # noqa: B017 - RLS violation surfaces as DBAPI error
            await session.execute(
                text("INSERT INTO tasks (id, org_id, title) VALUES (:i, :o, 'evil')"),
                {"i": uuid.uuid4(), "o": org_b},
            )


async def test_app_role_cannot_self_bypass_via_guc(seeded_two_orgs) -> None:
    _org_a, _org_b = seeded_two_orgs
    async with SessionLocal() as session, session.begin():
        # The old bypass GUC is not part of the policy anymore; setting it
        # must NOT reveal other tenants' rows.
        await session.execute(text("SELECT set_config('app.bypass_rls', 'on', true)"))
        count = (await session.execute(text("SELECT count(*) FROM tasks"))).scalar_one()
        assert count == 0


async def test_membership_user_escape_hatch(seeded_two_orgs) -> None:
    """Auth flow reads memberships by user identity before org context exists."""
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    from app.core.config import settings

    org_a, _org_b = seeded_two_orgs
    user = uuid.uuid4()
    owner = create_async_engine(settings.alembic_database_url or settings.database_url)
    OwnerSession = async_sessionmaker(owner, class_=AsyncSession, expire_on_commit=False)
    try:
        async with OwnerSession() as session, session.begin():
            await session.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, full_name) "
                    "VALUES (:i, :e, 'x', 'n')"
                ),
                {"i": user, "e": f"{user}@rls.example"},
            )
            await session.execute(
                text(
                    "INSERT INTO memberships (id, org_id, user_id, role) "
                    "VALUES (:i, :o, :u, 'MEMBER')"
                ),
                {"i": uuid.uuid4(), "o": org_a, "u": user},
            )
            await session.execute(
                text("INSERT INTO tasks (id, org_id, title) VALUES (:i, :o, 't')"),
                {"i": uuid.uuid4(), "o": org_a},
            )
    finally:
        await owner.dispose()

    async with SessionLocal() as session, session.begin():
        await set_rls_user(session, user)
        memberships = (
            await session.execute(text("SELECT org_id FROM memberships"))
        ).fetchall()
        assert [row.org_id for row in memberships] == [org_a]
        # Tasks still require org context even with user identity:
        task_count = (await session.execute(text("SELECT count(*) FROM tasks"))).scalar_one()
        assert task_count == 0
