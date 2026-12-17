# SistemAutomata

Plataforma **SaaS multi-empresa** de automatización operativa, notificaciones multicanal y orquestación de flujos de trabajo con agentes IA controlados por contrato en **Linear**. Testeo

## Capacidades Principales

- **Panel Operativo Central (App Web + PWA):** Creación de tareas (**Humano vs Agente IA**), bandeja de notificaciones y aprobaciones en tiempo real, inspector de ejecuciones de agentes y centro de reportes.
- **Constructor Visual de Flujos:** Editor drag-and-drop basado en nodos (`@xyflow/react`) + plantillas listas para conectar **Linear, Odoo, GitHub, Slack, Gmail, APIs HTTP y servidores MCP**.
- **Agentes IA Controlados por Linear:** Los agentes únicamente ejecutan tareas que portan la etiqueta autorizada en Linear (protegiendo las tareas asignadas a humanos), con compuerta **Human-in-the-Loop** para acciones críticas.
- **Capa Multi-LLM Agnóstica + MCP:** Soporte intercambiable para **Gemini, OpenAI, Anthropic y Ollama**, más puente **Model Context Protocol (MCP)** por organización.
- **Notificaciones Multicanal:** Notificación física en teléfono (**PWA Web Push VAPID**), **Gmail**, **Slack** interactivo y bandeja in-app (SSE).
- **DLQ + Digests Programados:** reintentos exponenciales para webhooks fallidos con cola dead-letter multi-tenant y reportes operativos diarios/semanales por organización.

## Estructura del Repositorio

```text
SistemAutomata/
├── backend/    # Hito 1A: FastAPI, SQLAlchemy async + RLS, ARQ worker, conectores, LLM/MCP y motor DAG
├── frontend/   # Hito 1B: Next.js 15, React Flow, PWA Web Push y centro operativo
├── docker-compose.yml
├── Makefile
└── .env.example
```

## Backend (Hito 1A) — qué incluye

- **Multi-tenancy con Postgres RLS:** rol de aplicación no-superusuario (`sistemautomata_app`), políticas `tenant_isolation` en 13 tablas, denegación por defecto y escape de identidad por usuario solo para el flujo de auth (`app.current_org_id` / `app.current_user_id` vía `set_config` txn-local).
- **Auth JWT** (access/refresh, selección de organización) + **RBAC jerárquico** (OWNER > ADMIN > MEMBER > VIEWER).
- **Bóveda por tenant:** credenciales de conectores cifradas con AES-256-GCM y clave derivada por organización (HKDF).
- **Agentes IA:** planificación con LLM, registro de pasos (thought/action/observation), **compuerta Linear** (solo tareas autorizadas) y **HITL**: las herramientas críticas pausan la ejecución hasta la decisión humana.
- **Motor DAG:** orden topológico, nodos condicionales con poda transitiva, propagación de fallos y plantillas listas.
- **Conectores:** Linear, GitHub, Slack, Gmail, Odoo (JSON-RPC), HTTP genérico y Web Push VAPID.
- **Worker ARQ:** ejecución de agentes/flows, reanudación tras aprobación, **watchdog**, barrido de la DLQ cada 5 minutos y digests organizacionales cada hora.
- **Administración operativa:** endpoints `GET/POST/DELETE /api/v1/webhooks/dlq` y `POST /api/v1/orgs/digest/send`, ambos protegidos con RBAC administrativo.

## Inicio Rápido

1. Copia `.env.example` a `.env` y completa tus claves locales.
2. Levanta la infraestructura con `make up`.
3. Aplica migraciones con `make migrate` (usa el rol owner; la API trabaja con el rol RLS).
4. API en `http://localhost:8000` — docs en `/docs`.

### Comandos

```bash
make up            # postgres + redis + api + worker + web
make migrate       # alembic upgrade head (dentro del contenedor api)
make test          # pytest del backend (requiere DATABASE_URL/ALEMBIC_DATABASE_URL/REDIS_URL)
make lint          # ruff + eslint
```

### Variables críticas

