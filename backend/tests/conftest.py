"""Pytest configuration: test containers, schema bootstrap and API client.

Environment contract (overridable; defaults target the disposable docker
containers started for development testing):

* ``DATABASE_URL``         — app role (RLS-enforced, non-superuser)
* ``ALEMBIC_DATABASE_URL`` — DB owner (runs migrations)
* ``REDIS_URL``            — pub/sub + ARQ
"""

import os

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://sistemautomata_app:automata_app_password@127.0.0.1:5433/sistemautomata",
)
os.environ.setdefault(
    "ALEMBIC_DATABASE_URL",
    "postgresql+asyncpg://automata:automata_dev_password@127.0.0.1:5433/sistemautomata",
)
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6380/0")
os.environ.setdefault("APP_DB_USER", "sistemautomata_app")
os.environ.setdefault("APP_DB_PASSWORD", "automata_app_password")

import uuid

import httpx
import pytest
from sqlalchemy import text

TEST_BASE_URL = "http://testserver"


def _reset_schema() -> None:
    """Drop everything and replay migrations (owner privileges)."""
    import asyncio

    from sqlalchemy.ext.asyncio import create_async_engine

    from app.core.config import settings

    async def _drop() -> None:
        owner = create_async_engine(settings.alembic_database_url or settings.database_url)
        try:
            async with owner.begin() as conn:
                await conn.execute(text("DROP SCHEMA public CASCADE"))
                await conn.execute(text("CREATE SCHEMA public"))
        finally:
            await owner.dispose()

    asyncio.run(_drop())

    from alembic.config import Config

    from alembic import command

    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option(
        "sqlalchemy.url", settings.alembic_database_url or settings.database_url
    )
    command.upgrade(alembic_cfg, "head")


@pytest.fixture(scope="session")
def database():
    """Session-scoped: fresh migrated schema."""
    _reset_schema()
    yield


@pytest.fixture
async def client(database):
    """Async API client bound to the FastAPI app."""
    from app.core.rate_limit import default_rate_limiter
    from app.main import app

    await default_rate_limiter.reset()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=TEST_BASE_URL) as test_client:
        yield test_client


@pytest.fixture
async def tenant(client):
    """A registered organization with an OWNER user; returns auth helpers."""
    import base64
    import json

    suffix = uuid.uuid4().hex[:8]
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"owner-{suffix}@acme.example",
            "password": "supersecret1",
            "full_name": "Test Owner",
            "org_name": f"Acme {suffix}",
        },
    )
    assert response.status_code == 201, response.text
    tokens = response.json()
    access = tokens["access_token"]
    payload = json.loads(base64.urlsafe_b64decode(access.split(".")[1] + "=="))
    return {
        "client": client,
        "auth": {"Authorization": f"Bearer {access}"},
        "org_id": payload["org_id"],
        "user_id": payload["sub"],
        "email": f"owner-{suffix}@acme.example",
        "tokens": tokens,
    }


@pytest.fixture
async def second_tenant(client):
    """An unrelated organization (for isolation assertions)."""
    suffix = uuid.uuid4().hex[:8]
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"other-{suffix}@corp.example",
            "password": "supersecret1",
            "org_name": f"Corp {suffix}",
        },
    )
    assert response.status_code == 201, response.text
    tokens = response.json()
    import base64 as _b64
    import json as _json

    payload = _json.loads(_b64.urlsafe_b64decode(tokens["access_token"].split(".")[1] + "=="))
    return {
        "client": client,
        "auth": {"Authorization": f"Bearer {tokens['access_token']}"},
        "org_id": payload["org_id"],
        "tokens": tokens,
    }
