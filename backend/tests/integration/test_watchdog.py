"""Integration tests: watchdog stale-run reaper (real database)."""

import uuid
from datetime import UTC, datetime, timedelta

from app.db.models import AgentRun, AgentRunStatus
from app.db.session import tenant_session
from app.services.watchdog import Watchdog


async def test_watchdog_fails_stale_agent_run(tenant) -> None:
    org_id = tenant["org_id"]
    stale_started = datetime.now(UTC) - timedelta(minutes=30)

    async with tenant_session(org_id) as session:
        run = AgentRun(
            org_id=uuid.UUID(org_id),
            status=AgentRunStatus.EXECUTING.value,
            provider="openai",
            model="fake",
            goal="stale",
            started_at=stale_started,
        )
        session.add(run)
        await session.flush()
        run_id = run.id

    counts = await Watchdog.sweep_org(org_id)
    assert counts["agent_runs_failed"] == 1

    async with tenant_session(org_id) as session:
        reaped = await session.get(AgentRun, run_id)
        assert reaped is not None
        assert reaped.status == AgentRunStatus.FAILED.value
        assert "stale" in (reaped.error or "")


async def test_watchdog_does_not_touch_fresh_runs(tenant) -> None:
    org_id = tenant["org_id"]
    async with tenant_session(org_id) as session:
        run = AgentRun(
            org_id=uuid.UUID(org_id),
            status=AgentRunStatus.EXECUTING.value,
            provider="openai",
            model="fake",
            goal="fresh",
            started_at=datetime.now(UTC),
        )
        session.add(run)
        await session.flush()
        run_id = run.id

    counts = await Watchdog.sweep_org(org_id, cutoff=datetime.now(UTC) - timedelta(minutes=60))
    assert counts["agent_runs_failed"] == 0

    async with tenant_session(org_id) as session:
        fresh = await session.get(AgentRun, run_id)
        assert fresh is not None
        assert fresh.status == AgentRunStatus.EXECUTING.value


async def test_watchdog_isolated_per_tenant(tenant, second_tenant) -> None:
    """Runs in org B must be invisible to org A's sweep (RLS in the sweep)."""
    org_a, org_b = tenant["org_id"], second_tenant["org_id"]
    async with tenant_session(org_b) as session:
        session.add(
            AgentRun(
                org_id=uuid.UUID(org_b),
                status=AgentRunStatus.PLANNING.value,
                provider="openai",
                model="fake",
                started_at=datetime.now(UTC) - timedelta(hours=2),
            )
        )

    counts_a = await Watchdog.sweep_org(org_a)
    assert counts_a["agent_runs_failed"] == 0