- `POSTGRES_*` / `ALEMBIC_DATABASE_URL`: credenciales del **owner** (DDL, migraciones).
- `APP_DB_USER` / `APP_DB_PASSWORD` + `DATABASE_URL`: rol de **aplicación** sin superusuario; RLS aplicado.
- `VAULT_MASTER_KEK`: KEK maestra (32 bytes base64) de la bóveda por tenant.
- `JWT_SECRET_KEY`: usa ≥32 bytes en producción.
- `OPENAI_API_KEY` / `GEMINI_API_KEY` / `ANTHROPIC_API_KEY` / `OLLAMA_BASE_URL`: capa multi-LLM.

### OAuth2 Flujos Completos (Fase 2B)

El backend implementa flujos OAuth2 completos para **GitHub, Slack, Linear y Google/Gmail**:

- **Estado anti-CSRF (`state`)** como JWT firmado (`purpose="oauth_state"`) con `org_id`, `user_id`, `provider`, `nonce`, `integration_name` y TTL configurable.
- **Nonce único** almacenado en Redis (TTL) con fallback en memoria, consumido atómicamente (`GETDEL`) en callback para rechazar replays.
- **Intercambio de código por tokens** vía `httpx.AsyncClient` con timeouts explícitos y manejo de errores HTTP/OAuth.
- **Tokens cifrados en Vault (AES-256-GCM)** — nunca en texto plano en `config` ni en respuestas/logs.
- **Metadatos no sensibles en `config`**: `auth_mode: "oauth2"`, `scopes`, `token_expires_at`, `oauth_account`.
- **Refresh automático** para proveedores que lo soportan (`gmail`, `linear`, `slack`), re-cifrando el `secret_envelope` y preservando `refresh_token`.
- **Compatibilidad hacia atrás**: helper `extract_access_token()` permite que conectores existentes sigan funcionando con PATs manuales o tokens OAuth2.

Endpoints admin (`require_admin`):
- `GET /api/v1/oauth/providers` — lista proveedores y su estado `configured`.
- `GET /api/v1/oauth/{provider}/authorize` — devuelve `authorize_url` + `state` firmado.
- `GET /api/v1/oauth/{provider}/callback` — callback público con validación de `state`, redirección a frontend o JSON.
- `POST /api/v1/oauth/{provider}/{integration_id}/refresh` — refresca token y devuelve metadatos (sin tokens).

Frontend (`/settings/integrations`):
- Sección **"Conexión rápida OAuth2"** con botones por proveedor (deshabilitados si `configured === false`).
- Banner de resultado (`oauth_status=connected|error`) al volver del callback.
- Badge `OAuth2` y botón **"Renovar token"** en integraciones OAuth2 existentes.

Configuración en `.env`:
```bash
OAUTH_REDIRECT_BASE_URL=http://localhost:8000
FRONTEND_BASE_URL=http://localhost:3000
OAUTH_STATE_TTL_SECONDS=600
GITHUB_OAUTH_CLIENT_ID=
GITHUB_OAUTH_CLIENT_SECRET=
SLACK_OAUTH_CLIENT_ID=
SLACK_OAUTH_CLIENT_SECRET=
LINEAR_OAUTH_CLIENT_ID=
LINEAR_OAUTH_CLIENT_SECRET=
GOOGLE_OAUTH_CLIENT_ID=
GOOGLE_OAUTH_CLIENT_SECRET=
```

### Sandbox Docker Efímero (Fase 2C)

Para validar repositorios, linters (`ruff`) y suites de pruebas (`pytest`) antes de abrir Draft PRs, la plataforma incorpora un sandbox Docker efímero multi-tenant (`SandboxRun` con RLS real en `sandbox_runs`):

