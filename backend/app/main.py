"""SistemAutomata FastAPI application entrypoint."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.observability import (
    register_observability_routes_and_middleware,
    setup_observability,
)
from app.core.rate_limit import register_rate_limit_middleware
from app.db.session import dispose_engine

logging.basicConfig(
    level=logging.INFO if not settings.is_production else logging.WARNING,
    format="%(asctime)s %(levelname)-7s [%(name)s] %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.getLogger(__name__).info("Starting %s (%s)", settings.app_name, settings.app_env)
    setup_observability(app)
    yield
    await dispose_engine()
    logging.getLogger(__name__).info("Shutdown complete")


app = FastAPI(
    title="SistemAutomata API",
    version="0.1.0",
    description="Multi-tenant workflow automation & Linear-controlled AI agent platform",
    lifespan=lifespan,
)

register_rate_limit_middleware(app)
register_observability_routes_and_middleware(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)


@app.get("/health", tags=["system"])
async def health_check() -> dict[str, str]:
    """Health check endpoint."""
    return {"status": "ok", "service": "sistemautomata-api"}
