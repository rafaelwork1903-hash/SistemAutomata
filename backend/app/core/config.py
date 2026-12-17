"""Application settings loaded from environment variables."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


def _parse_csv(value: str | list[str] | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [item.strip() for item in value.split(",") if item.strip()]


class Settings(BaseSettings):
    """Central, typed application configuration (12-factor)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Core App ---
    app_env: str = "development"
    app_name: str = "SistemAutomata"
    cors_origins: list[str] = ["http://localhost:3000"]
    api_port: int = 8000

    # --- Security ---
    jwt_secret_key: str = "change-me-jwt-secret-key-please-use-32-bytes-min"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 7
    vault_master_kek: str = "change-me-32-byte-base64-kek"

    # --- Database & Redis ---
    database_url: str = "postgresql+asyncpg://automata:automata_dev_password@postgres:5432/sistemautomata"
    alembic_database_url: str = ""  # defaults to database_url when empty
    db_echo: bool = False
    redis_url: str = "redis://redis:6379/0"

    # --- Web Push (VAPID) ---
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:admin@sistemautomata.local"

    # --- Multi-LLM providers ---
    gemini_api_key: str = ""
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    ollama_base_url: str = "http://ollama:11434"

    # --- MCP bridge ---
    mcp_request_timeout_seconds: float = 30.0

    # --- Connectors ---
    linear_api_url: str = "https://api.linear.app/graphql"
    github_api_url: str = "https://api.github.com"
    slack_api_url: str = "https://slack.com/api"
    gmail_api_url: str = "https://gmail.googleapis.com"
    odoo_api_timeout_seconds: float = 30.0

    # --- OAuth2 (flujos completos: GitHub, Slack, Linear, Google/Gmail) ---
    oauth_redirect_base_url: str = "http://localhost:8000"
    frontend_base_url: str = "http://localhost:3000"
    oauth_state_ttl_seconds: int = 600

    github_oauth_client_id: str = ""
    github_oauth_client_secret: str = ""

    slack_oauth_client_id: str = ""
    slack_oauth_client_secret: str = ""

    linear_oauth_client_id: str = ""
    linear_oauth_client_secret: str = ""

    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""

    # --- Watchdog ---
    watchdog_stale_minutes: int = 15

    # --- Execution mode ---
    agent_execution_mode: str = "inline"  # "inline" (tests/dev sin worker) | "worker" (ARQ)

    # --- Ephemeral Docker Sandbox (Fase 2C) ---
    sandbox_enabled: bool = False
    sandbox_image: str = "python:3.12-slim"
    sandbox_cpu_limit: str = "1.0"
    sandbox_memory_limit: str = "512m"
    sandbox_timeout_seconds: int = 120
    sandbox_network: str = "none"
    sandbox_max_output_bytes: int = 65536

    # --- Observability (Fase 3A: OpenTelemetry & Metrics) ---
    otel_enabled: bool = False
    otel_service_name: str = "sistemautomata-api"
    otel_exporter_otlp_endpoint: str = ""
    metrics_enabled: bool = True

    # --- Billing (Stripe) & Enterprise SSO (Fase 3B) ---
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_price_pro: str = ""
    stripe_price_enterprise: str = ""
    billing_portal_return_url: str = "http://localhost:3000/settings/billing"
    sso_state_ttl_seconds: int = 600

    # --- Mobile Push & Audit Retention (Fase 3E) ---
    expo_access_token: str = ""
    fcm_server_key: str = ""
    default_audit_retention_days: int = 0

    # --- Rate Limiting API Multi-Tenant (Fase 4A) ---
    rate_limit_enabled: bool = True
    rate_limit_requests_per_minute: int = 120
    rate_limit_auth_per_minute: int = 20

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def sync_database_url(self) -> str:
        """Alembic runs on the sync driver."""
        return self.database_url.replace("+asyncpg", "+psycopg2").replace(
            "postgresql://", "postgresql+psycopg2://"
        )


@lru_cache
def get_settings() -> Settings:
    """Cached settings accessor."""
    return Settings()


settings = get_settings()

__all__ = ["Settings", "_parse_csv", "get_settings", "settings"]