- **Aislamiento y endurecimiento:** contenedores desechables (`--rm --cpus --memory --pids-limit 128 --read-only --tmpfs /tmp:rw,noexec,nosuid --security-opt no-new-privileges --network ...`) ejecutados mediante `asyncio.create_subprocess_exec` sin `shell=True`, limpieza garantizada en `finally` (`docker rm -f`), validación estricta de `repo_url` (`https://` únicamente, bloqueo anti-SSRF y anti-inyección de flags), truncado de salida (`SANDBOX_MAX_OUTPUT_BYTES`) y enmascarado de tokens en logs/DB.
- **Integración IA y DAG:** herramienta `sandbox_run` registrada con `RiskLevel.WRITE_CRITICAL` (`requires_approval=True`) con resolución de token GitHub vía `extract_access_token`, y nodo DAG `sandbox_exec`.
- **Endpoints admin (`require_admin`):**
  - `GET /api/v1/sandbox/runs` — historial paginado de corridas de la organización.
  - `POST /api/v1/sandbox/exec` — ejecución de comandos/clonación efímera (`503` controlado si `SANDBOX_ENABLED=false` o Docker no está disponible).
  - `GET /api/v1/sandbox/runs/{run_id}` — detalle y salida (`stdout`/`stderr`) de una corrida.
  - `DELETE /api/v1/sandbox/runs/{run_id}` — cancelación/eliminación auditada de una corrida.
- **Frontend (`/settings/sandbox`):** vista administrativa para lanzar ejecuciones de prueba, inspeccionar logs y gestionar el historial.

Configuración en `.env`:
```bash
SANDBOX_ENABLED=false
SANDBOX_IMAGE=python:3.12-slim
SANDBOX_CPU_LIMIT=1.0
SANDBOX_MEMORY_LIMIT=512m
SANDBOX_TIMEOUT_SECONDS=120
SANDBOX_NETWORK=none
SANDBOX_MAX_OUTPUT_BYTES=65536
```

### Observabilidad y Cuotas por Organización (Fase 3A)

La plataforma incluye telemetría opcional con **OpenTelemetry**, exportación de métricas **Prometheus** (`/metrics`) y cuotas mensuales configurables por organización:

- **Telemetría y `/metrics`:** middleware ASGI (`ObservabilityMiddleware`) que inyecta `X-Request-ID`, mide latencia HTTP (`p50`/`p95`/`avg`) y conteos por ruta normalizada sin exponer PII, UUIDs de tenants ni secretos. Cuando `OTEL_ENABLED=false` (default) o no se instala el extra `.[observability]`, el tracer degrada limpiamente a no-op; si `METRICS_ENABLED=false`, `GET /metrics` responde `404`.
- **Cuotas por organización (`Organization.settings["quotas"]`):** límites mensuales en ventana UTC con defaults seguros (`max_agent_runs_per_month=500`, `max_llm_tokens_per_month=2_000_000`, `max_sandbox_runs_per_month=100`, `max_active_workflows=50`; convención `0 = ilimitado`). Al alcanzar un límite, `POST /api/v1/agents/runs`, `POST /api/v1/sandbox/exec`, `POST /api/v1/workflows` y `POST /api/v1/workflows/from-template/{key}` responden **`429 Too Many Requests`**.
- **Endpoints admin (`require_admin`):**
  - `GET /api/v1/observability/summary` — resumen operativo de 7 días (tasas de éxito de agentes, flujos y sandbox, DLQ dead-letters, aprobaciones pendientes, latencia HTTP, estado OTel y uso vs cuotas).
  - `GET /api/v1/observability/quotas` — límites configurados y consumo actual del mes UTC.
  - `PATCH /api/v1/observability/quotas` — actualización validada de cuotas con registro en `audit_logs` (`org.quotas_updated`).
- **Frontend (`/settings/observability`):** panel administrativo con barras de consumo mensual, tasas de éxito 7d, latencia HTTP y editor de límites por organización.

Configuración en `.env`:
```bash
OTEL_ENABLED=false
OTEL_SERVICE_NAME=sistemautomata-api
OTEL_EXPORTER_OTLP_ENDPOINT=
METRICS_ENABLED=true
```

### Facturación Stripe y SSO/OIDC Enterprise (Fase 3B)

