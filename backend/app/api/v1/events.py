"""Realtime events (SSE) — per-organization stream over Redis pub/sub."""

import asyncio
import json
import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis

from app.api.deps import TenantContext, get_tenant_context
from app.core.config import settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/events", tags=["events"])

HEARTBEAT_SECONDS = 15


def _channel(org_id: str | uuid.UUID) -> str:
    return f"sa:events:{org_id}"


async def publish_event(org_id: str | uuid.UUID, event_type: str, payload: dict[str, Any]) -> None:
    """Publish a realtime event; best-effort (never raises to callers)."""
    try:
        redis = Redis.from_url(settings.redis_url, decode_responses=True)
        try:
            await redis.publish(
                _channel(org_id),
                json.dumps({"type": event_type, "payload": payload}),
            )
        finally:
            await redis.aclose()
    except Exception:
        logger.warning("Failed to publish event %s for org %s", event_type, org_id, exc_info=True)


@router.get("")
async def stream_events(context: TenantContext = Depends(get_tenant_context)) -> StreamingResponse:
    """Server-Sent Events stream for the caller's organization."""
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    pubsub = redis.pubsub()
    await pubsub.subscribe(_channel(context.org_id))

    async def generator():  # type: ignore[no-untyped-def]
        try:
            yield ": connected\n\n"
            while True:
                try:
                    message = await asyncio.wait_for(pubsub.get_message(ignore_subscribe_messages=True), timeout=HEARTBEAT_SECONDS)
                except TimeoutError:
                    yield ": heartbeat\n\n"
                    continue
                if message and message.get("data"):
                    yield f"data: {message['data']}\n\n"
        except asyncio.CancelledError:  # client disconnected
            pass
        finally:
            try:
                await pubsub.unsubscribe(_channel(context.org_id))
                await pubsub.aclose()
                await redis.aclose()
            except Exception:
                logger.debug("SSE cleanup failed", exc_info=True)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


__all__ = ["publish_event", "router"]