La plataforma incorpora gestión de planes/suscripciones con **Stripe** (sincronizadas con las cuotas mensuales de cada organización) y autenticación corporativa **SSO / OIDC Enterprise** por tenant (tablas `billing_subscriptions` y `org_sso_configs` protegidas con PostgreSQL RLS):

- **Planes y sincronización de cuotas (`PLAN_CATALOG`):** `free`, `pro` y `enterprise` actualizan `Organization.plan` y `Organization.settings["quotas"]` automáticamente al procesarse webhooks firmados de Stripe (`checkout.session.completed`, `customer.subscription.updated`, `customer.subscription.deleted`, `invoice.payment_failed`), registrando `billing.subscription_updated` en `audit_logs`.
- **Checkout, Customer Portal y Webhook firmado:** `POST /api/v1/billing/checkout` y `POST /api/v1/billing/portal` usan `httpx.AsyncClient` y devuelven `503 Service Unavailable` controlado si faltan credenciales de Stripe; `POST /api/v1/webhooks/stripe` verifica la firma HMAC-SHA256 `Stripe-Signature` con ventana anti-replay de 300s.
- **SSO/OIDC Enterprise seguro:** `OrgSSOConfig` cifra `client_secret` en el Vault por organización (`AES-256-GCM`, devolviendo únicamente `secret_masked`), aplica validación anti-SSRF en `issuer_url` (solo `https://` y dominios públicos), limita `default_role` a `VIEWER` o `MEMBER` (nunca `ADMIN`/`OWNER`), valida `allowed_domains` y usa `state` JWT + `nonce` de un solo uso (`GETDEL` en Redis con fallback en memoria).
- **Endpoints API v1:**
  - `GET /api/v1/billing/summary`, `POST /api/v1/billing/checkout`, `POST /api/v1/billing/portal` (`require_admin`).
  - `POST /api/v1/webhooks/stripe` (público firmado con `Stripe-Signature`).
  - `GET /api/v1/sso/config`, `PUT /api/v1/sso/config` (`require_admin`, `AuditLog` `org.sso_updated`).
  - `GET /api/v1/sso/{org_slug}/authorize` y `GET /api/v1/sso/{org_slug}/callback?response_mode=json|redirect` (públicos, `AuditLog` `auth.sso_login`).
- **Frontend (`/settings/billing`, `/settings/sso` y `/login`):** comparativa de planes con cuotas efectivas, configuración de IdP corporativo con URL de callback copiable y acceso directo SSO por `org_slug` en la pantalla de login.

Configuración en `.env`:
```bash
STRIPE_SECRET_KEY=
STRIPE_WEBHOOK_SECRET=
STRIPE_PRICE_PRO=
STRIPE_PRICE_ENTERPRISE=
BILLING_PORTAL_RETURN_URL=http://localhost:3000/settings/billing
SSO_STATE_TTL_SECONDS=600
```

### Marketplace Interno de Plantillas de Workflows (Fase 3C)

La plataforma incorpora un catálogo organizacional y de sistema de plantillas DAG reutilizables con versionado semver, publicación directa desde workflows existentes, exportación/importación JSON portable y aislamiento estricto por tenant (`workflow_templates` con PostgreSQL `FORCE ROW LEVEL SECURITY`, migración `0005_workflow_templates.py`):

- **Catálogo unificado y seguridad:** combina las plantillas built-in del sistema (`source="system"`, solo lectura) con las plantillas de la organización (`source="organization"`, filtradas explícitamente por `org_id`). Rechaza DAGs cíclicos y bloquea claves/tokens secretos embebidos (`secret`, `api_key`, `access_token`, `password`) preservando referencias de plantilla `{{...}}`.
- **Instalación controlada por cuota:** `POST /api/v1/marketplace/templates/{template_ref}/install` (`require_member`) valida `QuotaService.check_quota("active_workflows")` (`429 Too Many Requests` si se excede), crea un `Workflow` real, incrementa `install_count` en plantillas organizacionales y registra `AuditLog` (`marketplace.template_installed`).
- **Endpoints API v1 (`/api/v1/marketplace`):**
  - `GET /api/v1/marketplace/templates` y `GET /api/v1/marketplace/templates/{template_ref}` (`get_tenant_context`; `include_unpublished=true` restringido a `ADMIN`/`OWNER`).
  - `POST /api/v1/marketplace/templates`, `POST /api/v1/marketplace/templates/from-workflow/{workflow_id}`, `PATCH /api/v1/marketplace/templates/{template_id}`, `DELETE /api/v1/marketplace/templates/{template_id}` (`require_admin`).
  - `POST /api/v1/marketplace/templates/{template_ref}/install` (`require_member`).
  - `GET /api/v1/marketplace/templates/{template_id}/export` (`get_tenant_context`) y `POST /api/v1/marketplace/templates/import` (`require_admin`, `schema_version: "1.0"`).
- **Frontend (`/workflows/marketplace`):** galería interactiva con búsqueda y filtros por categoría/origen, instalación directa hacia el editor `/workflows/[id]`, publicación desde workflow existente, exportación/importación JSON validada y gestión administrativa con degradación limpia para `MEMBER`/`VIEWER`.

### Explorador de Auditoría, Webhooks DLQ y Digests Programados (Fase 3D)

La plataforma expone herramientas administrativas para cumplimiento, inspección de auditoría inmutable y operación de entregas fallidas de webhooks (`require_admin` + aislamiento multi-tenant con PostgreSQL RLS):

- **Auditoría y Cumplimiento (`/api/v1/audit`, `/settings/audit`):**
  - `GET /api/v1/audit/logs` — listado paginado (`limit` `1..200`, `offset >= 0`) con filtros combinables (`action`, `resource_type`, `actor_type`, `actor_user_id`, `search`, `date_from`, `date_to`) y filtrado explícito por `org_id`.
  - `GET /api/v1/audit/summary` — agregación por `action`, `resource_type` y `actor_type` en ventana configurable (`hours` `1..720`).
  - `GET /api/v1/audit/export?fmt=csv|json` — exportación de hasta `5000` registros en **CSV** (sanitizando fórmulas `=`, `+`, `-`, `@`, `\t`, `\r` con prefijo `'`) o **JSON** UTC; toda exportación registra un evento inmutable `audit.exported`.
- **Consola Operativa de Webhooks DLQ y Digests (`/settings/webhooks`):**
  - Cola DLQ conectada a `GET /api/v1/webhooks/dlq`, `POST /api/v1/webhooks/dlq/{delivery_id}/retry` y `DELETE /api/v1/webhooks/dlq/{delivery_id}` (con confirmación inline).
  - **Configuración de digest programado:** `GET /api/v1/orgs/digest/config` y `PATCH /api/v1/orgs/digest/config` (`enabled`, `frequency`: `daily | weekly`, `channels`: `["in_app", "email", "slack"]`, mínimo 1 canal cuando está habilitado y registro `digest.config_updated` en `audit_logs`), junto con el envío manual inmediato `POST /api/v1/orgs/digest/send?channels=in_app&window_hours=24`.

### Digest organizacional programado

Un administrador puede gestionar la programación de digests desde `/settings/webhooks` o directamente vía `PATCH /api/v1/orgs/digest/config`:

```json
{
  "enabled": true,
  "frequency": "daily",
  "channels": ["in_app", "email"]
}
```

El envío manual administrativo se realiza con `POST /api/v1/orgs/digest/send?channels=in_app&window_hours=24`.

### Preferencias de Notificaciones, Push Móvil y Retención de Auditoría (Fase 3E)

La plataforma añade preferencias por usuario y tenant (`notification_preferences`), registro de dispositivos móviles (`mobile_push_devices`, migración `0006_mobile_push_preferences.py` con PostgreSQL `FORCE ROW LEVEL SECURITY`) y purga automática diaria de logs antiguos de auditoría:

- **Horarios silenciosos y canales (`/api/v1/notifications/preferences`, `/settings/profile`):** `GET`/`PUT` (`get_tenant_context`) para activar o desactivar `in_app`, `email`, `slack` y `push`, configurar rangos `quiet_start -> quiet_end` (`HH:MM`, soportando cruce de medianoche ej. `22:00 -> 08:00`) en zona horaria IANA (`ZoneInfo`) y controlar `bypass_critical_hitl` (permitiendo alertas `category="approval"` durante horarios silenciosos).
- **Dispositivos móviles Push (`/api/v1/notifications/devices`, `/settings/profile`):** `GET`, `POST` (`201`, upsert por `(org_id, token)`) y `DELETE /api/v1/notifications/devices/{device_id}` (`204`) para plataformas `expo`, `fcm` y `apns`, siempre devolviendo tokens enmascarados (`token_masked`). `MobilePushConnector` envía vía Expo/FCM con timeouts explícitos y marca automáticamente `is_active = False` cuando el proveedor reporta `DeviceNotRegistered` o `NotRegistered`.
- **Retención automática de auditoría (`/api/v1/audit/retention`, `/settings/audit`):** `GET`/`PATCH` (`require_admin`, `StrictInt` `0` = ilimitado o `30..3650` días en `Organization.settings["audit_retention"]`, registrado con `audit.retention_updated`) + tarea programada `audit_retention_sweep` en `WorkerSettings.cron_jobs` (`03:15 UTC`) usando `AuditQueryService.purge_expired_logs` y registrando `audit.purged`.

Configuración en `.env`:
```bash
EXPO_ACCESS_TOKEN=
FCM_SERVER_KEY=
DEFAULT_AUDIT_RETENTION_DAYS=0
```

### Agente Centinela Proactivo y Rate Limiting API por Tenant (Fase 4A)

La plataforma incorpora monitoreo proactivo programado por organización (**Centinela**) y limitación de tasa multi-tenant en ventana deslizante:

- **Agente Centinela Proactivo (`SentinelService`, `sentinel_sweep` en ARQ):**
  - Configurado en `Organization.settings["sentinel"]` (`enabled`, `monitor_dlq`, `monitor_blocked_tasks`, `monitor_failed_runs`, `monitor_github_ci`, `auto_launch_agent`, `cooldown_minutes` `15..1440`).
  - Barrido periódico cada 15 minutos (`minute={0, 15, 30, 45}`, `timezone = UTC`) en `tenant_session(org_id)` inspeccionando webhooks en `dead_letter`, corridas fallidas (`AgentRun`/`WorkflowRun`), tareas bloqueadas/vencidas y fallos recientes de CI en GitHub (cuando la integración está conectada, sin exponer tokens).
  - Deduplicación de alertas por `cooldown_minutes`, despacho a `OWNER`/`ADMIN` vía `NotificationRouter` respetando horarios silenciosos, auditoría (`sentinel.config_updated`, `sentinel.alert_triggered`, `sentinel.agent_launched`) y **contrato Linear estricto** en `auto_launch_agent`: únicamente lanza un `AgentRun` sobre tareas con `assignee_type == "agent"` y `agent_label_authorized == True`.
  - Endpoints admin (`require_admin`): `GET /api/v1/orgs/sentinel/config`, `PATCH /api/v1/orgs/sentinel/config`, `POST /api/v1/orgs/sentinel/run` y vista web `/settings/sentinel`.
- **Rate Limiting Multi-Tenant (`RateLimitMiddleware`):**
  - Middleware ASGI puro respaldado por Redis (`ZSET` sliding window con script Lua atómico y fallback thread-safe en memoria) aplicando límites diferenciados para endpoints de autenticación (`/api/v1/auth*`, `/api/v1/sso/*`) por IP y endpoints API por `org_id` del tenant.
  - Devuelve `429 Too Many Requests` con cabeceras `Retry-After` y `X-RateLimit-Remaining`, excluyendo `/health` y `/metrics`.

Configuración en `.env`:
```bash
RATE_LIMIT_ENABLED=true
RATE_LIMIT_REQUESTS_PER_MINUTE=120
RATE_LIMIT_AUTH_PER_MINUTE=20
```

## Desarrollo del backend en local (sin Docker)

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/uvicorn app.main:app --reload
```
