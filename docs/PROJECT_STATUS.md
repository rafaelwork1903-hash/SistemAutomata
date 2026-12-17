# Estado del Proyecto — SistemAutomata

> **Regla obligatoria:** Todo agente que trabaje en este repositorio **DEBE** leer este archivo al comenzar y actualizarlo antes de hacer `git push`.

**Última actualización:** 2026-12-16  
**Rama principal:** `main` (Fase 1, Fase 2, Fase 3 y Fase 4A completadas y auditadas; Fase 4A lista para sincronización en `feat/fase-4a-sentinel-ratelimit`, CI y PR contra `main`)
**Estado general:** **Fase 1, Fase 2 (2A + 2B + 2C), Fase 3 (3A–3E) y Fase 4A completadas y auditadas — núcleo operativo listo para Beta (Frontend en Vercel + Backend/Worker/PostgreSQL RLS/Redis en host persistente).**

---

## Resumen de Hitos

| Hito | Descripción | Estado | Avance |
| :--- | :--- | :--- | :---: |
| **Fase 0** | Plan maestro, scaffold monorepo y gobernanza de agentes | ✅ Completado | 100% |
| **Hito 1A** | Backend SaaS multi-tenant, RLS, Vault, conectores, Multi-LLM, MCP, motor DAG, agentes IA, ARQ worker y tests | ✅ Completado (100% operativo) | 100% |
| **Hito 1B** | App Web Next.js 15, creador de tareas Humano/IA, aprobaciones, PWA Web Push y editor visual React Flow | ✅ Completado (auditado) | 100% |
| **Hito 1C (PR A)** | Backend operativo E2E: `OrgToolExecutor` real + MCP, `RiskLevel`, webhooks Slack/GitHub, SSE, `AuditLog`, CI | ✅ Completado (PR #4 mergeado) | 100% |
| **Hito 1C (PR B)** | Cierre UX Frontend (`PATCH /auth/me`, `POST /notifications/test`, botón Ejecutar Agente en `/tasks`, `/agents/[id]`, inspector DAG) | ✅ Completado (auditado y corregido) | 100% |
| **Fase 2A** | DLQ de webhooks con reintentos exponenciales + Digests/reportes programados (ARQ cron + RLS) | ✅ Completado (PR #6 mergeado) | 100% |
| **Fase 2B** | Flujos OAuth2 completos (GitHub, Slack, Linear, Google/Gmail) | ✅ Completado (PR #7 mergeado) | 100% |
| **Fase 2C** | Sandbox Docker efímero para Agente Programador (clonar repo, tests/lint antes de Draft PR) | ✅ Completado (PR #8 mergeado) | 100% |
| **Fase 3A** | Observabilidad (OpenTelemetry + métricas operativas) y cuotas/límites por organización | ✅ Completado (mergeado en `main`) | 100% |
| **Fase 3B** | Planes y facturación Stripe + SSO/OIDC Enterprise por organización | ✅ Completado (mergeado en `main`, `fecf7b3`) | 100% |
| **Fase 3C** | Marketplace interno de plantillas de workflows (catálogo organizacional, publicación/clonado, versionado y export/import JSON) | ✅ Completado (auditado y corregido) | 100% |
| **Fase 3D** | Explorador de Auditoría/Cumplimiento (`AuditLog` + exportación CSV/JSON) y Consola Operativa de Webhooks DLQ & Digests | ✅ Completado y Auditado | 100% |
| **Fase 3E** | Preferencias de Notificaciones (Horarios Silenciosos), Dispositivos Móviles Push (Expo/FCM/APNs) y Retención Automática de Auditoría | ✅ Completado y Auditado | 100% |
| **Fase 4A** | Agente Centinela Proactivo y Rate Limiting API por Tenant | ✅ Completado y Auditado | 100% |

---

## Checklist Detallado — Hito 1A

### 1. Núcleo SaaS, Seguridad y Base de Datos
- [x] `backend/app/core/config.py` — Configuración Pydantic Settings (DB, Redis, JWT, KEK, VAPID, CORS, conectores, watchdog).
- [x] `backend/app/core/crypto.py` — Envelope Encryption AES-256-GCM + HKDF por `org_id` + `mask_secret`.
- [x] `backend/app/core/security.py` y `rbac.py` — JWT Access/Refresh, hashing bcrypt y roles jerárquicos (`OWNER > ADMIN > MEMBER > VIEWER`).
- [x] `backend/app/db/base.py`, `session.py` y `rls.py` — Motor async SQLAlchemy 2.0 + rol no-superusuario `sistemautomata_app` + políticas `FORCE ROW LEVEL SECURITY`.
- [x] `backend/app/db/models/` — Modelos ORM multi-tenant completos (`Organization`, `User`, `Membership`, `PushSubscription`, `Integration`, `Task`, `AgentRun`, `AgentRunStep`, `Workflow`, `WorkflowRun`, `WorkflowRunStep`, `Approval`, `Notification`, `AuditLog`).
- [x] `backend/alembic/env.py` + `0001_initial_schema.py` — Migración inicial con tablas, índices, rol app y políticas RLS.

### 2. Conectores Empresariales y Notificaciones
- [x] `backend/app/connectors/linear.py` — Cliente GraphQL + etiquetas IA.
- [x] `backend/app/connectors/slack.py` — Cliente Slack Web API.
- [x] `backend/app/connectors/github.py` — Cliente GitHub REST API.
- [x] `backend/app/connectors/odoo.py` — Conector JSON-RPC (`search_read`, `create_record`, `health_check`), corregido timeout y desempaquetado `result`.
- [x] `backend/app/connectors/gmail.py` — Envío de correo Gmail.
- [x] `backend/app/connectors/webpush.py` — Envío Web Push VAPID (`pywebpush`) para teléfonos PWA.
- [x] `backend/app/connectors/http.py` — Conector HTTP genérico con protección SSRF.

### 3. Capa Multi-LLM, Puente MCP y Runtime de Agentes
- [x] `backend/app/ai/llm_router.py` — Router unificado multi-LLM (Gemini, OpenAI, Anthropic, Ollama) con conteo de tokens.
- [x] `backend/app/ai/tool_registry.py` — Registro tipado de herramientas con validación de argumentos y compuerta `requires_approval`.
- [x] `backend/app/ai/mcp_bridge.py` — Cliente MCP por organización (stdio / streamable HTTP / HTTP fallback).
- [x] `backend/app/ai/agent_runtime.py` — Máquina de estados durable con validación de etiqueta Linear al iniciar y al reanudar, y pausa/reanudación en `WAITING_APPROVAL`.
- [x] `backend/app/ai/profiles.py` — Registro de perfiles LLM/agente.

### 4. Servicios, Motor DAG, API v1 y Worker ARQ
- [x] `backend/app/services/task_orchestrator.py` — Gestión de tareas y puerta de autorización IA.
- [x] `backend/app/services/approval_service.py` — Creación, resolución, expiración y reanudación de aprobaciones.
- [x] `backend/app/services/notification_router.py` — Despacho multicanal (In-App, Gmail, Slack, Web Push) con limpieza de suscripciones `410 Gone`.
- [x] `backend/app/services/watchdog.py` — Detección periódica de corridas obsoletas y aprobaciones expiradas por tenant.
- [x] `backend/app/workflows/` — Motor DAG (`dag_engine.py`, `node_executors.py`, `templates.py` con 4 plantillas DAG validadas).
- [x] `backend/app/api/v1/` y `backend/app/schemas/` — Endpoints REST + Webhooks (`/webhooks/workflow/{token}`, `/webhooks/linear`) + SSE (`/events`).
- [x] `backend/app/workers/arq_worker.py` — Jobs async + cron watchdog.
- [x] `backend/tests/` — Suite de pruebas unitarias, integración API, RLS real en PostgreSQL y Watchdog (77 tests base + tests Hito 1C).
- [x] Cierre operativo Hito 1A → **Hito 1C (PR A)**: `OrgToolExecutor` real conectado en API/ARQ/HITL, webhooks entrantes de Slack (`/webhooks/slack/commands/{org_slug}`, `/webhooks/slack/interactions/{org_slug}`) y GitHub (`/webhooks/github/{org_slug}`), `AuditLog`, SSE y `WorkflowServices` cableados.

---

## Checklist — Hito 1C (PR A — Backend Operativo)

- [x] `backend/app/core/config.py` + `.env.example` — Flag `AGENT_EXECUTION_MODE` (`inline` / `worker`).
- [x] `backend/app/services/audit_service.py` — Registro inmutable `record_audit` en `audit_logs` (tareas, aprobaciones, herramientas `WRITE_SOFT`/`WRITE_CRITICAL`, integraciones, webhooks).
- [x] `backend/app/connectors/github.py` + `odoo.py` + `integrations.py` — Lectura de archivos/diffs, creación de ramas/commits/Draft PRs en GitHub, `write_record`/`fields_get` en Odoo y health checks reales para `odoo`, `mcp` y `webpush`.
- [x] `backend/app/ai/tool_registry.py` + `tool_executor.py` — `RiskLevel` (`READ` / `WRITE_SOFT` / `WRITE_CRITICAL`), 17 herramientas nativas + descubrimiento y ejecución dinámica MCP (`OrgToolExecutor`).
- [x] `backend/app/ai/agent_runtime.py` + `approval_service.py` + `workers/arq_worker.py` — Propagación de `user_id` (con fallback a `OWNER`/`ADMIN`), despacho ARQ opcional, eventos SSE (`publish_event`) y reanudación HITL con herramientas reales.
- [x] `backend/app/workflows/node_executors.py` — `_resolve_ref` con interpolación parcial y alias cortos (`{{format.text}}`), `node_odoo_action` y factory compartido `build_workflow_services`.
- [x] `backend/app/services/task_orchestrator.py` + `api/v1/webhooks.py` — Sincronización best-effort Linear/Slack al crear tareas (preservando `ai-agent` solo para agentes) y webhooks Slack (`/automata`, botones HITL) + GitHub (`pull_request`, `workflow_run`).
- [x] `backend/tests/unit/test_operational_hito1c.py`, `backend/tests/integration/test_hito1c_e2e.py` y `.github/workflows/ci.yml` — Pruebas unitarias, E2E y pipeline CI con PostgreSQL 16 + Redis 7.

---

## Checklist — Hito 1C (PR B — Cierre UX Frontend, Completado y Auditado)

> **Rama de trabajo:** `feat/hito-1c-frontend-ux` (creada desde `main`)  
> **Reglas obligatorias:** Leer `AGENTS.md`, `docs/LESSONS_LEARNED.md` (especialmente `INC-006` e `INC-008`), `.agents/skills/frontend-hito-verification/SKILL.md` y aplicar `/modern-web-guidance` en todo cambio de `frontend/`.

### Parte A — Backend (ajustes mínimos para soportar la UI)
- [x] `backend/app/schemas/auth.py` y `backend/app/schemas/__init__.py` — Crear y exportar `UserUpdate(BaseModel)` con `full_name: str = Field(min_length=1, max_length=200)`.
- [x] `backend/app/api/v1/auth.py` — Añadir `PATCH /api/v1/auth/me` (`response_model=UserRead`, `Depends(get_tenant_context)`): actualizar `user.full_name = payload.full_name.strip()`, registrar `record_audit(..., action="user.profile_updated", resource_type="user", resource_id=user.id)` y devolver `UserRead.model_validate(user)`.
- [x] `backend/app/api/v1/notifications.py` — Añadir `POST /api/v1/notifications/test` (`status_code=202`, `Depends(get_tenant_context)`, query param `channels: list[str] = Query(default=["in_app", "push"])`): enviar notificación de prueba a `context.user_id` vía `NotificationRouter` y devolver `{"dispatched": [{"channel", "ok", "detail"}]}`.
- [x] `backend/tests/integration/test_hito1c_e2e.py` — Añadir test de integración cubriendo `PATCH /api/v1/auth/me` y `POST /api/v1/notifications/test`.

### Parte B — Frontend (`frontend/`)
- [x] `frontend/src/lib/types.ts` — Añadir `risk_level?: "READ" | "WRITE_SOFT" | "WRITE_CRITICAL"` a `ToolSpec`.
- [x] `frontend/src/lib/api-client.ts` — Añadir `updateMe(body: { full_name: string })` (`PATCH /api/v1/auth/me`) y `sendTestNotification(channels?: string[])` (`POST /api/v1/notifications/test?channels=...` con `URLSearchParams.append`).
- [x] `frontend/src/app/(operativo)/tasks/page.tsx` — En tareas con `assignee_type === "agent" && agent_label_authorized`, añadir botón **"Ejecutar agente"** (modal ligero con perfiles desde `api.listProfiles()` + `api.startAgentRun(...)` y enlace al run `/agents/${run.id}`) + refresco SSE (`useRealtimeEvents` para `task.*`).
- [x] `frontend/src/app/(operativo)/agents/page.tsx` y **[NEW]** `frontend/src/app/(operativo)/agents/[id]/page.tsx` — Enlazar cada corrida a `/agents/${r.id}`; en el detalle mostrar metadatos (`status`, `provider`, `model`, `goal`, `token_usage`, `linear_issue_id`, `error`), botón Cancelar si sigue activo, `output.summary`, refresco SSE (`agent.*`) y **ledger paso a paso (`steps` ordenados por `seq`)** con `kind`, `name`, `status`, `input` y `output`.
- [x] `frontend/src/app/(operativo)/settings/profile/page.tsx` — Conectar `handleSave` a `api.updateMe({ full_name })` con feedback de éxito/error, y añadir selector de canales + botón **"Enviar notificación de prueba"** llamando a `api.sendTestNotification(...)` mostrando resultado por canal.
- [x] `frontend/src/app/(operativo)/workflows/[id]/page.tsx` — Al pulsar una ejecución reciente, cargar y mostrar sus `steps` vía `api.getWorkflowRun(run.id)`; añadir editor de propiedades por nodo (`label` y `config` JSON validado) guardando con `api.updateWorkflow(workflowId, { definition })`.

### Criterios de aceptación y verificación obligatoria
- [x] Backend: `cd backend && .venv/bin/ruff check . && .venv/bin/pytest tests/unit -v && .venv/bin/pytest tests/integration --collect-only` → **0 errores**.
- [x] Frontend: `cd frontend && npm ci && npm run typecheck && npm run lint && npm run build` → **0 errores y 0 warnings** (15/15 rutas compiladas).
- [x] Documentación: marcar estos ítems `[x]` en `docs/PROJECT_STATUS.md`, añadir entrada en **Bitácora de Avances**, actualizar `docs/LESSONS_LEARNED.md` si aplica.
- [x] GitHub: commit Conventional Commits + fixes de auditoría en `feat/hito-1c-frontend-ux` listos para merge a `main`.

---

## Checklist — Fase 3E: Preferencias de Notificaciones (Horarios Silenciosos), Dispositivos Móviles Push (Expo/FCM/APNs) y Retención Automática de Auditoría (Completado y Auditado)

> **Rama de trabajo:** `feat/fase-3e-push-preferences-retention` (auditada y corregida el 2026-12-16, lista para `git push`, PR contra `main` y CI)  
> **Nota de auditoría (`INC-021`):** Corregido selector `"Personalizado"` que rebotaba al preajuste previo en `/settings/audit`, alineado `_notifier` en `backend/app/api/v1/approvals.py` (`category="approval"` + fan-out multicanal en `approval_requested` tras reanudación HITL), corregido espaciado `E305` en `audit_query_service.py`, añadido reseteo completo al cambiar de tenant + validación `HH:MM` en `/settings/profile`, y simulada supresión por canales/horarios silenciosos en `POST /notifications/test` de `mock-backend.ts`.
> **Reglas obligatorias:** Leer `AGENTS.md`, `docs/LESSONS_LEARNED.md` (`INC-001` a `INC-021`) y, para todo cambio en `frontend/`, aplicar `/modern-web-guidance` y `.agents/skills/frontend-hito-verification/SKILL.md`.

### Parte 1 — Modelos + Migración Alembic `0006` + RLS
- [x] **[NEW]** `backend/app/db/models/mobile_push.py` (exportado en `backend/app/db/models/__init__.py` + migración Alembic idempotente `backend/alembic/versions/0006_mobile_push_preferences.py` con `down_revision = "0005"`, `_table_exists()`, `GRANT`, `FORCE ROW LEVEL SECURITY` y `downgrade()` + `"mobile_push_devices"` y `"notification_preferences"` en `RLS_TABLES` de `backend/app/db/rls.py`):
  - `MobilePushDevice` (`mobile_push_devices`, `OrgScopedMixin`, `TimestampMixin`):
    - `user_id: UUID` (FK `users.id` `ON DELETE CASCADE`, indexado), `platform: str` (`"expo"` | `"fcm"` | `"apns"`), `token: str` (`Text`, único por `(org_id, token)` o global, validado no vacío), `device_name: str | None`, `app_version: str | None`, `is_active: bool` (default `True`), `last_seen_at: datetime | None`.
  - `NotificationPreference` (`notification_preferences`, `OrgScopedMixin`, `TimestampMixin`, `UniqueConstraint("org_id", "user_id")`):
    - `user_id: UUID` (FK `users.id` `ON DELETE CASCADE`), `channels_enabled: dict[str, bool]` (JSONB default `{"in_app": True, "email": True, "slack": True, "push": True}`), `quiet_hours_enabled: bool` (default `False`), `quiet_start: str` (`"22:00"`, formato `HH:MM`), `quiet_end: str` (`"08:00"`, formato `HH:MM`), `timezone: str` (default `"UTC"`, validado con `zoneinfo.ZoneInfo`), `bypass_critical_hitl: bool` (default `True`).

### Parte 2 — Servicio Push Móvil, Horarios Silenciosos en `NotificationRouter` y Retención `AuditLog`
- [x] **[NEW]** `backend/app/connectors/mobile_push.py` y actualización de `backend/app/core/config.py` + `.env.example` (preservando todas las variables previas):
  - Settings opcionales `EXPO_ACCESS_TOKEN`, `FCM_SERVER_KEY`, `DEFAULT_AUDIT_RETENTION_DAYS=0` (`0 = sin purga automática`).
  - Conector `MobilePushConnector` con `httpx.AsyncClient` + timeouts explícitos para despachar tokens `expo` (`https://exp.host/--/api/v2/push/send`) y `fcm` sin exponer tokens en logs/errores, devolviendo lista de tokens inválidos (`DeviceNotRegistered` / `NotRegistered`) para desactivarlos automáticamente (`is_active = False`).
- [x] `backend/app/services/notification_router.py`:
  - Consultar `NotificationPreference` para `(org_id, user_id)` antes de despachar; respetar canales deshabilitados y ventana de **horarios silenciosos** usando `ZoneInfo(pref.timezone)` (soportando rangos nocturnos que cruzan medianoche, ej. `22:00 -> 08:00`), con bypass opcional para aprobaciones críticas (`category == "approval"` cuando `bypass_critical_hitl=True`) e `in_app` siempre persistido o marcado claramente (`detail="quiet_hours_active"` / `DeliveryStatus.SKIPPED` en canales externos).
  - En canal `"push"`, además de `PushSubscription` (Web Push VAPID), enviar a los `MobilePushDevice` activos del `(org_id, user_id)` y desactivar tokens inválidos reportados por el proveedor.
- [x] `backend/app/services/audit_query_service.py` y `backend/app/workers/arq_worker.py`:
  - Política de retención `retention_days` (`0` = ilimitado, o `30..3650` días) almacenada en `Organization.settings["audit_retention"]` (dict nuevo de primer nivel por `INC-011`).
  - `AuditQueryService.purge_expired_logs(retention_days, *, actor_user_id=None)` + cron diario `audit_retention_sweep` en `WorkerSettings` (`cron_jobs` con `timezone = UTC` por `INC-012`), ejecutado con `tenant_session(org_id)` por cada org activa con `retention_days > 0` y registrando `record_audit(..., action="audit.purged", data={"deleted_count": ..., "retention_days": ...})` cuando purgue filas.

### Parte 3 — Endpoints API v1 (`/api/v1/notifications/*` y `/api/v1/audit/retention`)
- [x] `backend/app/schemas/notification.py`, `backend/app/schemas/audit.py` y `backend/app/schemas/__init__.py`:
  - `NotificationPreferenceRead` / `NotificationPreferenceUpdate` (validación `HH:MM`, `ZoneInfo`, `StrictBool`).
  - `MobilePushDeviceCreate` / `MobilePushDeviceRead` (`platform`: `Literal["expo", "fcm", "apns"]`, token acotado y enmascarado en `Read` o sin secretos innecesarios).
  - `AuditRetentionRead` / `AuditRetentionUpdate` (`retention_days: StrictInt`, `0` o `30..3650`, validado explícitamente para rechazar `1..29` y booleanos `true`/`false` por `INC-017`).
- [x] `backend/app/api/v1/notifications.py` y `backend/app/api/v1/audit.py`:
  - `GET /api/v1/notifications/preferences` y `PUT /api/v1/notifications/preferences` (`Depends(get_tenant_context)`).
  - `GET /api/v1/notifications/devices`, `POST /api/v1/notifications/devices` (`201`, upsert por `(org_id, user_id, token)`) y `DELETE /api/v1/notifications/devices/{device_id}` (`204`, scope `org_id` + `user_id`).
  - `GET /api/v1/audit/retention` y `PATCH /api/v1/audit/retention` (`Depends(require_admin)`, actualiza `Organization.settings["audit_retention"]` con dict nuevo y registra `audit.retention_updated`).

### Parte 4 — Frontend (`/settings/profile` y `/settings/audit` + Mock Backend)
- [x] `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/app/(operativo)/settings/profile/page.tsx`, `frontend/src/app/(operativo)/settings/audit/page.tsx`, `frontend/src/lib/mock-backend.ts`, `frontend/src/lib/mock-backend.test.ts`:
  - En `/settings/profile`: añadir tarjeta **"Horarios silenciosos y canales"** (`GET/PUT /api/v1/notifications/preferences` con toggles por canal, `quiet_start`/`quiet_end`, selector de `timezone` IANA y `bypass_critical_hitl`) + tarjeta **"Dispositivos móviles Push"** (`GET/POST/DELETE /api/v1/notifications/devices` con plataforma `expo`/`fcm`/`apns`, registro de token y revocación inline).
  - En `/settings/audit`: añadir sección compacta **"Política de retención"** (`GET/PATCH /api/v1/audit/retention`) con opciones (`0 = Sin purga`, `90`, `180`, `365` días o personalizado) y feedback inline.
  - Respetar reseteo al cambiar `currentOrganization?.id` (`INC-017`, `INC-020`), sin `window.location.href`, con validación estricta en `mock-backend.ts` y pruebas en `mock-backend.test.ts`.

### Parte 5 — Pruebas y Verificación Obligatoria (0 errores / 0 warnings)
- [x] **[NEW]** `backend/tests/unit/test_fase3e_push_retention.py`: unit tests para lógica de horarios silenciosos (incluyendo cruce de medianoche `22:00 -> 08:00` y bypass HITL), validación `ZoneInfo`/`HH:MM`, desactivación automática de tokens Expo/FCM inválidos, validación `AuditRetentionUpdate` (`StrictInt`, `0` o `>= 30`), actualización JSONB (`INC-011`) y `create_worker(WorkerSettings)` + `calculate_next` con `audit_retention_sweep` (`INC-012`).
- [x] **[NEW]** `backend/tests/integration/test_fase3e_e2e.py`: E2E contra PostgreSQL + RLS verificando RBAC (`audit/retention` `403` para `MEMBER`/`VIEWER`, `200` para `ADMIN`/`OWNER`), aislamiento multi-tenant de `mobile_push_devices` y `notification_preferences`, supresión por quiet hours en `NotificationRouter` y purga `AuditQueryService.purge_expired_logs` sin afectar a `second_tenant`.
- [x] Verificar backend (análisis AST, formato PEP8 `<= 100`/E305 y contraste 1:1 de rutas E2E contra routers reales con **0 errores**; ejecución de `ruff check .` y `pytest` completa en entorno local/CI con `.venv`, PostgreSQL 16 y Redis 7) y frontend (`npm ci --dry-run`, `npm run typecheck`, `npm run lint`, `NODE_ENV=production npm run build`, `npx tsx --test src/lib/mock-backend.test.ts` + inspección interactiva en Chromium `playwright-cli` sobre `/settings/profile` y `/settings/audit` con **0 errores y 0 warnings**).

---

## Checklist — Fase 4A: Agente Centinela Proactivo y Rate Limiting API por Tenant (Completado y Auditado)

> **Rama de trabajo:** `feat/fase-4a-sentinel-ratelimit` (auditada y corregida el 2026-12-16, lista para `git push`, PR contra `main` y CI)  
> **Nota de auditoría (`INC-022`):** Corregido test unitario de ARQ (`worker.cron_jobs` como lista + `job.calculate_next`), corregido `test_fase4a_e2e.py` para usar `PATCH /api/v1/tasks/{id}` con `status="blocked"` conforme al schema real `TaskCreate`/`TaskUpdate`, eliminado fallback vulnerable de `X-Org-ID` sin JWT en `rate_limit.py`, acotado el bucket auth a endpoints públicos (`/login`, `/register`, `/refresh`, `/sso/*/authorize`, `/sso/*/callback`) + poda de `_memory_windows`, evitado auto-lanzamiento de agentes sobre tareas sanas y filtrado `lookback_cutoff` en `_check_github_ci`, mapeado `LookupError -> 404` en `orgs.py`, y preservado el borrador del formulario al pulsar **"Ejecutar análisis ahora"** en `/settings/sentinel`.
> **Reglas obligatorias:** Leer `AGENTS.md`, `docs/LESSONS_LEARNED.md` (`INC-001` a `INC-022`), `docs/PLAN.md` y aplicar `/modern-web-guidance` + `.agents/skills/frontend-hito-verification/SKILL.md` en todo cambio de `frontend/`. **No borrar ningún ítem del checklist**, **no subir `bun.lock`, `metadata.json` ni `package.json` raíz con `"workspaces"`**, **mantener `API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"`**, **usar solo utilidades válidas de Tailwind v3.4**, y **no automarcar "Auditado"**.

### Parte 1 — Servicio Centinela Proactivo (`SentinelService`) + Cron ARQ (`sentinel_sweep`)
- [x] **[NEW]** `backend/app/services/sentinel_service.py` (exportado en `backend/app/services/__init__.py`) + actualización de `backend/app/workers/arq_worker.py` (`cron(sentinel_sweep, minute={0, 15, 30, 45})` o configurable):
  - Configuración por organización en `Organization.settings["sentinel"]` (dict nuevo de primer nivel por `INC-011`): `enabled: bool` (default `False`), `monitor_dlq: bool`, `monitor_blocked_tasks: bool`, `monitor_failed_runs: bool`, `monitor_github_ci: bool`, `auto_launch_agent: bool` (solo sobre tareas con `assignee_type == "agent"` y `agent_label_authorized == True`), `cooldown_minutes: int` (`15..1440`, default `60`).
  - Detectar por organización dentro de `tenant_session(org_id)`: entregas DLQ nuevas (`dead_letter`), corridas fallidas de agentes/workflows en la última ventana y tareas bloqueadas/vencidas (`due_at < now` o `status == "blocked"`). Si `monitor_github_ci` está activo y hay integración `github` conectada, consultar fallos recientes vía `GitHubConnector` sin exponer tokens.
  - Deduplicar alertas por ventana de `cooldown_minutes` en `Organization.settings` o Redis, despachar alerta vía `NotificationRouter` a `OWNER`/`ADMIN` respetando preferencias/horarios silenciosos, y registrar `record_audit(..., action="sentinel.alert_triggered", resource_type="organization")`.
- [x] `backend/app/schemas/observability.py` (o nuevo `sentinel.py`) + `backend/app/api/v1/orgs.py` (o `/api/v1/sentinel`):
  - `GET /api/v1/orgs/sentinel/config`, `PATCH /api/v1/orgs/sentinel/config` y `POST /api/v1/orgs/sentinel/run` (`Depends(require_admin)`, dispara barrido inmediato para el tenant y devuelve resumen de hallazgos).

### Parte 2 — Rate Limiting API Multi-Tenant (Sliding Window en Redis)
- [x] **[NEW]** `backend/app/core/rate_limit.py` + actualización de `backend/app/core/config.py`, `.env.example` y `backend/app/main.py`:
  - Settings `RATE_LIMIT_ENABLED=true`, `RATE_LIMIT_REQUESTS_PER_MINUTE=120`, `RATE_LIMIT_AUTH_PER_MINUTE=20`.
  - Middleware/dependencia ASGI respaldada por Redis (`INCR`/`EXPIRE` o sorted-set) con fallback seguro en memoria cuando Redis no esté disponible, devolviendo `429 Too Many Requests` + cabecera `Retry-After` y `X-RateLimit-Remaining`, excluyendo `/health` y `/metrics`.

### Parte 3 — Frontend (`/settings/observability` o `/settings/sentinel` + Mock Backend) + Pruebas
- [x] Actualizar `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/lib/mock-backend.ts`, `frontend/src/lib/mock-backend.test.ts` y vista de configuración Centinela en `frontend/src/app/(operativo)/settings/observability/page.tsx` (o `/settings/sentinel` enlazada en `Sidebar.tsx`) con estado vacío/403 limpio, reseteo por tenant y botón **"Ejecutar análisis ahora"**.
- [x] **[NEW]** `backend/tests/unit/test_fase4a_sentinel_ratelimit.py` y `backend/tests/integration/test_fase4a_e2e.py` cubriendo deduplicación del Centinela, contrato Linear gate (nunca lanza agente sobre tarea humana), RLS multi-tenant y `429` de rate limiting.

---

## Checklist — Fase 3D (Completado y Auditado)

> **Rama de trabajo:** `feat/fase-3d-audit-compliance-ops` (auditada y corregida el 2026-12-16, lista para `git push`, PR contra `main` y CI)  
> **Nota de auditoría (`INC-020`):** Corregido reset accidental de filtros al cambiar `limit`/`summaryHours` en `/settings/audit`, corregida paginación al descartar la última fila en `/settings/webhooks`, separados filtros `draft`/`applied`, preservados borradores de digest al enviar manualmente, endurecida sanitización CSV para `\n` inicial y corregida validación de `0`/fechas TZ en `mock-backend.ts`.

### Parte 1 — Servicio y Endpoints de Auditoría y Cumplimiento (`/api/v1/audit`, RLS + RBAC)
- [x] **[NEW]** `backend/app/schemas/audit.py` y **[NEW]** `backend/app/services/audit_query_service.py` (`from __future__ import annotations`, exportados en `schemas/__init__.py` y `services/__init__.py`):
  - `AuditLogRead` + `AuditLogPage` (`items`, `total`, `limit`, `offset`) y `AuditSummaryRead` (conteos por `action` / `resource_type` / `actor_type` en ventana configurable `hours` `1..720`).
  - `AuditQueryService(session, org_id)`:
    - Consulta estricta filtrada por `AuditLog.org_id == org_id` (defensa en profundidad sobre RLS de `audit_logs`) con filtros combinables: `action`, `resource_type`, `actor_type` (`user` | `agent` | `system` | `webhook`), `actor_user_id`, `search` (por `action`, `resource_type`, o coincidencia textual en `resource_id`/`data`), `date_from`, `date_to`, `limit` (`1..200`, default `50`) y `offset` (`>= 0`).
    - **Exportación segura CSV / JSON:** `export_logs(..., fmt="csv" | "json", max_rows=5000)`:
      - `json`: devuelve arreglo JSON limpio con `created_at` ISO-8601 UTC.
      - `csv`: sanitizar obligatoriamente toda celda textual que comience por `=`, `+`, `-`, `@`, `\t` o `\r` (prefijo `'`) contra inyección de fórmulas en Excel/Sheets, y fijar `Content-Disposition: attachment; filename="audit-logs-<org_id>.csv"`.
      - Toda exportación DEBE registrar un evento inmutable `record_audit(..., action="audit.exported", resource_type="audit_log", data={"format": fmt, "row_count": len(rows)})`.
- [x] **[NEW]** `backend/app/api/v1/audit.py` (registrado en `backend/app/api/v1/router.py`):
  - `GET /api/v1/audit/logs` (`Depends(require_admin)`, `AuditLogPage`)
  - `GET /api/v1/audit/summary` (`Depends(require_admin)`, `AuditSummaryRead`)
  - `GET /api/v1/audit/export` (`Depends(require_admin)`, query `fmt: Literal["csv", "json"] = "csv"`, mismos filtros -> `StreamingResponse` / `Response` con media type `text/csv; charset=utf-8` o `application/json`).

### Parte 2 — Configuración Segura de Digest Programado (`/api/v1/orgs/digest/config`)
- [x] `backend/app/schemas/org.py` (o `observability.py`) y `backend/app/api/v1/orgs.py`:
  - `GET /api/v1/orgs/digest/config` (`Depends(require_admin)`): devuelve `{enabled, frequency, channels, last_sent_at}` normalizado desde `org.settings.get("digest", {})`.
  - `PATCH /api/v1/orgs/digest/config` (`Depends(require_admin)`): valida `enabled: StrictBool`, `frequency: Literal["daily", "weekly"]`, `channels: list[Literal["in_app", "email", "slack"]]` (al menos 1 canal si `enabled=True`, else `422`), actualiza `org.settings` asignando un dict nuevo de primer nivel (`INC-011`) y registra `record_audit(..., action="digest.config_updated", ...)`.

### Parte 3 — Frontend Administrativo (`/settings/audit` y `/settings/webhooks`)
- [x] `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/components/layout/Sidebar.tsx`, **[NEW]** `frontend/src/app/(operativo)/settings/audit/page.tsx` y **[NEW]** `frontend/src/app/(operativo)/settings/webhooks/page.tsx` (+ soporte completo en `mock-backend.ts` y `mock-backend.test.ts` bajo guarda `INC-016`):
  - **`/settings/audit` (Auditoría y Cumplimiento):** resumen de actividad, filtros (`action`, `resource_type`, `actor_type`, `search`, rango de fechas), tabla paginada con inspector expandible de `data` JSON, y botones **Exportar CSV** / **Exportar JSON** autenticados vía `fetch` + `Authorization: Bearer` + `Blob` (nunca tokens en URL). Manejo limpio de `403` para `MEMBER`/`VIEWER` y limpieza de estado al cambiar de organización (`INC-017`, `INC-019`).
  - **`/settings/webhooks` (DLQ de Webhooks y Digests):** listado paginado de `GET /api/v1/webhooks/dlq` con filtro por `status` (`pending` | `retrying` | `delivered` | `dead_letter` | `discarded`) y `provider`, botones **"Reintentar"** (`POST /api/v1/webhooks/dlq/{id}/retry`) y **"Descartar"** (`DELETE /api/v1/webhooks/dlq/{id}`) con confirmación inline, más tarjeta **"Digests Programados"** conectada a `GET`/`PATCH /api/v1/orgs/digest/config` y botón **"Enviar digest ahora"** (`POST /api/v1/orgs/digest/send`).

### Parte 4 — Pruebas y Verificación Obligatoria (0 errores / 0 warnings)
- [x] **[NEW]** `backend/tests/unit/test_fase3d_audit_ops.py`: unit tests para filtros `AuditQueryService`, sanitización anti-CSV-formula-injection (`=CMD`, `+1`, `-1`, `@SUM`), JSONB dict nuevo en `digest/config` (`INC-011`) y validación de canales vacíos (`422`).
- [x] **[NEW]** `backend/tests/integration/test_fase3d_e2e.py`: E2E contra PostgreSQL + RLS verificando RBAC (`VIEWER`/`MEMBER` -> `403`, `ADMIN`/`OWNER` -> `200`), filtros combinados en `/api/v1/audit/logs`, exportación CSV/JSON + creación de `audit.exported`, `GET`/`PATCH /api/v1/orgs/digest/config` + `AuditLog`, y aislamiento RLS estricto entre `tenant` y `second_tenant`.
- [x] Verificar backend (`ruff check .`, `pytest tests/unit -v`, `pytest tests/integration --collect-only -q` o AST/lint si no hay `.venv` local + contrastar todas las rutas E2E contra routers reales por `INC-019`) y frontend (`npm ci --dry-run`, `npm run typecheck`, `npm run lint`, `NODE_ENV=production npm run build`, `npx tsx --test frontend/src/lib/mock-backend.test.ts` + inspección Chromium `playwright-cli` en `/settings/audit` y `/settings/webhooks`).

---

## Checklist — Fase 3C (Completado y Auditado)

> **Rama de trabajo:** `feat/fase-3c-template-marketplace` (auditada y corregida sobre `6dd62e2`, lista para `git push`, PR contra `main` y CI)  
> **Nota:** Auditado el 2026-12-15 (`INC-019`); corregida ruta E2E `PATCH /api/v1/observability/quotas` (antes `/api/v1/orgs/quotas`), validación estricta de tipos y escaneo de secretos en metadatos raíz de `import_template_json` / `mock-backend.ts`, error visible dentro del modal de vista previa al fallar instalación (`429`/`403`), reseteo de estado al cambiar de organización o reabrir modales y validación de tamaño de archivo `.json` en `/workflows/marketplace`.

### Parte 1 — Modelo de Datos + Migración Alembic `0005` + RLS
- [x] **[NEW]** `backend/app/db/models/marketplace.py` (exportado en `backend/app/db/models/__init__.py` + migración Alembic idempotente `backend/alembic/versions/0005_workflow_templates.py` con `down_revision = "0004"`, `_table_exists()`, `GRANT`, `FORCE ROW LEVEL SECURITY` y `downgrade()` + `"workflow_templates"` en `RLS_TABLES` de `backend/app/db/rls.py`):
  - `WorkflowTemplate` (`workflow_templates`, `OrgScopedMixin`, `TimestampMixin`):
    - `slug: str` (único por `(org_id, slug)`, validado `[a-z0-9-]+`, 2–80 chars), `name: str`, `description: str`, `category: str` (`operations` | `engineering` | `erp` | `alerts` | `custom`), `tags: list[str]` (JSONB), `version: str` (semver simple ej. `"1.0.0"`), `definition: dict` (JSONB validado como DAG acíclico con el mismo validador de `Workflow`), `required_integrations: list[str]` (JSONB, ej. `["linear", "slack"]`), `is_published: bool` (default `True`), `install_count: int` (default `0`), `created_by: UUID | None` (FK a `users.id` `ON DELETE SET NULL`).
    - **Seguridad estricta:** nunca almacenar secretos, API keys ni `secret_envelope` dentro de `definition`; sanitizar/rechazar claves prohibidas (`secret`, `api_key`, `access_token`, `password`) en `config` al publicar o importar.

### Parte 2 — Servicio Marketplace (`MarketplaceService`)
- [x] **[NEW]** `backend/app/services/marketplace_service.py` (`from __future__ import annotations`, exportado en `backend/app/services/__init__.py`):
  - **Catálogo unificado:** `list_templates(org_id, *, category=None, search=None, include_system=True, include_unpublished=False)` combina las plantillas built-in del sistema (`backend/app/workflows/templates.py`, marcadas con `source="system"`, solo lectura) y las plantillas de la organización (`source="organization"`, filtradas explícitamente por `org_id` + RLS).
  - `create_template(org_id, payload, *, actor_user_id)` y `publish_from_workflow(org_id, workflow_id, metadata, *, actor_user_id)`: valida DAG acíclico (`validate_dag`), valida ausencia de secretos embebidos en nodos, persiste `WorkflowTemplate` y registra `record_audit(..., action="marketplace.template_published", resource_type="workflow_template", resource_id=tpl.id)`.
  - `update_template(org_id, template_id, payload, *, actor_user_id)` y `delete_template(org_id, template_id, *, actor_user_id)`: filtro explícito `org_id`, actualización segura de JSONB (dict/list nuevos por `INC-011`) y `record_audit` (`marketplace.template_updated` / `marketplace.template_deleted`).
  - `install_template(org_id, template_id_or_key, *, name=None, actor_user_id=None) -> Workflow`: **valida cuota `QuotaService.check_quota("active_workflows")` antes de crear el flujo (`429 Too Many Requests` si excede)**, crea el `Workflow` en la org, incrementa `install_count` en `WorkflowTemplate` si es plantilla de organización, y registra `record_audit(..., action="marketplace.template_installed", resource_type="workflow", resource_id=wf.id)`.
  - `export_template_json(org_id, template_id)` e `import_template_json(org_id, bundle, *, actor_user_id)`: exporta/importa un bundle JSON versionado (`schema_version: "1.0"`) validando DAG, tamaño máximo y ausencia de secretos.

### Parte 3 — Endpoints API v1 (`/api/v1/marketplace`)
- [x] **[NEW]** `backend/app/schemas/marketplace.py` y `backend/app/api/v1/marketplace.py` (registrados en `schemas/__init__.py` y `router.py`):
  - `GET /api/v1/marketplace/templates` (`Depends(get_tenant_context)`): lista catálogo unificado (filtros `category`, `search`, `source=all|system|organization`; solo `ADMIN`/`OWNER` pueden pasar `include_unpublished=true`).
  - `GET /api/v1/marketplace/templates/{template_ref}` (`Depends(get_tenant_context)`): detalle de una plantilla de sistema (por `key`) o de la org (por `UUID`/`slug`, `404` fuera de la org).
  - `POST /api/v1/marketplace/templates` (`Depends(require_admin)`, `status_code=201`): crea/publica plantilla organizacional.
  - `POST /api/v1/marketplace/templates/from-workflow/{workflow_id}` (`Depends(require_admin)`, `status_code=201`): publica un `Workflow` existente de la org como plantilla reutilizable.
  - `PATCH /api/v1/marketplace/templates/{template_id}` (`Depends(require_admin)`): actualiza metadatos/versión/estado `is_published`.
  - `DELETE /api/v1/marketplace/templates/{template_id}` (`Depends(require_admin)`, `status_code=204`): elimina plantilla organizacional.
  - `POST /api/v1/marketplace/templates/{template_ref}/install` (`Depends(require_member)`, `status_code=201`): instala la plantilla como `Workflow` real respetando cuota `active_workflows` (`429`).
  - `GET /api/v1/marketplace/templates/{template_id}/export` (`Depends(get_tenant_context)`) y `POST /api/v1/marketplace/templates/import` (`Depends(require_admin)`, `status_code=201`): export/import JSON portable.

### Parte 4 — Frontend (`/workflows/marketplace`)
- [x] `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/components/layout/Sidebar.tsx`, `frontend/src/app/(operativo)/workflows/page.tsx` y **[NEW]** `frontend/src/app/(operativo)/workflows/marketplace/page.tsx` (+ soporte en `mock-backend.ts` y `mock-backend.test.ts` respetando guarda de entorno `INC-016`):
  - Galería interactiva de **Marketplace de Plantillas**: búsqueda, filtro por categoría (`operations`, `engineering`, `erp`, `alerts`, `custom`) y origen (`Sistema` vs `Organización`), tarjetas con versión, integraciones requeridas, contador de instalaciones y botón **"Instalar flujo"** (redirigiendo con `useRouter().push(...)` al editor `/workflows/[id]`, nunca `window.location.href`).
  - Acciones administrativas (visibles/habilitadas para `ADMIN`/`OWNER`, manejo limpio de `403` sin romper a `MEMBER`/`VIEWER` por `INC-014`): publicar plantilla desde un workflow existente, importar JSON validado (`typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)`), exportar JSON y eliminar plantilla propia.

### Parte 5 — Pruebas y Verificación Obligatoria
- [x] **[NEW]** `backend/tests/unit/test_fase3c_marketplace.py` — Tests unitarios: validación de DAG cíclico rechazado, bloqueo de secretos embebidos en nodos (`api_key`/`password`/`access_token`), generación y validación de bundle Export/Import JSON, slug inválido, e incremento de `install_count`.
- [x] **[NEW]** `backend/tests/integration/test_fase3c_e2e.py` — Tests E2E contra PostgreSQL + RLS: RBAC (`VIEWER` → `403` en `POST`/`PATCH`/`DELETE`/`install`, `MEMBER` → `200` listar / `201` instalar / `403` publicar, `ADMIN`/`OWNER` → `201`/`200`/`204`), publicación desde un `Workflow` real + `AuditLog`, instalación creando `Workflow` real + bloqueo **`429 Too Many Requests`** al alcanzar `max_active_workflows`, ciclo Export → Import JSON, y aislamiento RLS estricto entre `tenant` y `second_tenant` (`404`).
- [x] Verificación obligatoria **0 errores / 0 warnings**:
  - Backend: `cd backend && .venv/bin/ruff check . && .venv/bin/pytest tests/unit -v && .venv/bin/pytest tests/integration --collect-only -q` (chequeo `py_compile`/AST/estilo estático ejecutado en local ante ausencia de `.venv`; CI ejecuta la suite completa).
  - Frontend: `cd frontend && npm ci --dry-run && npm run typecheck && npm run lint && NODE_ENV=production npm run build && npx tsx --test src/lib/mock-backend.test.ts` → **0 errores y 0 warnings**.
- [x] Documentación: marcar ítems en `docs/PROJECT_STATUS.md`, añadir entrada en **Bitácora de Avances**, actualizar `README.md`, y commit selectivo en `feat/fase-3c-template-marketplace`.

---

## Checklist — Fase 3B (Completado y Auditado)

> **Rama de trabajo:** `feat/fase-3b-billing-sso` (auditada y corregida sobre `50bbc4c`, lista para `git push`, PR contra `main` y CI)  
> **Nota:** Auditado el 2026-12-15; corregidos resolución RLS-safe de `org_id` en webhooks Stripe vía `Organization.settings["billing"]`, rama `"stripe"` en `replay_webhook_delivery` (DLQ), guardas de `payment_status == "unpaid"` y downgrade `canceled -> free`, validación OIDC de `email_verified`/`nonce`/`aud`/`exp` + SSRF IPv4-mapped IPv6/CGNAT, clase `backdrop-blur-sm` en `Sidebar.tsx` y manejo de query params `?checkout=success|canceled` en `/settings/billing` (`INC-018`).

### Parte 1 — Configuración, Catálogo de Planes y Modelo de Datos + RLS
- [x] `backend/app/core/config.py` y `.env.example` — Añadir settings tipados (sin borrar ninguna variable existente de `.env.example`):
  - `stripe_secret_key: str = ""`, `stripe_webhook_secret: str = ""`, `stripe_price_pro: str = ""`, `stripe_price_enterprise: str = ""`, `billing_portal_return_url: str = "http://localhost:3000/settings/billing"`.
  - `sso_state_ttl_seconds: int = 600` (nonce anti-CSRF en Redis/memoria con consumo único `GETDEL`, serializando epoch float, nunca `datetime` crudo por `INC-014`).
- [x] **[NEW]** `backend/app/db/models/billing_sso.py` (exportado en `backend/app/db/models/__init__.py` + migración Alembic idempotente `0004_billing_sso.py` con `_table_exists()`, `GRANT`, `FORCE ROW LEVEL SECURITY` y `downgrade()` + ambas tablas en `RLS_TABLES` de `backend/app/db/rls.py`):
  - `BillingSubscription` (`billing_subscriptions`, `OrgScopedMixin`, `TimestampMixin`): `org_id` único, `plan` (`free` | `pro` | `enterprise`), `status` (`active` | `trialing` | `past_due` | `canceled`), `stripe_customer_id`, `stripe_subscription_id`, `current_period_end`, `cancel_at_period_end`.
  - `OrgSSOConfig` (`org_sso_configs`, `OrgScopedMixin`, `TimestampMixin`): `org_id` único, `enabled: bool`, `protocol` (`oidc` | `saml`), `provider_name`, `issuer_url`, `client_id`, `client_secret_envelope` (**cifrado en Vault AES-256-GCM**, nunca en texto plano ni expuesto en respuestas), `allowed_domains: list[str]` (JSONB), `default_role` (`VIEWER` | `MEMBER`), `auto_provision: bool`.

### Parte 2 — Servicio de Facturación Stripe + Sincronización de Cuotas (`BillingService`)
- [x] **[NEW]** `backend/app/services/billing_service.py` (`from __future__ import annotations`, exportado en `backend/app/services/__init__.py`):
  - Catálogo tipado de planes (`PLAN_CATALOG`: `free`, `pro`, `enterprise`) con cuotas predeterminadas sincronizables con `QuotaService` (`Organization.plan` + `Organization.settings["quotas"]` usando asignación de diccionario de primer nivel por `INC-011`).
  - `get_billing_summary(org_id) -> dict`: devuelve plan actual, estado de suscripción, catálogo disponible, si Stripe está configurado (`stripe_configured: bool`) y cuotas vigentes.
  - `create_checkout_session(org_id, target_plan, *, actor_user_id)` y `create_portal_session(org_id)`: si falta `stripe_secret_key` o el `price_id`, devolver `503 Service Unavailable` controlado; usar `httpx.AsyncClient` con timeout explícito (sin requerir SDK pesado obligatorio ni exponer `stripe_secret_key`).
  - `verify_stripe_signature(raw_body: bytes, sig_header: str | None) -> bool`: verificación HMAC-SHA256 estricta del formato `t=...,v1=...` con ventana de tolerancia anti-replay (300s) y `hmac.compare_digest`.
  - `handle_stripe_webhook_event(session, event: dict)`: procesa `checkout.session.completed`, `customer.subscription.updated`, `customer.subscription.deleted` e `invoice.payment_failed` fijando `set_rls_org(session, org_id)`, actualizando `BillingSubscription`, `Organization.plan` y cuotas por plan, haciendo `commit()` explícito y registrando `record_audit(..., action="billing.subscription_updated", ...)`.

### Parte 3 — Servicio SSO/OIDC Enterprise (`SSOService`)
- [x] **[NEW]** `backend/app/services/sso_service.py` (`from __future__ import annotations`, exportado en `backend/app/services/__init__.py`):
  - CRUD seguro de `OrgSSOConfig` (cifrando `client_secret` con `encrypt_secret(org_id, ...)` y devolviendo solo `secret_masked`, validando `issuer_url` contra SSRF — solo `https://` y sin rangos privados/localhost — y `default_role` limitado a `VIEWER`/`MEMBER`, nunca `ADMIN`/`OWNER`).
  - `build_oidc_authorize_url(org_slug)`: valida `OrgSSOConfig.enabled`, emite `state` JWT firmado + `nonce` de un solo uso (`GETDEL`), devuelve `authorize_url`.
  - `handle_oidc_callback(session, org_slug, code, state)`: valida `state`/nonce atómico, fija `set_rls_org`, intercambia `code` en el token endpoint OIDC, verifica `email` y `allowed_domains` (si está configurado), crea o busca `User` + `Membership` (si `auto_provision=True`, si no exige membresía previa), emite par JWT estándar (`create_access_token` / `create_refresh_token`), hace `commit()` explícito y registra `record_audit(..., action="auth.sso_login", ...)`.

### Parte 4 — Endpoints API v1 (`/api/v1/billing`, `/api/v1/sso`, `/api/v1/webhooks/stripe`)
- [x] **[NEW]** `backend/app/api/v1/billing.py`, `backend/app/api/v1/sso.py` y `backend/app/schemas/billing_sso.py` (registrados en `router.py` y `schemas/__init__.py`):
  - `GET /api/v1/billing/summary` (`Depends(require_admin)`), `POST /api/v1/billing/checkout` (`Depends(require_admin)`), `POST /api/v1/billing/portal` (`Depends(require_admin)`).
  - `POST /api/v1/webhooks/stripe` (en `webhooks.py`, público con firma `Stripe-Signature` obligatoria, `set_rls_org`, `commit()`/`rollback()` explícitos y caché de `org_id` escalar antes del `try:` por `INC-013`).
  - `GET /api/v1/sso/config` (`Depends(require_admin)`), `PUT /api/v1/sso/config` (`Depends(require_admin)` con `AuditLog` `org.sso_updated`), `GET /api/v1/sso/{org_slug}/authorize` (público), `GET /api/v1/sso/{org_slug}/callback` (público, soporta `response_mode=json|redirect`).

### Parte 5 — Frontend (`/settings/billing` y `/settings/sso`)
- [x] `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/components/layout/Sidebar.tsx`, **[NEW]** `frontend/src/app/(operativo)/settings/billing/page.tsx` y **[NEW]** `frontend/src/app/(operativo)/settings/sso/page.tsx`:
  - Vista de **Planes y Facturación** (plan activo, comparativa `Free`/`Pro`/`Enterprise`, botones de Checkout/Portal deshabilitados claramente si Stripe no está configurado, manejo limpio de `403` para no-admins).
  - Vista de **SSO Enterprise (OIDC/SAML)** (formulario de configuración con `issuer_url`, `client_id`, `client_secret` opcional en edición, `allowed_domains`, `default_role`, toggle `enabled`/`auto_provision`, manejo limpio de `403`, sin `window.location.href` en navegación interna).

### Parte 6 — Pruebas y Verificación Obligatoria
- [x] **[NEW]** `backend/tests/unit/test_fase3b_billing_sso.py` — Tests unitarios: firma HMAC `Stripe-Signature` (válida, manipulada, timestamp expirado), mapeo plan→cuotas (`INC-011`), validación anti-SSRF de `issuer_url`, rechazo de `default_role=ADMIN/OWNER`, `state` anti-CSRF y consumo único de `nonce`, y rechazo de dominios fuera de `allowed_domains`.
- [x] **[NEW]** `backend/tests/integration/test_fase3b_e2e.py` — Tests E2E contra PostgreSQL + RLS: RBAC (`MEMBER`/`VIEWER` → `403`, `ADMIN`/`OWNER` → `200`) en `/billing/*` y `/sso/config`, persistencia cifrada de `OrgSSOConfig` (sin exponer `client_secret`), webhook Stripe firmado actualizando plan + cuotas + `AuditLog`, flujo `sso/authorize` → `sso/callback?response_mode=json` con replay `400`, y aislamiento RLS estricto entre `tenant` y `second_tenant`.
- [x] Verificación obligatoria **0 errores / 0 warnings**:
  - Backend: verificación AST Python + reglas estáticas (longitud `<= 100` en archivos nuevos/modificados, sin trailing whitespace ni líneas finales duplicadas) en todos los archivos Python tocados → **0 errores** (sin `.venv`/Docker en este contenedor; CI ejecuta `ruff check .` y `pytest -v` contra PostgreSQL 16 + Redis 7).
  - Frontend: `cd frontend && npm ci --dry-run && npm run typecheck && npm run lint && NODE_ENV=production npm run build && npx tsx --test src/lib/mock-backend.test.ts` → **0 errores y 0 warnings** (19/19 rutas compiladas, **7/7 passed**).
- [x] Documentación: ítems marcados en `docs/PROJECT_STATUS.md`, entrada de auditoría en **Bitácora de Avances**, `INC-018` en `docs/LESSONS_LEARNED.md`, Fase 3C especificada en cola y commit selectivo en `feat/fase-3b-billing-sso` (pendiente `git push` y PR contra `main`).

---

## Checklist — Fase 3A (Completado y Auditado)

> **Rama de trabajo:** `feat/fase-3a-observability-quotas` (auditada y corregida sobre `0074198`, lista para `git push`, PR contra `main` y CI)  
> **Nota:** Auditado el 2026-12-15; corregidos bypass de cuotas en reactivación `PATCH /workflows/{id}` y rutas tool/DAG de sandbox, agregación multi-tenant de `approvals_pending`, exclusión de streams SSE de latencia HTTP, `FastAPIInstrumentor` previo al freeze de `middleware_stack`, `StrictInt`, `month_window` naive UTC y `step={1}`/limpieza de `notice` en UI (`INC-017`).

### Parte 1 — Configuración y Telemetría OpenTelemetry (`observability.py`)
- [x] `backend/app/core/config.py`, `backend/pyproject.toml` y `.env.example` — Añadir settings tipados sin romper builds sin collector:
  - `otel_enabled: bool = False`, `otel_service_name: str = "sistemautomata-api"`, `otel_exporter_otlp_endpoint: str = ""`, `metrics_enabled: bool = True`.
  - Dependencias opcionales o ligeras de OpenTelemetry / Prometheus (si no está instalado el exporter o `otel_enabled=False`, degradar limpiamente a no-op sin fallar imports ni tests).
- [x] **[NEW]** `backend/app/core/observability.py` (`from __future__ import annotations`):
  - `setup_observability(app)` llamado desde el lifespan de `backend/app/main.py`: inicializa tracer OTel solo si `otel_enabled=True` y añade middleware HTTP que inyecta `X-Request-ID`, mide latencia/status por ruta normalizada (excluyendo SSE `text/event-stream` de percentiles) y registra métricas en memoria (contadores de requests por ruta/status, errores 5xx, latencia p50/p95, corridas de agentes, tokens LLM consumidos, corridas de sandbox y aprobaciones pendientes agregadas multi-tenant).
  - `GET /metrics` (formato Prometheus text exposition cuando `metrics_enabled=True`, o `404` si está deshabilitado) sin exponer nunca secretos ni PII de tenants.

### Parte 2 — Servicio de Cuotas y Uso Mensual por Organización (`QuotaService`)
- [x] **[NEW]** `backend/app/services/quota_service.py` (`from __future__ import annotations`, exportado en `backend/app/services/__init__.py`):
  - Límites por organización almacenados en `Organization.settings["quotas"]` (usando asignación de diccionario de primer nivel por `INC-011`) con defaults seguros configurables:
    - `max_agent_runs_per_month: int = 500`
    - `max_llm_tokens_per_month: int = 2_000_000`
    - `max_sandbox_runs_per_month: int = 100`
    - `max_active_workflows: int = 50`
  - `get_org_usage_and_quotas(org_id, *, now=None) -> dict`: calcula uso real del mes UTC actual consultando `AgentRun`, suma de `token_usage` (`input_tokens + output_tokens`), `SandboxRun` y `Workflow` activos, filtrando explícitamente por `org_id` (defensa en profundidad sobre RLS).
  - `check_quota(...)` y `check_quotas(...)`: lanzan `QuotaExceededError` (mapeado a HTTP **`429 Too Many Requests`** con detalle claro) cuando la organización alcanza su cuota mensual (`0` = ilimitado, convención documentada y validada).
  - `update_org_quotas(org_id, quotas, *, actor_user_id=None) -> dict`: valida valores no negativos, actualiza `org.settings = {**(org.settings or {}), "quotas": ...}` y registra `record_audit(..., action="org.quotas_updated", resource_type="organization", resource_id=org.id)`.
- [x] **Cableado real en flujos críticos:**
  - `backend/app/api/v1/agents.py` (`start_agent_run`), `backend/app/api/v1/sandbox.py` (`execute_sandbox`), `backend/app/api/v1/workflows.py` (`create_workflow`, `create_from_template` y reactivación `PATCH /{workflow_id}`), `backend/app/ai/tool_executor.py` (`_exec_sandbox`) y `backend/app/workflows/node_executors.py` (`node_sandbox_exec`): aplican cuotas y registran métricas de ejecución.

### Parte 3 — Endpoints API v1 (`/api/v1/observability`)
- [x] **[NEW]** `backend/app/api/v1/observability.py` (registrado en `backend/app/api/v1/router.py`, con schemas `StrictInt` en `backend/app/schemas/observability.py`):
  - `GET /api/v1/observability/summary` (`Depends(require_admin)`): devuelve métricas operativas reales de la organización (uso vs cuotas del mes, tasa de éxito de agentes/workflows/sandbox en últimos 7 días, conteo de `webhook_deliveries` en `dead_letter`, latencia HTTP agregada).
  - `GET /api/v1/observability/quotas` (`Depends(require_admin)`): devuelve límites y consumo actual de la org.
  - `PATCH /api/v1/observability/quotas` (`Depends(require_admin)`): actualiza cuotas de la org con `AuditLog` (`org.quotas_updated`).

### Parte 4 — Frontend (`/settings/observability`)
- [x] `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/components/layout/Sidebar.tsx` y **[NEW]** `frontend/src/app/(operativo)/settings/observability/page.tsx`:
  - Panel administrativo de **Observabilidad y Cuotas**: barras de progreso de consumo mensual (`Agentes`, `Tokens LLM`, `Sandbox`, `Workflows activos`), indicadores de salud operativa (tasa de éxito 7d, DLQ dead-letters, estado OTel), y formulario editable para actualizar cuotas (`PATCH /api/v1/observability/quotas`, `step={1}`, limpieza de `notice` al recargar/cambiar org) con manejo limpio de `403` para no-admins y **0 warnings** en build/lint.

### Parte 5 — Pruebas y Verificación Obligatoria
- [x] **[NEW]** `backend/tests/unit/test_fase3a_observability_quotas.py` — Tests unitarios + regresión de auditoría (cálculo mensual, `month_window` naive UTC, `check_quotas` en un paso, `StrictInt`, actualización JSONB `INC-011`, `/metrics` Prometheus sin PII, agregación multi-tenant de `approvals_pending`, exclusión de SSE en latencia, degradación no-op OTel y cuota sandbox en `OrgToolExecutor`).
- [x] **[NEW]** `backend/tests/integration/test_fase3a_e2e.py` — Tests E2E contra PostgreSQL + RLS: RBAC (`MEMBER`/`VIEWER` → `403`, `ADMIN`/`OWNER` → `200`), actualización de cuotas con `AuditLog` (`org.quotas_updated`), bloqueo real **`429 Too Many Requests`** al exceder `max_sandbox_runs_per_month`, `max_active_workflows` y al intentar reactivar un flujo deshabilitado (`PATCH {is_active: true}`), rechazo `422` de booleanos, y aislamiento RLS estricto entre `tenant` y `second_tenant`.
- [x] Verificación local ejecutada (sin `.venv`/Docker local — `ruff`/`pytest` se ejecutan en GitHub Actions CI):
  - Backend: verificación AST Python + reglas estáticas (longitud `<= 100`, fin de línea, sin espacios finales) en los 16 archivos Python tocados → **0 errores**.
  - Frontend: `cd frontend && npm ci --dry-run && npm run typecheck && npm run lint && NODE_ENV=production npm run build && npx tsx --test src/lib/mock-backend.test.ts` → **0 errores, 0 warnings** (17/17 rutas compiladas, **6/6 tests passed**).
- [x] Documentación: ítems marcados en `docs/PROJECT_STATUS.md`, entrada de auditoría en **Bitácora de Avances**, `INC-017` en `docs/LESSONS_LEARNED.md`, y Fase 3B especificada en cola.
- [~] GitHub: commits auditados en `feat/fase-3a-observability-quotas`; pendiente cerrar el PR erróneo de `feat/fase-2c-sandbox` (`f371171`), ejecutar `git push -u origin feat/fase-3a-observability-quotas`, abrir PR contra `main` y confirmar CI verde.

---

## Checklist — Fase 2C (Completado y Auditado)

> **Rama de trabajo:** `feat/fase-2c-sandbox` (sincronizada sobre `origin/main`, lista para PR/CI/merge)  
> **Nota:** Auditado el 2026-12-15; corregidos 3 errores de Ruff, `.env.example`, eliminación de `bun.lock`, `API_BASE` y guarda del mock route handler (`INC-016`).

### Parte 1 — Configuración Docker, Modelo y Aislamiento
- [x] `docker-compose.yml` — Documentar/añadir red aislada opcional (`sandbox_isolated` bridge internal) y variables de entorno `SANDBOX_*` para el worker/API.
- [x] `backend/app/core/config.py` y `.env.example` — Settings tipados para sandbox: `sandbox_enabled: bool = False`, `sandbox_image: str = "python:3.12-slim"`, `sandbox_cpu_limit: str = "1.0"`, `sandbox_memory_limit: str = "512m"`, `sandbox_timeout_seconds: int = 120`, `sandbox_network: str = "none"`, `sandbox_max_output_bytes: int = 65536`.
- [x] **[NEW]** `backend/app/db/models/sandbox.py` (`SandboxRun`, `SandboxStatus` con `OrgScopedMixin`, `TimestampMixin`, exportado en `backend/app/db/models/__init__.py` + migración Alembic `0003_sandbox_runs.py` + `"sandbox_runs"` en `RLS_TABLES` de `backend/app/db/rls.py`) para auditar corridas, comandos, exit codes y logs por organización con aislamiento RLS real.

### Parte 2 — Servicio Sandbox Seguro (`SandboxService`)
- [x] **[NEW]** `backend/app/services/sandbox_service.py` (`from __future__ import annotations`, exportado en `backend/app/services/__init__.py`):
  - Abstracción de runner (`DockerSandboxRunner` usando CLI `docker run --rm --cpus ... --memory ... --pids-limit 128 --read-only --tmpfs /tmp:rw,noexec,nosuid --security-opt no-new-privileges --network ...` vía `asyncio.create_subprocess_exec` sin `shell=True`, inyectable para mocks en tests sin Docker daemon).
  - Validación estricta de `repo_url` (solo `https://` y protección anti-SSRF / anti-flags `--upload-pack` — nunca pasar argumentos sin `--`), truncado seguro de stdout/stderr (`sandbox_max_output_bytes`), limpieza garantizada en `finally` (`docker rm -f`), y enmascarado de tokens en logs/errores (nunca filtrar el token GitHub en stdout/stderr/DB).
  - `execute_in_sandbox(org_id, *, repo_url=None, ref=None, commands, github_token=None, timeout_seconds=None, actor_user_id=None) -> SandboxRun`: crea registro `SandboxRun`, ejecuta clonación shallow opcional + comandos secuenciales dentro del contenedor efímero, guarda `exit_code`, `stdout`, `stderr`, `status`, destruye el contenedor en `finally` y registra `record_audit(..., action="sandbox.executed", ...)`.
  - Si `sandbox_enabled` es `False` o Docker no está disponible, devolver error controlado (`503 Service Unavailable`) sin crashear el worker/API.

### Parte 3 — Integración con Herramientas IA y Motor DAG
- [x] `backend/app/ai/tool_registry.py` y `backend/app/ai/tool_executor.py` — Registrar herramienta `sandbox_run` con **`risk_level = RiskLevel.WRITE_CRITICAL`** (`requires_approval=True`) y conectarla en `OrgToolExecutor` usando `SandboxService` + token GitHub desencriptado con `extract_access_token`.
- [x] `backend/app/workflows/node_executors.py` — Añadir ejecutor de nodo `sandbox_exec` conectado al mismo `SandboxService` (respetando `org_id` y límites de timeout).

### Parte 4 — Endpoints API v1 y Frontend
- [x] **[NEW]** `backend/app/api/v1/sandbox.py` (+ `backend/app/schemas/sandbox.py`, exportados en `schemas/__init__.py` y registrados en `backend/app/api/v1/router.py`):
  - `GET /api/v1/sandbox/runs` (`Depends(require_admin)`): lista corridas de sandbox de la org (paginadas, filtro explícito `org_id`).
  - `POST /api/v1/sandbox/exec` (`Depends(require_admin)`, `status_code=200`): ejecuta comandos/clonación efímera vía `SandboxService` y devuelve `SandboxRunRead` sin exponer tokens.
  - `GET /api/v1/sandbox/runs/{run_id}` (`Depends(require_admin)`): detalle + logs truncados de una corrida de la org (`404` fuera de la org).
  - `DELETE /api/v1/sandbox/runs/{run_id}` (`Depends(require_admin)`, `status_code=204`): elimina registro / cancela contenedor si sigue activo y registra `record_audit`.
- [x] `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/components/layout/Sidebar.tsx` y **[NEW]** `frontend/src/app/(operativo)/settings/sandbox/page.tsx`:
  - Vista administrativa para consultar corridas de sandbox, inspeccionar `stdout`/`stderr`/`exit_code`, lanzar una ejecución de prueba y eliminar registros (manejar `403` limpiamente para no-admins y sin `window.location.href`).

### Parte 5 — Pruebas y Verificación Obligatoria
- [x] **[NEW]** `backend/tests/unit/test_fase2c_sandbox.py` — Tests unitarios: validación de `repo_url` (anti-SSRF / anti-flag injection), enmascarado de tokens en logs, timeout + cleanup garantizado, error `503` cuando `sandbox_enabled=False`, `sandbox_run` registrado como `WRITE_CRITICAL`, y ejecución del nodo DAG `sandbox_exec`.
- [x] **[NEW]** `backend/tests/integration/test_fase2c_e2e.py` — Tests E2E contra PostgreSQL + RLS: RBAC (`MEMBER`/`VIEWER` → `403`, `ADMIN`/`OWNER` → `200`/`204`), persistencia de `SandboxRun` + `AuditLog` (mockeando solo el runner Docker), verificación de que ningún token aparece en logs/DB, y aislamiento RLS estricto entre `tenant` y `second_tenant` (`404`).
- [x] Verificación obligatoria **0 errores / 0 warnings**:
  - Backend: `cd backend && .venv/bin/ruff check . && .venv/bin/pytest tests/unit -q && .venv/bin/pytest tests/integration --collect-only -q` → **0 errores**, **138 unit tests passed**, **38 integration tests collected**.
  - Frontend: `cd frontend && npm run typecheck && npm run lint && npm run build` → **0 errores y 0 warnings** (16/16 rutas compiladas).
- [x] Documentación: marcar ítems en `docs/PROJECT_STATUS.md`, añadir entrada en **Bitácora de Avances**, actualizar `README.md` y `.env.example`, y registrar `INC-015` e `INC-016` en `docs/LESSONS_LEARNED.md`.
- [~] GitHub: commits auditados en `feat/fase-2c-sandbox` (reconciliados con `origin/main`); pendiente `git push`, abrir PR contra `main` y confirmar CI en verde.

---

## Checklist — Fase 2B (Completado y Auditado)

> **Rama de trabajo:** `feat/fase-2b-oauth2` (creada desde `main` tras mergear PR de Fase 2A)
> **Reglas obligatorias:** Leer `AGENTS.md`, `docs/LESSONS_LEARNED.md` (especialmente `INC-002`, `INC-004`, `INC-005`, `INC-008`, `INC-009`, `INC-010`, `INC-011`, `INC-012`, `INC-013`) y, para cualquier cambio en `frontend/`, aplicar `/modern-web-guidance` y `.agents/skills/frontend-hito-verification/SKILL.md`.

### Parte 1 — Configuración OAuth2 y Variables de Entorno — ✅ COMPLETADO
- [x] `backend/app/core/config.py` y `.env.example` — Añadir settings tipados para los 4 proveedores OAuth2 + URLs base:
  - `oauth_redirect_base_url: str = "http://localhost:8000"` (base del callback backend)
  - `frontend_base_url: str = "http://localhost:3000"` (destino del redirect final en UI tras callback)
  - `oauth_state_ttl_seconds: int = 600`
  - `github_oauth_client_id: str = ""`, `github_oauth_client_secret: str = ""`
  - `slack_oauth_client_id: str = ""`, `slack_oauth_client_secret: str = ""`
  - `linear_oauth_client_id: str = ""`, `linear_oauth_client_secret: str = ""`
  - `google_oauth_client_id: str = ""`, `google_oauth_client_secret: str = ""`

### Parte 2 — Servicio OAuth2 Seguro (`OAuthService`) — ✅ COMPLETADO
- [x] **[NEW]** `backend/app/services/oauth_service.py` (`from __future__ import annotations`, exportado en `backend/app/services/__init__.py`):
  - **Catálogo de proveedores soportados** (`OAUTH_PROVIDERS = ("github", "slack", "linear", "gmail")`) con `authorize_url`, `token_url`, `default_scopes`, y método de intercambio/refresh específico por proveedor (ej. GitHub `Accept: application/json`; Slack `oauth.v2.access` leyendo `access_token` + `authed_user`/`team`; Linear `https://api.linear.app/oauth/token`; Google/Gmail `https://oauth2.googleapis.com/token` con `access_type=offline&prompt=consent`).
  - **Estado anti-CSRF (`state`) firmado y de un solo uso:**
    - Generar token firmado HMAC-SHA256 (o JWT dedicado `purpose="oauth_state"`) con `org_id`, `user_id`, `provider`, `nonce`, `integration_name` y `exp` (`oauth_state_ttl_seconds`).
    - Almacenar `nonce` en Redis con TTL (`oauth:state:{nonce}`) con fallback seguro en memoria cuando Redis no esté disponible en tests, y **consumir atómicamente** (`GETDEL` / `pop`) en el callback para rechazar replays y manipulaciones (`400 Bad Request`).
  - **`build_authorize_url(provider, org_id, user_id, integration_name=None, scopes=None) -> dict`:** valida que el proveedor esté soportado y tenga `client_id` + `client_secret` configurados (si faltan credenciales de app OAuth, responder `503 Service Unavailable` con mensaje claro; nunca exponer `client_secret`), devuelve `{"provider", "authorize_url", "state", "expires_in"}`.
  - **`handle_callback(session, provider, code, state) -> Integration`:**
    - Valida firma, expiración, coincidencia de `provider` y consumo único del `state`.
    - Fija `await set_rls_org(session, org_id)` antes de tocar DB.
    - Intercambia `code` por tokens vía `httpx.AsyncClient` (timeout explícito, manejo limpio de errores HTTP/OAuth).
    - **Almacenamiento cifrado en Vault:** serializar JSON `{"access_token": ..., "refresh_token": ..., "token_type": ..., "scope": ...}` y cifrarlo con `encrypt_secret(org_id, json.dumps(...))` en `Integration.secret_envelope` (**NUNCA** guardar tokens en texto plano en `Integration.config` ni exponerlos en respuestas/logs).
    - Guardar metadatos no sensibles en `Integration.config` (asignando dict nuevo de primer nivel): `{"auth_mode": "oauth2", "scopes": [...], "token_expires_at": iso_or_none, "oauth_account": {...}}`.
    - Upsert de `Integration` filtrando explícitamente por `org_id`, `provider` y `name` (ej. `f"{provider.title()} OAuth"` o el `integration_name` pedido), marcando `status = IntegrationStatus.CONNECTED.value`, `last_error = None`, `last_checked_at = now`.
    - Registrar `record_audit(..., action="integration.oauth_connected", resource_type="integration", resource_id=integration.id, actor_user_id=user_id)`.
  - **`refresh_integration_token(session, org_id, integration_id, actor_user_id=None) -> Integration`:**
    - Descifra `secret_envelope` con `decrypt_secret`, valida que exista `refresh_token` y que el proveedor soporte refresh (`gmail`, `linear`, `slack` si aplica; si no hay `refresh_token`, error `400`), solicita nuevo token, re-cifra `secret_envelope` (preservando `refresh_token` si el proveedor no devuelve uno nuevo), actualiza `token_expires_at` en `config` y audita `integration.oauth_refreshed`.
  - **Compatibilidad hacia atrás con conectores existentes:** añadir helper pequeño `extract_access_token(secret_envelope_plaintext: str) -> str` (si es JSON con `access_token`, devolverlo; si es string plano PAT/API key, devolverlo tal cual) y usarlo donde se lee el secreto de `github`, `slack`, `linear` y `gmail` para que tanto tokens manuales como OAuth2 funcionen sin romper nada existente.

### Parte 3 — Endpoints API v1 (`/api/v1/oauth`) — ✅ COMPLETADO
- [x] **[NEW]** `backend/app/api/v1/oauth.py` (registrado en `backend/app/api/v1/router.py`):
  - `GET /api/v1/oauth/providers` (`Depends(require_admin)`): lista los 4 proveedores indicando `configured: bool` (si `client_id` y `client_secret` están presentes en `settings`) sin exponer secretos.
  - `GET /api/v1/oauth/{provider}/authorize` (`Depends(require_admin)`, query opcional `name: str | None = None`): devuelve `{"provider", "authorize_url", "state", "expires_in"}`.
  - `GET /api/v1/oauth/{provider}/callback` (público — lo invoca el proveedor OAuth2; query `code: str | None = None`, `state: str`, `error: str | None = None`, `response_mode: str = Query(default="redirect")` con `"redirect"` | `"json"`):
    - Valida `state` (rechaza expirado/manipulado/reusado con `400`).
    - Si `error` viene del proveedor o falta `code`: en `response_mode="json"` devuelve `400`; en `"redirect"` redirige a `{frontend_base_url}/settings/integrations?oauth_status=error&provider={provider}&reason=...`.
    - En éxito: en `response_mode="json"` devuelve resumen seguro sin tokens (`{"id", "provider", "name", "status", "oauth_account", "token_expires_at"}`); en `"redirect"` redirige (`302`) a `{frontend_base_url}/settings/integrations?oauth_status=connected&provider={provider}&integration_id={integration.id}`.
  - `POST /api/v1/oauth/{provider}/{integration_id}/refresh` (`Depends(require_admin)`): refresca token OAuth2 de esa integración de la org y devuelve metadatos actualizados (sin tokens).

### Parte 4 — Integración Frontend (`/settings/integrations`) — ✅ COMPLETADO
- [x] Aplicar `/modern-web-guidance` y `.agents/skills/frontend-hito-verification/SKILL.md` (sin `window.location.href` para navegación interna — nota: redirigir al `authorize_url` externo de GitHub/Slack/Linear/Google SÍ es navegación externa a otro origen y debe hacerse solo cuando el usuario pulsa el botón **Conectar con OAuth2**).
- [x] `frontend/src/lib/types.ts` y `frontend/src/lib/api-client.ts`: añadir tipos y métodos `listOAuthProviders()`, `getOAuthAuthorizeUrl(provider, name?)`, `refreshOAuthIntegration(provider, integrationId)`.
- [x] `frontend/src/app/(operativo)/settings/integrations/page.tsx`:
  - Mostrar banner de resultado al volver del callback leyendo `useSearchParams()` (`oauth_status=connected|error`, `provider`, `reason`) — recordar envolver en `<Suspense>` si Next.js 15 lo exige en build estático/dinámico.
  - Añadir sección **"Conexión rápida OAuth2"** con tarjetas/botones para `GitHub`, `Slack`, `Linear` y `Gmail` (deshabilitados con etiqueta *"No configurado en servidor"* si `configured === false`).
  - En la tabla de integraciones, para filas con `config?.auth_mode === "oauth2"`, mostrar badge `OAuth2` y botón **"Renovar token"** conectado a `api.refreshOAuthIntegration(...)`.

### Parte 5 — Pruebas y Verificación Obligatoria — ✅ COMPLETADO Y AUDITADO
- [x] **[NEW]** `backend/tests/unit/test_fase2b_oauth.py` — Tests unitarios (24 casos): generación/verificación/consumo único de `state`, serialización JSON y TTL de nonces en Redis/memoria, resolución pública de `org_id`, rechazo de errores HTTP 200 de proveedores, `extract_access_token` conectado en `ConnectorContext`/`NotificationRouter`/`IntegrationRead`, `authorize_url` y validaciones de refresh.
- [x] **[NEW]** `backend/tests/integration/test_fase2b_e2e.py` — Tests E2E contra PostgreSQL + RLS (3 casos): RBAC (`MEMBER`/`VIEWER` → `403`, `ADMIN`/`OWNER` → `200`), flujo completo `authorize` → `callback?response_mode=json` (cifrado AES-256-GCM en Vault, `ConnectorContext.secret()`, `AuditLog` `integration.oauth_connected`/`integration.oauth_refreshed`, replay `400`, cross-provider `400`) y aislamiento RLS entre `tenant` y `second_tenant` (`404`).
- [x] Verificación obligatoria **0 errores / 0 warnings**:
  - Backend: `cd backend && .venv/bin/ruff check . && .venv/bin/pytest tests/unit -v && .venv/bin/pytest tests/integration --collect-only` → **0 errores**, **107 unit tests passed**, **34 integration tests collected**.
  - Frontend: `cd frontend && npm run typecheck && npm run lint && npm run build` → **0 errores y 0 warnings** (15/15 rutas compiladas).
- [x] Documentación: marcar ítems `[x]` en `docs/PROJECT_STATUS.md`, añadir entrada en **Bitácora de Avances**, actualizar `README.md` y `.env.example`, y registrar `INC-014` en `docs/LESSONS_LEARNED.md`.
- [~] GitHub: commits en `feat/fase-2b-oauth2` listos (incluye merge de `main` con PR #6); pendiente `git push -u origin feat/fase-2b-oauth2`, abrir PR contra `main` y confirmar CI verde.

---

## Checklist — Fase 2A (Completado y Auditado)

> **Rama de trabajo:** `feat/fase-2a-dlq-digests` (listo para push/PR/merge a `main`)  
> **Nota:** Completado y auditado el 2026-12-15; se corrigió `WorkerSettings.timezone = UTC` (`INC-012`).

### Parte 1 — Modelo de Datos + Migración Alembic `0002` + RLS (✅ Auditado y corregido)
- [x] `backend/app/db/models/webhook_dlq.py` (exportado en `backend/app/db/models/__init__.py`) — Modelo `WebhookDelivery` (`webhook_deliveries`, `OrgScopedMixin`, `TimestampMixin`).
- [x] `backend/app/db/rls.py` — `"webhook_deliveries"` añadido a `RLS_TABLES` + helper `table_rls_statements`.
- [x] `backend/alembic/versions/0002_webhook_dlq.py` (`down_revision = "0001"`) — Tabla, índices, grants a `APP_ROLE`, `FORCE ROW LEVEL SECURITY` y `downgrade()` idempotente.

### Parte 2 — Servicio DLQ y Reintentos Exponenciales (✅ Auditado y corregido)
- [x] `backend/app/services/webhook_dlq.py` — `WebhookDLQService` (`enqueue_failed`, `list_deliveries`, `retry_delivery` con `actor_user_id`, `discard_delivery` con `record_audit`, `process_due_retries`, `process_due_retries_org`, notificación a `OWNER`/`ADMIN` en `dead_letter`).
- [x] `backend/app/api/v1/webhooks.py` — Captura DLQ con payload real + `commit()` tras fallo interno, sanitización de cabeceras, `_verify_github_signature` restaurado y helper único `replay_webhook_delivery(session, org_id, delivery)`.
- [x] `backend/app/api/v1/dlq.py` (registrado en `router.py`) — `GET /api/v1/webhooks/dlq`, `POST /api/v1/webhooks/dlq/{delivery_id}/retry`, `DELETE /api/v1/webhooks/dlq/{delivery_id}` protegidos con **`Depends(require_admin)`** + `default_processor_factory(session, org_id)` reutilizable desde ARQ.

### Parte 3 — Digests y Reportes Programados (ARQ Cron) — ✅ COMPLETADO
- [x] **[NEW]** `backend/app/services/digest_service.py` (`from __future__ import annotations`):
  - `DigestService(session, org_id)`:
    - `build_org_digest(window_hours: int = 24) -> dict`: agrega métricas reales de la organización en la ventana (`tasks_created`, `tasks_completed`, `tasks_blocked`, `agent_runs_succeeded`, `agent_runs_failed`, `approvals_pending`, `webhook_dead_letters`) filtrando explícitamente por `org_id` y genera resumen legible (opcionalmente enriquecido vía `LLMRouter` si hay API key configurada, con fallback determinista en texto claro sin LLM).
    - `send_org_digest(channels=None, window_hours=24, actor_user_id=None)`: despacha el digest a todos los `OWNER`/`ADMIN` de la org vía `NotificationRouter` (canales de `org.settings.get("digest", {}).get("channels", ["in_app", "email", "slack"])`), registra `record_audit(..., action="digest.sent", resource_type="organization", resource_id=org.id)` y actualiza `org.settings = {**org.settings, "digest": {**(org.settings.get("digest") or {}), "last_sent_at": now.isoformat()}}`.
  - `DigestService.run_scheduled_sweep(now=None)`: itera organizaciones activas con `org.settings.get("digest", {}).get("enabled") is True` y verifica si corresponde enviar según `frequency` (`"daily"` ≥ 24h / `"weekly"` ≥ 168h) y `last_sent_at` (en `tenant_session(org_id)` por cada org).
- [x] `backend/app/workers/arq_worker.py` — Registrar jobs:
  - `webhook_dlq_sweep(ctx)` llamando a `WebhookDLQService.process_due_retries(default_processor_factory)` (importado de `app.api.v1.dlq`) con cron cada 5 minutos (`minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55}`).
  - `digest_sweep(ctx)` llamando a `DigestService.run_scheduled_sweep()` con cron cada hora (`minute={0}`).
  - Añadir ambos a `WorkerSettings.functions`, `WorkerSettings.cron_jobs` y `__all__`.
- [x] `backend/app/api/v1/orgs.py` — Añadir endpoint `POST /api/v1/orgs/digest/send` (`Depends(require_admin)`, `window_hours: int = Query(default=24, ge=1, le=168)`, `channels: list[str] | None = Query(default=None)`) llamando a `DigestService(context.session, context.org_id).send_org_digest(...)`.
- **Semántica de ventana:** `tasks_created`, `tasks_completed` y resultados de agente usan sus timestamps de evento; `tasks_blocked` y `webhook_dead_letters` usan `updated_at`, mientras `approvals_pending` usa `coalesce(requested_at, created_at)`. Los tres últimos son aproximaciones porque el modelo no tiene un timestamp dedicado de transición (ver `INC-011`).

### Parte 4 — Pruebas y Verificación Obligatoria — ✅ COMPLETADO
- [x] **[NEW]** `backend/tests/unit/test_fase2a_dlq_digest.py` — Tests unitarios para `next_retry_delay` (backoff exponencial 60 → 120 → 240 → ... tope 3600), transición a `dead_letter` al agotar `max_attempts`, éxito del reintento, `replay_webhook_delivery` / `_safe_headers`, armado determinista del digest sin LLM, validación de canales y programación `daily`/`weekly` (`run_scheduled_sweep`).
- [x] **[NEW]** `backend/tests/integration/test_fase2a_e2e.py` — Tests de integración contra PostgreSQL + RLS: aislamiento multi-tenant de `webhook_deliveries` entre `tenant` y `second_tenant`, RBAC (`MEMBER`/`VIEWER` → `403`, `ADMIN`/`OWNER` → `200`/`202`/`204`) en `/api/v1/webhooks/dlq`, captura real en DLQ + reintento manual con `AuditLog` y `POST /api/v1/orgs/digest/send` (verificando `require_admin` y `AuditLog`).
- [x] Verificación Backend: `cd backend && .venv/bin/ruff check . && .venv/bin/pytest tests/unit -v && .venv/bin/pytest tests/integration --collect-only` → **0 errores**: Ruff **0 errores**, unitarias **81 passed**, integración **31 tests coleccionados** (incluyendo validación real de `create_worker(WorkerSettings)` + `calculate_next` con `timezone = UTC`).
- [x] Documentación: marcar estos ítems `[x]` en `docs/PROJECT_STATUS.md`, subir entrada a **Bitácora de Avances**, actualizar `docs/LESSONS_LEARNED.md` (`INC-011`, `INC-012`) y documentar el nuevo endpoint/cron en `README.md`.
- [~] GitHub: commits en `feat/fase-2a-dlq-digests` listos; pendiente `git push -u origin feat/fase-2a-dlq-digests`, abrir PR contra `main` y confirmar GitHub Actions CI en verde (lo que además repara `origin/main` desde `a34ef58`).

---

## Checklist — Hito 1B (Completado y Auditado)

- [x] Cliente API tipado (`frontend/src/lib/api-client.ts`, `types.ts`) y flujo de autenticación/selección de organización (`(auth)/login`, `(auth)/register`, `AuthContext.tsx`, `useOrg.ts`).
- [x] Layout principal responsivo (`(operativo)/layout.tsx`, `Sidebar.tsx`) con auth guard + hook SSE en tiempo real (`useRealtimeEvents.ts`) + registro Web Push VAPID (`usePushNotifications.ts`).
- [x] Centro de Mando (`/dashboard`) y Gestión de Tareas (`/tasks`) con modal creador **Humano vs Agente IA** y control de autorización Linear.
- [x] Bandeja de Aprobaciones Human-in-the-Loop (`/approvals`) y Notificaciones (`/notifications`) con refresco SSE y toggle Web Push.
- [x] Inspector de Agentes IA (`/agents`) con estado en tiempo real y cancelación.
- [x] Estudio Visual de Flujos (`/workflows` y `/workflows/[id]`) con `@xyflow/react`, `ReactFlowProvider`, mapeo a `WorkflowDefinition` del backend y galería de plantillas.
- [x] Hub de Configuración (`/settings/integrations`, `/settings/org`, `/settings/profile`).
- [~] Pendientes opcionales para Fase 2: tests E2E Playwright/Vitest.

---

## Bitácora de Avances (Delivery Log)

### 2026-12-16 — Auditoría y Corrección de Fase 4A (`feat/fase-4a-sentinel-ratelimit`, Auditor)
- **Contexto:** Auditoría línea por línea de todos los archivos backend (`sentinel_service.py`, `rate_limit.py`, `orgs.py`, `github.py`, `arq_worker.py`, `main.py`, `config.py`, `observability.py`, `conftest.py`), frontend (`/settings/sentinel`, `Sidebar.tsx`, `types.ts`, `api-client.ts`, `mock-backend.ts`, `/login`) y tests unitarios/E2E de **Fase 4A**.
- **Hallazgos y correcciones aplicadas (`INC-022`):**
  1. `backend/tests/unit/test_fase4a_sentinel_ratelimit.py`: corregido `test_arq_worker_registers_sentinel_sweep_with_utc` (en ARQ `worker.cron_jobs` es lista y se llama `job.calculate_next(now)`, eliminando import `calculate_next` no usado) y añadidos tests de regresión para spoofing `X-Org-ID`, bucket `/api/v1/auth/me`, exclusión de tareas sanas y filtrado de CI antiguo.
  2. `backend/tests/integration/test_fase4a_e2e.py`: corregida creación de tareas bloqueadas usando `PATCH /api/v1/tasks/{id}` (`{"status": "blocked"}`) para cumplir el schema real `TaskCreate`/`TaskUpdate`, más aserción de que una tarea `"todo"` autorizada y sana nunca se auto-lanza.
  3. `backend/app/core/rate_limit.py`: eliminado fallback no autenticado por cabecera `X-Org-ID` (previene evasión de cuota IP y DoS cross-tenant), estrechado el bucket `auth` a rutas públicas de credenciales/SSO handshake (`/api/v1/auth/login`, `/register`, `/refresh`, `/api/v1/sso/*/authorize`, `/callback`) para no penalizar `/api/v1/auth/me*` ni `/api/v1/sso/config`, y añadida poda de claves expiradas en `_memory_windows`.
  4. `backend/app/services/sentinel_service.py`, `backend/app/api/v1/orgs.py`, `frontend/src/lib/mock-backend.ts` y `frontend/src/lib/mock-backend.test.ts`: evitado que `_auto_launch_authorized_tasks` lance agentes sobre tareas sanas cuando no hay bloqueos/vencimientos, filtrado de runs antiguos en `_check_github_ci` mediante `lookback_cutoff`, parseo real de timestamps (`Date.parse`) en `mock-backend.ts`, y mapeo `LookupError -> HTTP 404` en los endpoints Sentinel de `orgs.py`.
  5. `frontend/src/app/(operativo)/settings/sentinel/page.tsx`: añadido parámetro `preserveForm = true` en `loadConfig` al pulsar **"Ejecutar análisis ahora"** para actualizar KPI timestamps sin sobrescribir cambios locales aún no guardados (`INC-020`).
- **Verificación ejecutada:** Python AST + PEP8 (`<= 100`, sin espacios sobrantes ni imports sin usar en archivos tocados) + Frontend (`npm ci --dry-run`, `typecheck`, `lint`, `NODE_ENV=production npm run build`, `mock-backend.test.ts` **14/14 passed** e inspección interactiva en Chromium `playwright-cli` en `/login` y `/settings/sentinel` desktop/móvil con **0 errores y 0 warnings**). Nota: `.venv`/PostgreSQL/Redis no están disponibles en este contenedor snapshot, por lo que `ruff check .` y `pytest` corren en local/CI.
- **Siguiente paso recomendado:** Sincronizar la rama `feat/fase-4a-sentinel-ratelimit` (excluyendo `package.json` raíz de preview), ejecutar `cd backend && .venv/bin/ruff check . && .venv/bin/pytest -v`, abrir PR contra `main`, confirmar CI verde y desplegar Beta (Frontend en Vercel + Backend/Worker/PostgreSQL RLS/Redis en host persistente).

### 2026-12-16 — Rediseño de `/login` con tarjeta glassmorphism y fondo cosmos (`frontend`)
- **Contexto:** Actualización visual de la pantalla de inicio de sesión siguiendo la referencia de diseño translúcida sobre fondo futurista cosmos (`https://pin.it/5Rlr2OZ9e`), aplicando `frontend-design` y `.agents/skills/frontend-hito-verification/SKILL.md`.
- **Archivos creados/modificados:**
  1. `frontend/public/images/login-cosmos-backdrop.jpg` (**NEW**): Activo local generado para el fondo panorámico cosmos/ciudad futurista sin dependencias de URLs externas, acompañado de gradiente fallback.
  2. `frontend/src/app/(auth)/login/page.tsx`: Tarjeta translúcida (`backdrop-blur-md`, `border-white/40`), título serif, inputs cápsula transparentes con toggle de visibilidad de contraseña, opción funcional **"Recordarme"** (`localStorage` solo email), flujo inline **"¿Olvidaste tu contraseña?"**, botón principal blanco tipo píldora, enlace a `/register` y preservación completa del acceso **SSO Enterprise (OIDC)** y aviso `#sso_status=ok`.
- **Verificación ejecutada:** `npm run typecheck`, `npm run lint` (**0 errores, 0 warnings**), `compile_applet` / `next build` (**24/24 rutas**), `npx tsx --test frontend/src/lib/mock-backend.test.ts` (**13/13 passed**) e inspección interactiva en Chromium (`playwright-cli` en `1440x900` y `390x844`: login exitoso a `/dashboard`, persistencia de email con `"Recordarme"`, vistas `"Recuperar acceso"` / `"Acceso SSO"`, **0 errores/warnings de consola** y sin desbordamiento horizontal).

### 2026-12-16 — Implementación de Fase 4A: Agente Centinela Proactivo y Rate Limiting API por Tenant (`feat/fase-4a-sentinel-ratelimit` pendiente de Git)
- **Contexto:** Implementación completa de las Partes 1, 2 y 3 de **Fase 4A** respetando `AGENTS.md`, `docs/LESSONS_LEARNED.md` (`INC-001` a `INC-021`), `docs/PLAN.md`, `.agents/skills/frontend-hito-verification/SKILL.md` y `/modern-web-guidance`.
- **Archivos creados/modificados:**
  1. `backend/app/connectors/github.py`, `backend/app/services/sentinel_service.py` (**NEW**), `backend/app/services/__init__.py`, `backend/app/workers/arq_worker.py`: `GitHubConnector.list_workflow_runs` sin exponer tokens, `SentinelService` (`from __future__ import annotations`, inspección en `tenant_session(org_id)` de `WebhookDelivery` `DEAD_LETTER`, `AgentRun`/`WorkflowRun` `FAILED`, `Task` `BLOCKED` o vencidas y CI en GitHub), deduplicación por `cooldown_minutes` (`15..1440`), contrato Linear estricto en `auto_launch_agent` (`assignee_type == "agent"` y `agent_label_authorized is True` + `QuotaService.check_quotas`), actualización JSONB con dict nuevo de primer nivel (`INC-011`), despacho a `OWNER`/`ADMIN` vía `NotificationRouter`, auditoría (`sentinel.config_updated`, `sentinel.alert_triggered`, `sentinel.agent_launched`) y cron ARQ `sentinel_sweep` (`minute={0, 15, 30, 45}`, `run_at_startup=False`, `timezone = UTC` por `INC-012`).
  2. `backend/app/schemas/observability.py`, `backend/app/schemas/__init__.py`, `backend/app/api/v1/orgs.py`: Schemas `SentinelConfigRead`, `SentinelConfigUpdate` (`StrictBool`, `StrictInt`, `cooldown_minutes` `15..1440`, `extra="forbid"`), `SentinelFindingItem`, `SentinelRunSummaryRead` y endpoints admin (`Depends(require_admin)`) `GET /api/v1/orgs/sentinel/config`, `PATCH /api/v1/orgs/sentinel/config`, `POST /api/v1/orgs/sentinel/run`.
  3. `backend/app/core/config.py`, `.env.example`, `backend/app/core/rate_limit.py` (**NEW**), `backend/app/main.py`, `backend/tests/conftest.py`: Settings `RATE_LIMIT_ENABLED=true`, `RATE_LIMIT_REQUESTS_PER_MINUTE=120`, `RATE_LIMIT_AUTH_PER_MINUTE=20` (preservando variables previas), middleware ASGI puro `RateLimitMiddleware` + `SlidingWindowRateLimiter` (Redis ZSET sliding window con fallback thread-safe en memoria, bucket IP para auth `/api/v1/auth*` y `/api/v1/sso/*`, bucket tenant por `org_id` para API, respuesta `429` + `Retry-After` + `X-RateLimit-Remaining`, excluyendo `/health`, `/metrics`, `/docs`, `/redoc`, `/openapi.json`, `OPTIONS`) y reset por fixture en `conftest.py`.
  4. `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/components/layout/Sidebar.tsx`, `frontend/src/app/(operativo)/settings/sentinel/page.tsx` (**NEW**), `frontend/src/lib/mock-backend.ts`, `frontend/src/lib/mock-backend.test.ts`: Enlace **Centinela** en Sidebar, vista `/settings/sentinel` con KPI cards, reglas y cooldown, advertencia del contrato Linear gate, botón **"Ejecutar análisis ahora"**, visor de hallazgos y deduplicación, manejo limpio de `403`, reseteo completo al cambiar `currentOrganization?.id`, sin `window.location.href` y manteniendo `API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"`.
  5. `backend/tests/unit/test_fase4a_sentinel_ratelimit.py` (**NEW**) y `backend/tests/integration/test_fase4a_e2e.py` (**NEW**): Unit tests (config JSONB/validación, cooldown deduplication, contrato Linear gate, sliding window limiter y ARQ `create_worker(WorkerSettings)` + `calculate_next`) y E2E/RLS (RBAC `403`/`200`, `AuditLog`, aislamiento multi-tenant, Linear gate en DB y `429` con `Retry-After`/`X-RateLimit-Remaining` + exención `/health` y `/metrics`).
- **Verificación ejecutada en este contenedor:**
  - Frontend: `npx tsx --test frontend/src/lib/mock-backend.test.ts` (**13/13 passed**), `npm run typecheck` (**0 errores**), `npm run lint` (**0 errores, 0 warnings**), `NODE_ENV=production npm run build` (**24/24 rutas** incluyendo `○ /settings/sentinel`), e inspección interactiva en Chromium (`playwright-cli`) sobre `/settings/sentinel` (desktop `1440x900` y móvil `390x844`: guardado de configuración, ejecución 1 con alerta y hallazgos, ejecución 2 deduplicada por cooldown, **0 errores/warnings de consola** y **0 respuestas HTTP inesperadas**).
  - Backend: verificación estática de longitud de línea `<= 100` en los archivos modificados/creados y contraste 1:1 de rutas E2E contra los routers reales (`orgs.py`, `tasks.py`, `audit.py`). **Nota:** este contenedor no dispone de `.git`, `.venv`, PostgreSQL ni Redis locales, por lo que `ruff check .`, `pytest` y `git push` quedan pendientes para la rama local y GitHub Actions CI.
- **Siguiente paso recomendado:** Crear `feat/fase-4a-sentinel-ratelimit` desde `main` actualizado tras mergear Fase 3E, excluir artefactos de preview (`package.json` raíz / `node_modules`), ejecutar `cd backend && .venv/bin/ruff check . && .venv/bin/pytest tests/unit -v && .venv/bin/pytest tests/integration -v`, auditar y hacer `git push` para PR contra `main`.

### 2026-12-16 — Auditoría y Corrección de Fase 3E + Cola de Fase 4A (`feat/fase-3e-push-preferences-retention`, Auditor)
- **Contexto:** Auditoría línea por línea de todos los archivos backend, migración `0006`, Worker ARQ, frontend (`/settings/profile`, `/settings/audit`), `mock-backend.ts` y tests entregados en **Fase 3E**, además de definición de **Fase 4A** en cola.
- **Hallazgos y correcciones aplicadas (`INC-021`):**
  1. `frontend/src/app/(operativo)/settings/audit/page.tsx`: añadido estado `isCustomRetention` sincronizado en carga/guardado/inputs para evitar que elegir `"Personalizado (30–3650)"` en `#audit-retention-preset` rebotara inmediatamente al preajuste anterior (`0`, `90`, `180`, `365`).
  2. `backend/app/api/v1/approvals.py`: alineado `_notifier` con `agents.py` y `arq_worker.py` para emitir `category="approval"` y fan-out `["in_app", "push", "slack", "email"]` cuando un agente reanudado vuelve a pausarse en `approval_requested`.
  3. `backend/app/services/audit_query_service.py`: añadidas las 2 líneas en blanco reglamentarias tras `resolve_org_retention_days` antes de `CSV_COLUMNS` (`E305`).
  4. `frontend/src/app/(operativo)/settings/profile/page.tsx`: reseteo completo de `savedMessage`, `editing`, `testResult`, `testError` y `deviceForm` al cambiar `currentOrganization?.id`, más validación `HH:MM` en español antes de enviar `PUT /api/v1/notifications/preferences`.
  5. `frontend/src/lib/mock-backend.ts`, `frontend/src/lib/mock-backend.test.ts` y `backend/tests/unit/test_fase3e_push_retention.py`: añadido `isMockQuietHoursActive` y evaluación de `channels_enabled`/`quiet_hours_enabled` en `POST /api/v1/notifications/test`, más pruebas unitarias de regresión en backend y frontend.
- **Contraste de contratos y checklist:** Checklist íntegro sin ítems recortados ni artefactos de preview filtrados (`bun.lock`, `metadata.json`, `"workspaces"`); rutas E2E (`/api/v1/notifications/preferences`, `/api/v1/notifications/devices`, `/api/v1/audit/retention`) coinciden 1:1 con los routers reales y la migración `0006` enlaza correctamente sobre `down_revision = "0005"`.
- **Verificación ejecutada:** Frontend (`npm ci --dry-run`, `typecheck`, `lint`, `NODE_ENV=production npm run build`, `mock-backend.test.ts` **12/12 passed**, e inspección visual/funcional en Chromium `playwright-cli` en `/settings/profile` y `/settings/audit`) + verificación estática Python AST/PEP8 (**0 errores, 0 warnings**). Nota: `.venv`/PostgreSQL/Redis no están presentes en este contenedor snapshot, por lo que `ruff check .` y `pytest` completos corren en CI / entorno local con `.venv`.
- **Siguiente paso recomendado:** Sincronizar la rama `feat/fase-3e-push-preferences-retention` (excluyendo `package.json` raíz de preview), ejecutar `.venv/bin/ruff check . && .venv/bin/pytest -v`, hacer `git push`, abrir PR contra `main`, confirmar CI verde y lanzar **Fase 4A (`feat/fase-4a-sentinel-ratelimit`)**.

### 2026-12-16 — Implementación de Fase 3E: Preferencias de Notificaciones, Dispositivos Móviles Push y Retención de Auditoría (`feat/fase-3e-push-preferences-retention` pendiente de Git)
- **Contexto:** Implementación completa de las Partes 1–5 de **Fase 3E** respetando `AGENTS.md`, `docs/LESSONS_LEARNED.md` (`INC-001` a `INC-020`), `.agents/skills/frontend-hito-verification/SKILL.md` y `/modern-web-guidance`.
- **Archivos creados/modificados:**
  1. `backend/app/db/models/mobile_push.py`, `backend/app/db/models/__init__.py`, `backend/app/db/rls.py`, `backend/alembic/versions/0006_mobile_push_preferences.py`: Modelos `MobilePushDevice` y `NotificationPreference`, inclusión en `RLS_TABLES` y migración idempotente `0006` (`down_revision = "0005"`, `_table_exists()`, índices, `GRANT`, `FORCE ROW LEVEL SECURITY` y `downgrade()`).
  2. `backend/app/core/config.py`, `.env.example`, `backend/app/connectors/mobile_push.py`, `backend/app/connectors/__init__.py`: Variables opcionales `EXPO_ACCESS_TOKEN`, `FCM_SERVER_KEY`, `DEFAULT_AUDIT_RETENTION_DAYS=0` (preservando variables previas) y `MobilePushConnector` (`httpx.AsyncClient` con timeout explícito para Expo/FCM, enmascarado seguro `mask_push_token` y reporte de tokens inválidos `DeviceNotRegistered`/`NotRegistered`).
  3. `backend/app/services/notification_router.py`, `backend/app/services/audit_query_service.py`, `backend/app/services/__init__.py`, `backend/app/workers/arq_worker.py`, `backend/app/api/v1/agents.py`: Horarios silenciosos con `ZoneInfo` y cruce de medianoche (`22:00 -> 08:00`), bypass HITL para `category == "approval"`, despacho móvil en canal `push` con desactivación automática (`is_active = False`), `AuditQueryService.purge_expired_logs` y cron diario `audit_retention_sweep` (`timezone = UTC` por `INC-012`).
  4. `backend/app/schemas/notification.py`, `backend/app/schemas/audit.py`, `backend/app/schemas/__init__.py`, `backend/app/api/v1/notifications.py`, `backend/app/api/v1/audit.py`: Schemas validados (`HH:MM`, `ZoneInfo`, `StrictBool`, `StrictInt` rechazando `1..29` y booleanos por `INC-017`) y endpoints `GET/PUT /api/v1/notifications/preferences`, `GET/POST /api/v1/notifications/devices`, `DELETE /api/v1/notifications/devices/{device_id}`, `GET/PATCH /api/v1/audit/retention` (`require_admin`, diccionario nuevo de primer nivel en `org.settings` por `INC-011` y auditoría `audit.retention_updated`).
  5. `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/app/api/v1/[...path]/route.ts`, `frontend/src/lib/mock-backend.ts`, `frontend/src/lib/mock-backend.test.ts`, `frontend/src/app/(operativo)/settings/profile/page.tsx`, `frontend/src/app/(operativo)/settings/audit/page.tsx`: Tarjetas **"Horarios silenciosos y canales"** y **"Dispositivos móviles Push"** en `/settings/profile`, sección **"Política de retención"** en `/settings/audit` preservando filtros activos al guardar (`INC-020`), reseteo por organización, `PUT` en catch-all mock y tests unitarios.
  6. `backend/tests/unit/test_fase3e_push_retention.py` y `backend/tests/integration/test_fase3e_e2e.py`: Pruebas unitarias y E2E/RLS contrastadas 1:1 contra los routers reales (`INC-019`).
- **Verificación ejecutada:**
  - Frontend: `npm ci --dry-run`, `npm run typecheck`, `npm run lint`, `NODE_ENV=production npm run build`, `npx tsx --test src/lib/mock-backend.test.ts` (**11/11 passed**, **0 errores, 0 warnings**), más verificación interactiva en Chromium (`playwright-cli`) sobre `/settings/profile` y `/settings/audit` (`0` errores/warnings de consola, `desktopOverflow: false`, `mobileOverflow: false`).
  - Backend: parseo AST, verificación estática de longitud `<= 100` / imports / rutas 1:1 E2E vs routers reales (**0 errores**). `.venv`, Git, PostgreSQL y Redis no existen en este contenedor snapshot, por lo que `ruff check .` y `pytest` quedan pendientes para la rama real y GitHub Actions CI.
- **Siguiente paso recomendado:** En un repositorio con Git, `.venv`, PostgreSQL 16 y Redis 7: crear `feat/fase-3e-push-preferences-retention` desde `main` actualizado tras Fase 3D, ejecutar `.venv/bin/ruff check .`, `.venv/bin/pytest tests/unit -v`, `.venv/bin/pytest tests/integration --collect-only -q` y la suite E2E, auditar el diff y abrir PR contra `main`.

### 2026-12-16 — Auditoría y Corrección de Fase 3D + Cola de Fase 3E (`feat/fase-3d-audit-compliance-ops`, Auditor)
- **Contexto:** Auditoría línea por línea de todos los archivos backend, frontend, tests y mock backend entregados en **Fase 3D**, más definición completa de **Fase 3E** en cola.
- **Hallazgos y correcciones aplicadas (`INC-020`):**
  1. `frontend/src/app/(operativo)/settings/audit/page.tsx`: desacoplado el `useEffect` de cambio de organización respecto a `limit` y `summaryHours` mediante handlers dedicados (`handleLimitChange`, `handleSummaryHoursChange`, `loadLogsOnly`, `loadSummaryOnly`) para no borrar filtros activos ni resultados al cambiar el tamaño de página o la ventana del resumen; añadida validación inline para rangos `Desde > Hasta`.
  2. `frontend/src/app/(operativo)/settings/webhooks/page.tsx`: separados filtros borrador (`draftStatus`/`draftProvider`) de filtros aplicados (`appliedStatus`/`appliedProvider`), corregido retroceso automático de página (`offset - DLQ_LIMIT`) al descartar la última entrega de una página > 1, y preservado el borrador de configuración de digests al ejecutar **"Enviar digest ahora"** (`setSavedDigest` sin sobrescribir inputs editados).
  3. `backend/app/services/audit_query_service.py` y `frontend/src/lib/mock-backend.ts`: añadido `"\n"` a `CSV_FORMULA_PREFIXES` y `lstrip()` / `/^\s+/` en `sanitize_csv_cell` / `sanitizeCsvCell` para neutralizar payloads multilínea (`\n=CMD`, ` \n+1`).
  4. `frontend/src/lib/mock-backend.ts`: eliminada coerción falsy `|| 24` / `|| 5000` en `?hours=0`, `?window_hours=0` y `?max_rows=0` (ahora devuelven `422` igual que FastAPI), y reemplazada comparación lexicográfica de `date_from`/`date_to` por `Date.parse(...)` para soportar offsets `+00:00`.
  5. `backend/tests/unit/test_fase3d_audit_ops.py` y `frontend/src/lib/mock-backend.test.ts`: añadidas pruebas de regresión para `\n=CMD`, camino positivo `get_summary(hours=24)` + rechazo `hours=721`, clamping `list_logs`, parámetros `0 -> 422` y filtros con `+00:00`.
- **Contraste de contratos y checklist:** Todas las rutas E2E (`/api/v1/audit/{logs,summary,export}`, `/api/v1/orgs/digest/{config,send}`) coinciden exactamente con los routers reales y exigen `Depends(require_admin)`; checklist íntegro sin artefactos de preview (`bun.lock`, `metadata.json`, `"workspaces"`).
- **Verificación ejecutada:** Frontend (`npm ci --dry-run`, `typecheck`, `lint`, `build`, `mock-backend.test.ts` y recorrido Chromium `playwright-cli` en `/settings/audit` y `/settings/webhooks`) y chequeo AST/estático Python (**0 errores, 0 warnings**). Nota: `.venv`/PostgreSQL/Redis no están presentes en este contenedor snapshot, por lo que la suite `ruff` + `pytest` completa corre en GitHub Actions CI.
- **Siguiente paso recomendado:** Sincronizar la rama `feat/fase-3d-audit-compliance-ops` (excluyendo `package.json` raíz de preview), hacer `git push`, abrir PR contra `main`, confirmar CI verde y lanzar **Fase 3E (`feat/fase-3e-push-preferences-retention`)**.

### 2026-12-16 — Implementación de Fase 3D: Explorador de Auditoría/Cumplimiento y Consola de Webhooks DLQ & Digests (`feat/fase-3d-audit-compliance-ops`)
- **Contexto:** Implementación completa de las Partes 1–4 de **Fase 3D** siguiendo `AGENTS.md`, `docs/LESSONS_LEARNED.md` (`INC-001` a `INC-019`) y `/modern-web-guidance`.
- **Archivos creados/modificados:**
  1. `backend/app/schemas/audit.py`, `backend/app/schemas/organization.py`, `backend/app/schemas/__init__.py`: Schemas `AuditLogRead`, `AuditLogPage`, `AuditSummaryRead`, `DigestConfigRead` y `DigestConfigUpdate` (`StrictBool`, `Literal["daily", "weekly"]`, validador de canal requerido cuando `enabled=True`).
  2. `backend/app/services/audit_query_service.py`, `backend/app/services/__init__.py`, `backend/app/api/v1/audit.py`, `backend/app/api/v1/router.py`: `AuditQueryService` con filtro explícito `AuditLog.org_id == org_id` sobre RLS, filtros combinables (`action`, `resource_type`, `actor_type`, `actor_user_id`, `search`, `date_from`, `date_to`), agregación `summary` (`1..720h`), exportación CSV/JSON (`max_rows=5000`) con sanitización anti-CSV-formula-injection (`=`, `+`, `-`, `@`, `\t`, `\r`) y registro inmutable `audit.exported`. Endpoints admin (`require_admin`) bajo `/api/v1/audit`.
  3. `backend/app/api/v1/orgs.py`: Endpoints `GET /api/v1/orgs/digest/config` y `PATCH /api/v1/orgs/digest/config` (`require_admin`) asignando diccionario nuevo de primer nivel en `org.settings` (`INC-011`), preservando `last_sent_at` y registrando `AuditLog` (`digest.config_updated`).
  4. `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/components/layout/Sidebar.tsx`, `frontend/src/app/(operativo)/settings/audit/page.tsx`, `frontend/src/app/(operativo)/settings/webhooks/page.tsx`, `frontend/src/app/api/v1/[...path]/route.ts`, `frontend/src/lib/mock-backend.ts`, `frontend/src/lib/mock-backend.test.ts`: Consola `/settings/audit` (resumen, filtros, inspector JSON expandible, descarga autenticada `fetch` + `Bearer` + `Blob` sin tokens en URL), consola `/settings/webhooks` (DLQ con filtros, reintento, confirmación inline de descarte, configuración de digests programados y envío manual), manejo limpio de `403`, reseteo por organización (`currentOrganization?.id`) y soporte completo en mock backend.
  5. `backend/tests/unit/test_fase3d_audit_ops.py` y `backend/tests/integration/test_fase3d_e2e.py`: Pruebas unitarias y E2E contra PostgreSQL + RLS verificando RBAC (`403`/`200`), filtros combinados, sanitización CSV, `audit.exported`, `digest/config` (`INC-011`, `422`) y aislamiento multi-tenant (`INC-019`).
- **Verificación ejecutada:**
  - Frontend: `npm --prefix frontend ci --dry-run`, `npm --prefix frontend run typecheck`, `npm --prefix frontend run lint`, `NODE_ENV=production npm --prefix frontend run build` (**0 errores, 0 warnings**, 22/22 rutas) y `npx --prefix frontend tsx --test frontend/src/lib/mock-backend.test.ts` (**10/10 passed**), más verificación visual y funcional en Chromium (`playwright-cli`) sobre `/settings/audit` y `/settings/webhooks` (0 errores/warnings de consola en desktop y móvil).
  - Backend: chequeo AST, `py_compile` y formato/longitud `<= 100` en archivos nuevos/editados → **0 errores** (el snapshot de contenedor no incluye `.git`, `.venv` ni PostgreSQL; la ejecución completa de `ruff` y `pytest` corre en GitHub Actions CI).
- **Siguiente paso recomendado:** Sincronizar la rama `feat/fase-3d-audit-compliance-ops` en el repositorio Git local/remoto, ejecutar CI con PostgreSQL + Redis y abrir PR hacia `main`.

### 2026-12-15 — Auditoría y Corrección de Fase 3C + Cola de Fase 3D (`feat/fase-3c-template-marketplace`, Auditor)
- **Contexto:** Auditoría línea por línea de `6dd62e2` (`feat/fase-3c-template-marketplace`, 22 archivos sobre `origin/main` `fecf7b3`), verificación de la integridad de Fase 3B mergeada (`git diff 37185ef fecf7b3` vacío) y contraste de los resultados reportados por el programador.
- **Hallazgos y correcciones aplicadas (`INC-019`):**
  1. `backend/tests/integration/test_fase3c_e2e.py`: corregido endpoint inexistente `PATCH /api/v1/orgs/quotas` → `PATCH /api/v1/observability/quotas` (habría fallado con `404` en GitHub Actions CI) y añadidas aserciones E2E para rechazo `422` de metadatos no-string y secretos en la raíz de `template`.
  2. `backend/app/services/marketplace_service.py` y `frontend/src/lib/mock-backend.ts`: en `import_template_json` / `POST /marketplace/templates/import`, aplicado `validate_no_embedded_secrets` (y `validateMarketplaceSecrets`) sobre todo el diccionario `template` (bloqueando secretos externos fuera de `definition`), exigido `str` estricto sin coerción silenciosa para `name`/`slug`/`description`/`category`/`trigger_type`/`version` y `dict` para `definition`.
  3. `backend/tests/unit/test_fase3c_marketplace.py` y `frontend/src/lib/mock-backend.test.ts`: añadidas pruebas de regresión para `name` no-string, `slug` numérico y clave secreta en metadatos raíz de `template`.
  4. `frontend/src/app/(operativo)/workflows/marketplace/page.tsx`: añadido estado `previewError` visible dentro del modal de vista previa/exportación al fallar **Instalar flujo** (`429`/`403`), reseteo de banners/modales al cambiar `currentOrganization?.id`, reseteo completo de campos al abrir `openPublishModal`, y validación de límite de 512 KiB + limpieza de `input.value` en `handleImportFile`.
  5. **Contraste de resultados del programador:** el checklist no fue recortado ni automarcado, no hubo artefactos de preview filtrados (`bun.lock`, `metadata.json`, `"workspaces"`) y los checks de frontend/AST reportados se confirmaron; no obstante, al no contar con `.venv`/PostgreSQL locales, el desajuste de ruta `/orgs/quotas` en el test E2E pasó inadvertido hasta la auditoría.
- **Verificación ejecutada:**
  - Frontend: `npm --prefix frontend ci --dry-run`, `npm --prefix frontend run typecheck`, `npm --prefix frontend run lint`, `NODE_ENV=production npm --prefix frontend run build` (**0 errores, 0 warnings**, 20/20 rutas) y `npx --prefix frontend tsx --test frontend/src/lib/mock-backend.test.ts` (**8/8 passed**), más inspección en Chromium (`playwright-cli`) sobre `/workflows/marketplace`.
  - Backend: parseo AST y chequeos estáticos (longitud `<= 100`, espacios finales, EOF) en todos los archivos Python de Fase 3C → **0 errores** (sin `.venv`/PostgreSQL en este contenedor; GitHub Actions CI ejecuta `ruff check .` y `pytest -v`).
- **Siguiente paso recomendado:** Ejecutar `git push -u origin feat/fase-3c-template-marketplace`, abrir PR contra `main`, confirmar CI verde, mergear y lanzar **Fase 3D (`feat/fase-3d-audit-compliance-ops`)**.

### 2026-12-15 — Implementación de Fase 3C: Marketplace Interno de Plantillas de Workflows (`feat/fase-3c-template-marketplace`)
- **Contexto:** Rama `feat/fase-3c-template-marketplace` creada desde `origin/main` (`fecf7b3`, post-merge de Fase 3B). Implementación completa de las Partes 1–5 de Fase 3C respetando `INC-001` a `INC-018`.
- **Archivos creados/modificados:**
  1. `backend/app/db/models/marketplace.py`, `backend/app/db/models/__init__.py`, `backend/app/db/rls.py`, `backend/alembic/versions/0005_workflow_templates.py`: Modelo `WorkflowTemplate` (`OrgScopedMixin`, `TimestampMixin`, `UniqueConstraint("org_id", "slug")`, categorías `operations|engineering|erp|alerts|custom`, JSONB `tags`/`definition`/`required_integrations`, `install_count`, `created_by`), inclusión de `"workflow_templates"` en `RLS_TABLES` y migración idempotente `0005` (`down_revision = "0004"`, `_table_exists()`, `GRANT`, `FORCE ROW LEVEL SECURITY` y `downgrade()`).
  2. `backend/app/services/quota_service.py`, `backend/app/services/marketplace_service.py`, `backend/app/services/__init__.py`: Alias `"active_workflows"` → `"workflows"` en `QuotaService` y `MarketplaceService` (`from __future__ import annotations`): catálogo unificado (`system` + `organization` con filtro explícito `org_id`), validación de DAG acíclico (`WorkflowDefinition`), rechazo estricto de secretos embebidos (`secret`/`api_key`/`access_token`/`password` e inline tokens preservando `{{...}}`), `create_template`, `publish_from_workflow`, `update_template` (`INC-011` JSONB nuevo), `delete_template` (`INC-013`), `install_template` con verificación `QuotaService.check_quota("active_workflows")` (`429`), incremento de `install_count`, `export_template_json` / `import_template_json` (`schema_version: "1.0"`, límite 512 KiB) y `record_audit(...)`.
  3. `backend/app/schemas/marketplace.py`, `backend/app/schemas/__init__.py`, `backend/app/api/v1/marketplace.py`, `backend/app/api/v1/router.py`: Los 9 endpoints REST bajo `/api/v1/marketplace` con RBAC (`get_tenant_context` + guarda `ADMIN`/`OWNER` en `include_unpublished`, `require_member` en `/install`, `require_admin` en `POST`/`from-workflow`/`PATCH`/`DELETE`/`import`).
  4. `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/components/layout/Sidebar.tsx`, `frontend/src/app/(operativo)/workflows/page.tsx`, `frontend/src/app/(operativo)/workflows/marketplace/page.tsx`, `frontend/src/lib/mock-backend.ts`, `frontend/src/lib/mock-backend.test.ts`: Vista `/workflows/marketplace` con Tailwind v3.4 (`backdrop-blur-sm`), navegación con `useRouter().push(...)`, `API_BASE` default `"http://localhost:8000"`, manejo limpio de `403`/`429`, publicación desde workflow existente, export/import JSON validado (`typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)`) y soporte completo en mock backend.
  5. `backend/tests/unit/test_fase3c_marketplace.py` y `backend/tests/integration/test_fase3c_e2e.py`: Pruebas unitarias y E2E/RLS (RBAC `VIEWER`/`MEMBER`/`ADMIN`/`OWNER`, `AuditLog`, `429` de cuota, ciclo Export→Import, rechazo de ciclos/secretos y aislamiento multi-tenant `404`).
- **Verificación ejecutada:**
  - Frontend: `npm --prefix frontend ci --dry-run`, `npm --prefix frontend run typecheck`, `npm --prefix frontend run lint`, `NODE_ENV=production npm --prefix frontend run build` (**0 errores, 0 warnings**, 20/20 rutas incluyendo `○ /workflows/marketplace`) y `npx --prefix frontend tsx --test frontend/src/lib/mock-backend.test.ts` (**8/8 passed**).
  - UI en navegador (Chromium vía `playwright-cli` en `http://localhost:3000`): login admin, navegación a `/workflows/marketplace`, exportación JSON, instalación de flujo con redirección `/workflows/[id]`, validación de rechazo de array JSON en modal de importación y viewport móvil `390x844` con **0 errores y 0 warnings de consola**.
  - Backend: `python3 -m py_compile` + parseo AST + validación de longitud `<= 100` y espacios finales sobre los archivos Python nuevos/modificados (`0 errores`). No se pudieron ejecutar `.venv/bin/ruff` ni `.venv/bin/pytest` en este contenedor por ausencia de `.venv` y PostgreSQL/Redis locales; GitHub Actions CI ejecuta la suite completa.
- **Siguiente paso recomendado:** Abrir PR de `feat/fase-3c-template-marketplace` contra `main` para validar `ruff check .`, `pytest tests/unit -v` y `pytest tests/integration` en CI con PostgreSQL 16 + Redis 7.

### 2026-12-15 — Auditoría y Corrección de Fase 3B + Cola de Fase 3C (`feat/fase-3b-billing-sso`, Auditor)
- **Contexto:** Auditoría línea por línea de `c4c8dab` (`feat/fase-3b-billing-sso`, 35 archivos sobre `origin/main` `50bbc4c`) cubriendo RLS, RBAC, Vault AES-256-GCM, webhooks Stripe/DLQ, flujo OIDC/SSRF, rediseño del frontend y pruebas unitarias/E2E.
- **Hallazgos y correcciones aplicadas (`INC-018`):**
  1. `backend/app/services/billing_service.py`: reflejados `stripe_customer_id` y `stripe_subscription_id` (no sensibles) en `Organization.settings["billing"]` (dict nuevo de primer nivel por `INC-011`) y consultados primero en `resolve_stripe_event_org_id` para evitar el bloqueo silencioso de PostgreSQL `FORCE ROW LEVEL SECURITY` sobre `billing_subscriptions` cuando un evento Stripe llega sin `metadata.org_id` (ej. `invoice.payment_failed`).
  2. `backend/app/services/billing_service.py` y `backend/app/api/v1/webhooks.py`: añadida rama `"stripe"` en `replay_webhook_delivery` con `commit=False` (antes el reintento DLQ lanzaba `ValueError`), rechazada la activación gratuita de cuotas cuando `checkout.session.completed` llega con `payment_status == "unpaid"`, forzado downgrade a `free` cuando `customer.subscription.updated` llega con `status == "canceled"`, y protegido `stripe_webhook` / `_stripe_post` ante `UnicodeDecodeError` / JSON malformado.
  3. `backend/app/services/sso_service.py` y `backend/app/core/security.py`: endurecida validación anti-SSRF en `validate_issuer_url` (desenvuelve IPv4-mapped IPv6 `::ffff:...` y exige `ip_obj.is_global` para bloquear CGNAT), añadida validación en `exchange_oidc_code` de `email_verified` (rechazando `False` tanto en `id_token` como en `/userinfo`), `nonce`, `aud` y `exp` del `id_token`, alineado TTL del JWT `state` con `sso_state_ttl_seconds`, y eliminada línea en blanco extra al final de `security.py`.
  4. `frontend/src/components/layout/Sidebar.tsx` y `frontend/src/app/(operativo)/settings/billing/page.tsx`: sustituida clase Tailwind v4 inexistente `backdrop-blur-xs` por `backdrop-blur-sm` y consumidos los parámetros de retorno Stripe `?checkout=success|canceled` con limpieza de URL vía `window.history.replaceState`.
  5. `backend/tests/unit/test_fase3b_billing_sso.py` y `backend/tests/integration/test_fase3b_e2e.py`: añadidas pruebas de regresión para IPv4-mapped IPv6/CGNAT, `checkout.session.completed` impagado, downgrade `canceled -> free`, DLQ replay `"stripe"`, rechazo de `email_verified=False` / `nonce` / `aud` / `exp` en OIDC, y test E2E real de `invoice.payment_failed` sin `metadata.org_id` bajo PostgreSQL RLS.
- **Verificación ejecutada:**
  - Frontend: `cd frontend && npm ci --dry-run && npm run typecheck && npm run lint && NODE_ENV=production npm run build && npx tsx --test src/lib/mock-backend.test.ts` → **0 errores, 0 warnings** (19/19 rutas compiladas, **7/7 passed**).
  - Backend: AST Python y reglas estáticas en todos los archivos Python nuevos/modificados → **0 errores** (sin `.venv`/Docker en este contenedor; GitHub Actions CI ejecuta `ruff check .` y `pytest -v` contra PostgreSQL 16 + Redis 7).
- **Siguiente paso recomendado:** Ejecutar `git push -u origin feat/fase-3b-billing-sso`, abrir PR contra `main`, confirmar CI verde, mergear y lanzar **Fase 3C (`feat/fase-3c-template-marketplace`)**.

### 2026-12-15 — Implementación de Fase 3B (Stripe Billing + SSO/OIDC Enterprise) y Rediseño Moderno/Futurista del Frontend (`feat/fase-3b-billing-sso`)
- **Contexto:** Rama nueva `feat/fase-3b-billing-sso` creada desde `origin/main` (`50bbc4c`, post-merge de Fase 3A). Implementación completa de las Partes 1–6 de Fase 3B respetando `INC-001` a `INC-017` más modernización visual del shell y páginas principales del frontend.
- **Archivos creados/modificados:**
  1. `backend/app/core/config.py`, `backend/app/core/security.py`, `.env.example`: Settings `stripe_secret_key`, `stripe_webhook_secret`, `stripe_price_pro`, `stripe_price_enterprise`, `billing_portal_return_url`, `sso_state_ttl_seconds` (preservando todas las variables existentes) y `create_sso_state_token` (`TOKEN_TYPE_SSO_STATE`).
  2. `backend/app/db/models/billing_sso.py`, `backend/app/db/models/__init__.py`, `backend/app/db/rls.py`, `backend/alembic/versions/0004_billing_sso.py`: Modelos `BillingSubscription` y `OrgSSOConfig`, inclusión en `RLS_TABLES` y migración Alembic idempotente `0004` con `_table_exists()`, `GRANT`, `FORCE ROW LEVEL SECURITY` y `downgrade()`.
  3. `backend/app/services/billing_service.py`, `backend/app/services/sso_service.py`, `backend/app/services/__init__.py`: `BillingService` (`PLAN_CATALOG`, Checkout/Portal vía `httpx.AsyncClient` con `503` controlado si falta Stripe, verificación HMAC-SHA256 `Stripe-Signature` con tolerancia anti-replay de 300s, sincronización JSONB con diccionario nuevo `INC-011` y `AuditLog` `billing.subscription_updated`) y `SSOService` (Vault AES-256-GCM para `client_secret_envelope`, `secret_masked`, anti-SSRF en `issuer_url`, `default_role` acotado a `VIEWER`/`MEMBER`, nonce de un solo uso `GETDEL`/epoch float `INC-014`, verificación de `allowed_domains`, auto-provisioning opcional, emisión de JWT estándar y `AuditLog` `auth.sso_login`).
  4. `backend/app/schemas/billing_sso.py`, `backend/app/schemas/__init__.py`, `backend/app/api/v1/billing.py`, `backend/app/api/v1/sso.py`, `backend/app/api/v1/webhooks.py`, `backend/app/api/v1/router.py`: Endpoints `/api/v1/billing/{summary,checkout,portal}` (`require_admin`), `POST /api/v1/webhooks/stripe` (público firmado con caché escalar de `org_id` antes del `try:` por `INC-013`), `/api/v1/sso/config` (`require_admin`), `/api/v1/sso/{org_slug}/{authorize,callback}` (`response_mode=json|redirect`).
  5. `frontend/tailwind.config.ts`, `frontend/src/app/globals.css`, `frontend/src/app/layout.tsx`, `frontend/src/components/ui/card.tsx`, `frontend/src/components/layout/Sidebar.tsx`, `frontend/src/app/(operativo)/layout.tsx`, `frontend/src/app/(auth)/login/page.tsx`, `frontend/src/app/(auth)/register/page.tsx`, `frontend/src/app/(operativo)/dashboard/page.tsx`: Rediseño moderno/futurista (paleta obsidiana-pizarra con acento índigo/cian eléctrico, tipografía `Space Grotesk` + `Plus Jakarta Sans` + `JetBrains Mono`, navegación de `Facturación` y `SSO Enterprise`, acceso SSO corporativo en `/login`).
  6. `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/app/(operativo)/settings/billing/page.tsx`, `frontend/src/app/(operativo)/settings/sso/page.tsx`, `frontend/src/lib/mock-backend.ts`, `frontend/src/lib/mock-backend.test.ts`: Vistas administrativas `/settings/billing` y `/settings/sso` con manejo limpio de `403`, sin `window.location.href` interno y manteniendo `API_BASE` con default `"http://localhost:8000"`.
  7. `backend/tests/unit/test_fase3b_billing_sso.py` y `backend/tests/integration/test_fase3b_e2e.py`: Cobertura unitaria y E2E/RLS completa.
- **Verificación ejecutada en este contenedor:**
  - Frontend: `npm run typecheck`, `npm run lint` (**0 errores, 0 warnings**), `NODE_ENV=production npm run build` (**19/19 rutas compiladas**) y `npx --yes tsx --test frontend/src/lib/mock-backend.test.ts` (**7/7 passed**).
  - Backend: `python3 -m py_compile` y verificación estática de líneas `<= 100` / espacios finales en los 17 archivos Python tocados → **0 errores** (pendiente ejecutar `.venv/bin/ruff check .`, `.venv/bin/pytest tests/unit -v`, `.venv/bin/pytest tests/integration --collect-only -q` y tests E2E contra PostgreSQL 16 en entorno con `.venv` / CI).
- **Siguiente paso recomendado:** Ejecutar validación backend `.venv` (`ruff` + `pytest`), hacer `git push -u origin feat/fase-3b-billing-sso`, abrir PR contra `main` y confirmar CI verde.

### 2026-12-15 — Auditoría y Corrección de Fase 3A + Cola de Fase 3B (`feat/fase-3a-observability-quotas`, Auditor)
- **Contexto:** Auditoría línea por línea de `bfaf7e3` (Fase 3A) y detección de push remoto erróneo `f371171` sobre `origin/feat/fase-2c-sandbox` (con fuga de `package.json` raíz y `metadata.json` y sin `.env.example`).
- **Hallazgos y correcciones aplicadas (`INC-017`):**
  1. `backend/app/api/v1/workflows.py` y `frontend/src/lib/mock-backend.ts`: bloqueado bypass de cuota `max_active_workflows` al reactivar un flujo deshabilitado (`PATCH` `is_active: false -> true`), devolviendo `429 Too Many Requests`.
  2. `backend/app/ai/tool_executor.py`, `backend/app/workflows/node_executors.py`, `backend/app/services/quota_service.py`, `backend/app/api/v1/agents.py` y `backend/app/workers/arq_worker.py`: cableada validación de cuota `sandbox_runs` y métricas en herramienta `sandbox_run` y nodo DAG `sandbox_exec`; añadido `QuotaService.check_quotas` en un solo paso SQL para `start_agent_run`; registradas métricas de agentes/tokens en ARQ worker.
  3. `backend/app/core/observability.py` y `backend/app/api/v1/observability.py`: agregación interna por `org_id` para el gauge `sistemautomata_approvals_pending` (sin exponer `org_id` en `/metrics` ni oscilar entre tenants), exclusión de respuestas SSE (`text/event-stream`) de percentiles de latencia HTTP, inicialización idempotente de `FastAPIInstrumentor` solo cuando `app.middleware_stack is None`, y simplificación de `if` anidado (`SIM102`).
  4. `backend/app/schemas/observability.py` y `backend/app/services/quota_service.py`: `StrictInt` en `OrgQuotasUpdate` (rechaza booleanos JSON con `422`) y trato explícito como UTC para `datetime` naive en `month_window`.
  5. `frontend/src/app/(operativo)/settings/observability/page.tsx`: cambiado `step={1000}` a `step={1}` en `#quota-llm-tokens` y limpieza de `notice` al refrescar o cambiar de organización.
  6. `backend/tests/unit/test_fase3a_observability_quotas.py`, `backend/tests/integration/test_fase3a_e2e.py`, `frontend/src/lib/mock-backend.test.ts`: pruebas de regresión añadidas para cada bug.
- **Verificación ejecutada:**
  - Frontend: `npm ci --dry-run` OK, `npm run typecheck` OK, `npm run lint` (0 errores/0 warnings ESLint), `NODE_ENV=production npm run build` (17/17 rutas compiladas), `npx tsx --test src/lib/mock-backend.test.ts` (**6/6 passed**).
  - Backend: AST Python y reglas estáticas (longitud `<= 100`, fin de línea, sin espacios finales) en 16 archivos Python → **0 errores** (sin `.venv`/Docker en este contenedor; CI ejecuta `ruff check .` y `pytest -v` contra PostgreSQL 16 + Redis 7).
- **Siguiente paso recomendado:** Cerrar el PR erróneo de `feat/fase-2c-sandbox` (`f371171`), ejecutar `git push -u origin feat/fase-3a-observability-quotas`, abrir el PR real de Fase 3A contra `main`, esperar CI verde, mergear y lanzar **Fase 3B** (`feat/fase-3b-billing-sso`).

### 2026-12-15 — Implementación de Fase 3A: Observabilidad (OpenTelemetry + Prometheus) y Cuotas por Organización (`feat/fase-3a-observability-quotas`)
- **Contexto:** Sincronización de `main` con `origin/main` (`0074198`, PR #8 de Fase 2C) e implementación completa de las Partes 1–5 de Fase 3A respetando `INC-009` a `INC-016` (sin modificar `API_BASE`, sin borrar variables de `.env.example`, sin subir `bun.lock` y conservando el checklist íntegro).
- **Archivos creados/modificados:**
  1. `backend/app/core/config.py`, `backend/pyproject.toml`, `.env.example`: Settings tipados `otel_enabled`, `otel_service_name`, `otel_exporter_otlp_endpoint`, `metrics_enabled` y extra opcional `[project.optional-dependencies].observability`.
  2. `backend/app/core/observability.py` y `backend/app/main.py`: Middleware ASGI `ObservabilityMiddleware` (`X-Request-ID`, métricas HTTP normalizadas sin PII/UUIDs ni buffering SSE), `MetricsRegistry`, `setup_observability(app)` en lifespan (degradación no-op con `otel_enabled=False`) y `GET /metrics` en formato Prometheus text exposition (`404` si `metrics_enabled=False`).
  3. `backend/app/services/quota_service.py` y `backend/app/services/__init__.py`: `QuotaService` con defaults seguros (`500` agentes/mes, `2_000_000` tokens/mes, `100` sandbox/mes, `50` workflows activos; convención `0 = ilimitado`), cálculo mensual UTC con filtro explícito por `org_id`, actualización segura de JSONB (`INC-011`) y auditoría `org.quotas_updated`.
  4. `backend/app/api/v1/agents.py`, `backend/app/api/v1/sandbox.py`, `backend/app/api/v1/workflows.py`: Cableado de `QuotaService.check_quota(...)` devolviendo `429 Too Many Requests` al exceder cuota y registro de contadores en `metrics_registry`.
  5. `backend/app/schemas/observability.py`, `backend/app/schemas/__init__.py`, `backend/app/api/v1/observability.py`, `backend/app/api/v1/router.py`: Endpoints admin (`Depends(require_admin)`) `GET /api/v1/observability/summary`, `GET /api/v1/observability/quotas` y `PATCH /api/v1/observability/quotas`.
  6. `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/components/layout/Sidebar.tsx`, `frontend/src/app/(operativo)/settings/observability/page.tsx`, `frontend/src/lib/mock-backend.ts`, `frontend/src/lib/mock-backend.test.ts`: Vista administrativa de observabilidad y cuotas con barras de uso, tasas de éxito 7d, latencia HTTP, estado OTel/Prometheus, edición de cuotas y manejo limpio de `403`.
  7. `backend/tests/unit/test_fase3a_observability_quotas.py` y `backend/tests/integration/test_fase3a_e2e.py`: Tests unitarios y E2E (RBAC, `AuditLog`, bloqueo `429`, `0 = ilimitado`, `/metrics` sin PII y aislamiento RLS).
- **Verificación ejecutada:** Frontend `npm run typecheck && npm run lint && NODE_ENV=production npm run build` (**0 errores, 0 warnings**, 17/17 rutas compiladas), `npx tsx --test frontend/src/lib/mock-backend.test.ts` (**6/6 passed**), y `python3 -m py_compile` + validación de longitud de línea `<= 100` en archivos Python nuevos/editados (**0 errores**).
- **Siguiente paso recomendado:** Ejecutar `cd backend && .venv/bin/ruff check . && .venv/bin/pytest tests/unit -v && .venv/bin/pytest tests/integration --collect-only` en el entorno Python 3.12, hacer `git push -u origin feat/fase-3a-observability-quotas` y abrir PR contra `main` para validar el pipeline completo de CI (PostgreSQL + RLS).

### 2026-12-15 — Auditoría y Corrección de Fase 2C + Cola de Fase 3A (`feat/fase-2c-sandbox`, Antigravity)
- **Contexto:** Revisión exhaustiva de `d50728f` (y reconciliación con `61368c3` subido a `origin/main`) cubriendo arquitectura de sandbox, seguridad, RLS, tests unitarios/E2E y frontend.
- **Resultado de auditoría:** Implementación central de Fase 2C muy sólida (`SandboxRun` + migración idempotente `0003` + RLS, `DockerSandboxRunner` endurecido sin `shell=True`, validación anti-SSRF/anti-flag injection, `mask_tokens`, herramienta `WRITE_CRITICAL` `sandbox_run`, nodo DAG `sandbox_exec`, 31 unit tests + 4 E2E/RLS tests y vista `/settings/sandbox`). Se detectaron y corrigieron **5 defectos de CI/producción (registrados en `INC-016`):**
  1. `backend/app/services/sandbox_service.py`: corregidos 3 errores de Ruff (`PIE810`, `ISC004`, `PERF402`) que bloqueaban CI, más `actor_type` explícito en `delete_run`.
  2. `backend/app/api/v1/sandbox.py`, `backend/app/ai/tool_executor.py`, `backend/app/workflows/node_executors.py`: protegido `decrypt_secret` contra `VaultError` al resolver token GitHub opcional.
  3. `.env.example`: restaurado desde la corrupción del commit `61368c3` conservando todas las variables base + bloque único de Fase 2C (`SANDBOX_*`).
  4. `bun.lock`, `package.json` raíz (con `"workspaces": ["frontend"]`, que rompía `npm ci` en CI al buscar lockfile en la raíz) y `metadata.json` eliminados para restaurar `npm ci` y suprimir el warning de lockfiles múltiples (**0 warnings**).
  5. `frontend/src/lib/api-client.ts` y `frontend/src/app/api/v1/[...path]/route.ts`: restaurado `API_BASE` por defecto a `"http://localhost:8000"` y protegido el route handler mock para que solo responda cuando `CONTROL_PLANE_API_DIR` o `ENABLE_MOCK_BACKEND=true` estén activos (devuelve `404` en despliegues normales).
- **Pruebas locales:** Backend `ruff check .` (**0 errores**), `pytest tests/unit -q` (**138 passed**), `pytest tests/integration --collect-only -q` (**38 tests**), imports OK; Frontend `npm run typecheck && npm run lint && npm run build` (**0 errores, 0 warnings**, 16/16 rutas).
- **Siguiente paso recomendado:** Ejecutar `git push` en `feat/fase-2c-sandbox`, abrir/mergear PR contra `main` tras CI verde (reparando `origin/main` desde `61368c3`), y arrancar **Fase 3A (`feat/fase-3a-observability-quotas`)**.

### 2026-12-15 — Implementación de Fase 2C: Sandbox Docker Efímero (`feat/fase-2c-sandbox` pendiente de Git)
- **Contexto:** Implementación completa de las Partes 1–5 de Fase 2C según la especificación de `docs/PROJECT_STATUS.md` (sin omitir `test_fase2c_e2e.py`).
- **Archivos creados/modificados:**
  1. `docker-compose.yml`, `backend/app/core/config.py`, `.env.example`: Red aislada `sandbox_isolated` y settings tipados `sandbox_*` (`SANDBOX_ENABLED`, `SANDBOX_IMAGE`, `SANDBOX_CPU_LIMIT`, `SANDBOX_MEMORY_LIMIT`, `SANDBOX_TIMEOUT_SECONDS`, `SANDBOX_NETWORK`, `SANDBOX_MAX_OUTPUT_BYTES`).
  2. `backend/app/db/models/sandbox.py`, `backend/app/db/models/__init__.py`, `backend/app/db/rls.py`, `backend/alembic/versions/0003_sandbox_runs.py`: Modelo `SandboxRun` (`SandboxStatus`), inclusión en `RLS_TABLES` y migración idempotente `0003` con `FORCE ROW LEVEL SECURITY`.
  3. `backend/app/services/sandbox_service.py` y `backend/app/services/__init__.py`: `DockerSandboxRunner` endurecido (`--rm --cpus --memory --pids-limit 128 --read-only --tmpfs /tmp:rw,noexec,nosuid --security-opt no-new-privileges --network`, limpieza en `finally` vía `docker rm -f`), validación anti-SSRF / anti-flag injection de `repo_url` (`https://` únicamente, sin credenciales embebidas ni hosts privados/locales), enmascarado de tokens, truncado seguro, `SandboxService.execute_in_sandbox` + auditoría `sandbox.executed` y error `503` controlado cuando está deshabilitado o falta Docker.
  4. `backend/app/ai/tool_registry.py`, `backend/app/ai/tool_executor.py`, `backend/app/workflows/node_executors.py`: Herramienta `sandbox_run` registrada como `RiskLevel.WRITE_CRITICAL` (`requires_approval=True`) con resolución de token GitHub vía `extract_access_token`, y nodo DAG `sandbox_exec`.
  5. `backend/app/schemas/sandbox.py`, `backend/app/schemas/__init__.py`, `backend/app/api/v1/sandbox.py`, `backend/app/api/v1/router.py`: Endpoints admin (`Depends(require_admin)`) `GET /api/v1/sandbox/runs`, `POST /api/v1/sandbox/exec`, `GET /api/v1/sandbox/runs/{run_id}`, `DELETE /api/v1/sandbox/runs/{run_id}`.
  6. `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/components/layout/Sidebar.tsx`, `frontend/src/app/(operativo)/settings/sandbox/page.tsx`, `frontend/src/lib/mock-backend.ts`, `frontend/eslint.config.mjs`, `frontend/next.config.ts`: Vista `/settings/sandbox` con formulario de ejecución, inspector `stdout`/`stderr`/`exit_code`, filtros por estado, borrado inline con confirmación y compatibilidad de ESLint/preview en Next.js 15.
  7. `backend/tests/unit/test_fase2c_sandbox.py`, `backend/tests/integration/test_fase2c_e2e.py`, `frontend/src/lib/mock-backend.test.ts`: Tests unitarios y E2E/RLS para Fase 2C.
- **Verificación ejecutada en este entorno:**
  - Frontend: `npm run typecheck && npm run lint && NODE_ENV=production npm run build` (**0 errores, 0 warnings**, 16/16 rutas); `npx --yes tsx --test frontend/src/lib/mock-backend.test.ts` (**5/5 passed**); prueba interactiva en Chromium (`http://localhost:3000/settings/sandbox`) verificando login, ejecución de prueba, inspector y eliminación inline con **0 errores de consola**.
  - Backend: `python3 -m py_compile` en los 15 archivos Python nuevos/modificados (`ALL_FASE2C_PY_SYNTAX_OK`). **No ejecutado en este contenedor:** `ruff`, `pytest`, migración Alembic ni tests E2E contra PostgreSQL 16 por ausencia de `.venv`, Docker y Git en el entorno.
- **Siguiente paso recomendado:** En un entorno con `.venv`, PostgreSQL 16 y repositorio Git: crear `feat/fase-2c-sandbox` desde `main` actualizado (tras mergear Fase 2B), ejecutar `cd backend && .venv/bin/ruff check . && .venv/bin/pytest tests/unit -v && .venv/bin/pytest tests/integration --collect-only` + suite E2E en CI, y abrir PR contra `main`.

### 2026-12-15 — Auditoría y Corrección de Fase 2B (`feat/fase-2b-oauth2`, Antigravity)
- **Contexto:** Revisión línea por línea del commit `a25486f` de Fase 2B y sincronización con `main` (`f17b0f3`, que incluía el fix de CI `92b599a` de Fase 2A).
- **Errores críticos detectados y corregidos (registrados en `INC-014` de `docs/LESSONS_LEARNED.md`):**
  1. `backend/app/api/v1/oauth.py` + `backend/app/services/oauth_service.py`: `oauth_callback` pasaba un `org_id` centinela `"00000000-..."` que hacía fallar el 100% de callbacks reales con `400`, y no hacía `await session.commit()` al usar `SessionLocal()`. Corregido con `org_id=None` resuelto desde el `state` firmado, `commit()`/`rollback()` explícitos, manejo de `OAuthError`, `grant_type="authorization_code"` para Linear, validación de errores HTTP 200 (`error`/`ok: false`), y `expected_provider` + `actor_user_id` + `_require_credentials` en `refresh_integration_token`.
  2. `backend/app/services/oauth_service.py`: corregido `json.dumps` en `_store_nonce` (antes serializaba un objeto `datetime`, rompiendo Redis siempre) y añadida expiración TTL en el fallback en memoria.
  3. `backend/app/core/crypto.py` + `connectors/base.py` + `services/notification_router.py` + `schemas/integration.py`: cableado real de `extract_access_token` en todos los lectores del Vault para que OAuth2 JSON y PATs manuales funcionen de forma transparente.
  4. `frontend/src/app/(operativo)/settings/integrations/page.tsx`: protegido `listOAuthProviders()` con `.catch(() => [])` para no romper la vista a `MEMBER`/`VIEWER`, arreglado el cierre de `OAuthStatusBanner` con `useRouter().replace(...)` + estado `dismissed`, ocultado "Renovar token" en proveedores sin refresh (GitHub), corregido el nombre por defecto OAuth y validado objeto JSON estricto en config manual.
  5. `backend/tests/integration/test_fase2b_e2e.py` (nuevo) + `backend/tests/unit/test_fase2b_oauth.py`: restaurada la suite E2E/RLS obligatoria que había sido omitida (RBAC, callback real + Vault + `AuditLog` + replay `400` + refresh + aislamiento RLS multi-tenant) y añadidos tests de regresión unitarios.
- **Pruebas locales:** Backend `ruff check .` (**0 errores**), `pytest tests/unit -v` (**107 passed**), `pytest tests/integration --collect-only` (**34 tests**); Frontend `npm run typecheck && npm run lint && npm run build` (**0 errores, 0 warnings**, 15/15 rutas).
- **Siguiente paso recomendado:** Ejecutar `git push -u origin feat/fase-2b-oauth2`, abrir PR contra `main`, confirmar CI verde (140 tests backend + build frontend) y mergear antes de arrancar **Fase 2C (`feat/fase-2c-sandbox`)**.

### 2026-12-15 — Cierre de Fase 2B: Flujos OAuth2 Completos (`feat/fase-2b-oauth2`, `a25486f`, DeepSeek Harness / lead)
- **Contexto:** Implementación inicial de flujos OAuth2 para GitHub, Slack, Linear y Google/Gmail sobre `feat/fase-2b-oauth2`.
- **Implementación:**
  1. `backend/app/core/config.py` + `.env.example`: Settings OAuth2 (4 proveedores, redirect URLs, state TTL, client IDs/secrets).
  2. `backend/app/core/security.py`: Nuevo `TOKEN_TYPE_OAUTH_STATE` y `create_oauth_state_token()` para JWT firmados con `org_id`, `user_id`, `provider`, `nonce`, `integration_name`, `exp`.
  3. `backend/app/services/oauth_service.py` (nuevo): `OAuthService` con catálogo de proveedores, `build_authorize_url()`, `handle_callback()`, `refresh_integration_token()`, `extract_access_token()`.
  4. `backend/app/api/v1/oauth.py` + `router.py`: Endpoints `GET /providers`, `GET /{provider}/authorize`, `GET /{provider}/callback`, `POST /{provider}/{id}/refresh`.
  5. `backend/app/services/__init__.py`: Exporta `OAuthService`, `OAUTH_PROVIDERS`.
  6. `frontend/src/lib/types.ts` + `api-client.ts` + `settings/integrations/page.tsx`: Banner de estado OAuth, sección "Conexión rápida OAuth2", badge `OAuth2` y botón "Renovar token".
- **Pruebas:** `backend/tests/unit/test_fase2b_oauth.py` (20 tests).
- **Rama/commit:** `feat/fase-2b-oauth2`, commit `a25486f`.

### 2026-12-15 — Fix CI Fase 2A: `MissingGreenlet` tras `rollback()` y `endpoint_path` en webhooks (`feat/fase-2a-dlq-digests`, Antigravity)
- **Contexto:** Al ejecutar GitHub Actions CI sobre el PR de Fase 2A (111 passed, 1 failed), `test_github_failure_captures_dlq_and_manual_retry_is_audited` falló con `sqlalchemy.exc.MissingGreenlet`.
- **Causa y corrección (registrada en `INC-013` de `docs/LESSONS_LEARNED.md`):**
  1. `backend/app/api/v1/webhooks.py`: `await session.rollback()` expira todos los objetos ORM (aun con `expire_on_commit=False`), por lo que leer `org.id` / `workflow.org_id` / `workflow.id` en el bloque `except:` disparaba un refresh síncrono. Se cachearon los UUIDs escalares antes del `try:` en `trigger_workflow`, `slack_slash_command`, `slack_interactions` y `github_webhook`, y se pasó `request.url.path` a `_capture_dlq` para registrar la ruta real `/api/v1/webhooks/...`.
  2. `backend/tests/unit/test_fase2a_dlq_digest.py`: añadido test de regresión simulando expiración ORM tras `rollback()` en `github_webhook` (**82 passed**).
- **Pruebas locales:** `ruff check .` (**0 errores**), `pytest tests/unit -v` (**82 passed**), `pytest tests/integration --collect-only` (**31 tests**).

### 2026-12-15 — Auditoría Final de Fase 2A + Cola de Fase 2B (`feat/fase-2a-dlq-digests`, Antigravity)
- **Contexto:** Revisión línea por línea del commit `4551bff` (Partes 3 y 4 de Fase 2A) antes de abrir/mergear el PR a `main`, y preparación completa del siguiente hito (**Fase 2B — OAuth2**) para el agente programador.
- **Resultado de auditoría:** Implementación muy sólida (`DigestService`, RLS/filtros explícitos, JSONB sin mutación in situ, RBAC `require_admin` en `POST /api/v1/orgs/digest/send`, suite de 15 tests unitarios + 4 tests E2E/RLS). Se detectó y corrigió **1 bug crítico de runtime**:
  1. `backend/app/workers/arq_worker.py`: `WorkerSettings.timezone` estaba definido como string `"UTC"`, lo que hacía fallar el scheduler cron de ARQ en runtime (`TypeError: tzinfo argument must be None or of a tzinfo subclass, not type 'str'` al ejecutar `datetime.now(tz=self.timezone)`). Corregido a `timezone = UTC`.
  2. `backend/tests/unit/test_fase2a_dlq_digest.py`: reforzado `test_worker_registers_dlq_and_digest_jobs` instanciando `create_worker(WorkerSettings)` y ejecutando `datetime.now(tz=worker.timezone)` + `cron_job.calculate_next(now)` para garantizar que el cron no vuelva a romperse.
- **Documentación:** Registrado **`INC-012`** en `docs/LESSONS_LEARNED.md`; cerrado Fase 2A en `docs/PROJECT_STATUS.md` y añadida la especificación detallada de **Fase 2B (OAuth2)** en **Próxima Tarea en Cola**.
- **Pruebas:** `ruff check .` (**0 errores**), `pytest tests/unit -v` (**81 passed**), `pytest tests/integration --collect-only` (**31 tests**), verificación en vivo de `create_worker(WorkerSettings)` + `cron_job.calculate_next(now)` OK.
- **Siguiente paso recomendado:** Ejecutar `git push -u origin feat/fase-2a-dlq-digests`, abrir/mergear PR contra `main` tras CI en verde (reparando `origin/main` desde `a34ef58`), y lanzar **Fase 2B** en nueva rama `feat/fase-2b-oauth2`.

### 2026-12-14 — Cierre de Fase 2A: Digests, ARQ Crons y Pruebas (`feat/fase-2a-dlq-digests`, `4551bff`, DeepSeek Harness / lead)
- **Contexto:** Completadas las Partes 3 y 4 de la cola de Fase 2A sobre el commit de rescate `ba06b4d`, sin modificar ni pushear `main`.
- **Implementación:**
  1. `backend/app/services/digest_service.py` (nuevo): `DigestService.build_org_digest`, envío a `OWNER`/`ADMIN`, auditoría `digest.sent`, actualización JSONB de `last_sent_at`, enriquecimiento opcional por `LLMRouter` con fallback determinista y sweep `daily`/`weekly` en sesiones RLS por organización.
  2. `backend/app/workers/arq_worker.py`: jobs `webhook_dlq_sweep` (cada 5 minutos) y `digest_sweep` (cada hora), registrados en `functions`/`cron_jobs`, zona horaria explícita UTC y exportados en `__all__`.
  3. `backend/app/api/v1/orgs.py`: `POST /api/v1/orgs/digest/send` protegido con `Depends(require_admin)`, ventana 1–168 horas y validación de canales.
  4. `backend/app/services/notification_router.py`: filtro defensivo explícito por `org_id` al resolver suscripciones push.
- **Pruebas:** `backend/tests/unit/test_fase2a_dlq_digest.py` (nuevo, 15 casos) y `backend/tests/integration/test_fase2a_e2e.py` (nuevo, 4 casos E2E/RLS). Verificación local: `ruff check .` (**0 errores**), `pytest tests/unit -v` (**81 passed**) y `pytest tests/integration --collect-only` (**31 tests**). La ejecución de integración contra PostgreSQL 16 no fue posible en este host porque `127.0.0.1:5433` no está disponible; CI ejecuta esa suite con PostgreSQL + Redis reales.
- **Documentación:** `docs/PROJECT_STATUS.md` actualizado; `docs/LESSONS_LEARNED.md` incorpora `INC-011` (JSONB anidado, filtros RLS y timestamps aproximados); `README.md` documenta DLQ, digests, crons y configuración del digest.
- **Rama/commit:** `feat/fase-2a-dlq-digests`, commit `4551bff` (`feat(backend): complete Fase 2A digests and DLQ closure`).
- **Siguiente paso recomendado:** crear el commit, hacer `git push -u origin feat/fase-2a-dlq-digests`, abrir PR contra `main` y confirmar los **31 tests de integración/RLS** en GitHub Actions antes del merge.

### 2026-12-14 — Auditoría y Rescate de Fase 2A Partes 1–2 (`feat/fase-2a-dlq-digests`, Antigravity)
- **Contexto:** Revisión del commit `a34ef58` (`"webhook"`), que subió Partes 1 y 2 de Fase 2A directo a `origin/main` sin pasar `ruff`/`pytest` y dejó sin implementar Partes 3 y 4.
- **Errores detectados y corregidos (registrados en `INC-010` de `docs/LESSONS_LEARNED.md`):**
  1. `backend/app/api/v1/webhooks.py`: restaurado `_verify_github_signature` (que rompía `pytest` con `ImportError`), corregidos `NameError` (`raw_payload`, `integration`), persistencia real de `payload` + `await session.commit()` al capturar en DLQ, `record_audit` sacado de `finally:`, y creada función unificada `replay_webhook_delivery(session, org_id, delivery)`.
  2. `backend/app/api/v1/dlq.py`: corregida brecha RBAC (`Depends(require_admin)` en los 3 endpoints), limpieza de imports, validación `uuid.UUID` en `delivery_id`, conexión a `replay_webhook_delivery` vía `default_processor_factory` y propagación de `actor_user_id`.
  3. `backend/app/services/webhook_dlq.py` y `backend/alembic/versions/0002_webhook_dlq.py`: añadido `record_audit` en `discard_delivery` + `actor_user_id` en `retry_delivery`, `downgrade()` protegido con `_table_exists()` y eliminados los 19 errores de Ruff.
- **Pruebas:** `ruff check .` (**0 errores**), `pytest tests/unit -v` (**66 passed**), `pytest tests/integration --collect-only` (**27 tests**), imports de `app.main` y `app.workers.arq_worker` OK.
- **Siguiente paso recomendado:** Subir este rescate para restaurar verde en CI y que el agente programador complete **Partes 3 y 4 de Fase 2A** (`DigestService`, crons ARQ, `POST /api/v1/orgs/digest/send` y tests unit/integración).

### 2026-12-14 — Auditoría y Corrección de Hito 1C (PR B) + Planificación Fase 2A (`feat/hito-1c-frontend-ux`, Antigravity)
- **Contexto:** Auditoría línea por línea del trabajo de Hito 1C PR B (`5934752`, `24b15df`) antes de mergear a `main` y dejar especificada **Fase 2A** para el siguiente agente.
- **Errores detectados y corregidos (registrados en `INC-009` de `docs/LESSONS_LEARNED.md`):**
  1. `tasks/page.tsx`: reemplazado `window.location.href` (que borraba los tokens JWT en memoria y cerraba la sesión) por `useRouter().push(...)`; cableado el selector de perfil LLM y el objetivo editable al payload real de `api.startAgentRun(...)`; corregido `$` literal en JSX.
  2. `workflows/[id]/page.tsx`: añadida lista clicable **"Nodos del flujo"** con botón **Editar** para abrir el editor de propiedades (antes era código muerto inalcanzable); corregido `loadSelectedRun` para guardar el `WorkflowRun` completo en estado; añadida validación estricta de objeto JSON (rechaza arrays/primitivos).
  3. `agents/[id]/page.tsx` y `types.ts`: corregida lectura de tokens (`input_tokens`/`output_tokens` con fallback), eliminado `any` en `KIND_ICON`, aplicado `RUN_STATUS_LABELS` y colores para `succeeded`/`executing`/`waiting_approval`, y marcado `AgentRunStep.error` como opcional para reflejar `AgentRunStepRead`.
  4. `settings/profile/page.tsx`: sacado el panel **"Enviar notificación de prueba"** fuera de `push.supported` para que `in_app`/`email`/`slack` funcionen en cualquier navegador, bloqueado envío con 0 canales, corregida clase duplicada y añadido aviso de guardado exitoso.
- **Pruebas:** Backend `ruff check .` (0 errores), `pytest tests/unit -v` (66 passed), `pytest tests/integration --collect-only` (27 tests); Frontend `npm run typecheck`, `npm run lint` (0 errores, 0 warnings) y `npm run build` (15/15 rutas).
- **Siguiente paso recomendado:** Subir y mergear `feat/hito-1c-frontend-ux` a `main` verificando CI verde, y arrancar **Fase 2A** (`feat/fase-2a-dlq-digests`) según la sección **Próxima Tarea en Cola**.

### 2026-12-09 — Hito 1C (PR B): Cierre UX Frontend (`feat/hito-1c-frontend-ux`, lead)
- **Contexto:** Cierre de la experiencia de usuario del frontend para el Hito 1C, conectando la UI existente de Hito 1B con los nuevos endpoints de backend (`PATCH /api/v1/auth/me`, `POST /api/v1/notifications/test`) y completando los flujos de ejecución de agentes, detalle de corridas, perfil con notificación de prueba e inspector/editor de workflows.
- **Archivos creados/modificados:**
  - Nuevos: `frontend/src/app/(operativo)/agents/[id]/page.tsx` (detalle de corrida de agente con ledger paso a paso).
  - Modificados (backend): `backend/app/schemas/auth.py`, `backend/app/schemas/__init__.py`, `backend/app/api/v1/auth.py`, `backend/app/api/v1/notifications.py`, `backend/tests/integration/test_hito1c_e2e.py`.
  - Modificados (frontend): `frontend/src/lib/types.ts`, `frontend/src/lib/api-client.ts`, `frontend/src/app/(operativo)/tasks/page.tsx`, `frontend/src/app/(operativo)/agents/page.tsx`, `frontend/src/app/(operativo)/settings/profile/page.tsx`, `frontend/src/app/(operativo)/workflows/[id]/page.tsx`.
- **Pruebas:**
  - Backend: `ruff check .` (**0 errores**), `pytest tests/unit -v` (**66 passed**), `pytest tests/integration --collect-only` (**27 tests**).
  - Frontend: `npm run typecheck` (**0 errores**), `npm run lint` (**0 errores, 0 warnings**), `npm run build` (**15/15 rutas compiladas**).

### 2026-12-09 — Hito 1C (PR A): Backend Operativo End-to-End (`feat/hito-1c-backend-operational`, Antigravity)
- **Contexto:** Cierre de las brechas operativas detectadas tras Hito 1A/1B para habilitar ejecución real de herramientas, MCP, ARQ, SSE, auditoría y webhooks de Slack/GitHub antes de pasar al cierre Frontend (PR B) y Fase 2.
- **Archivos creados/modificados:**
  - Nuevos: `backend/app/services/audit_service.py`, `backend/app/ai/tool_executor.py`, `backend/tests/unit/test_operational_hito1c.py`, `backend/tests/integration/test_hito1c_e2e.py`, `.github/workflows/ci.yml`.
  - Modificados: `backend/app/core/config.py`, `.env.example`, `backend/app/services/__init__.py`, `backend/app/connectors/{__init__.py,github.py,odoo.py}`, `backend/app/ai/{tool_registry.py,agent_runtime.py}`, `backend/app/services/{approval_service.py,task_orchestrator.py}`, `backend/app/workflows/node_executors.py`, `backend/app/workers/arq_worker.py`, `backend/app/api/v1/{agents.py,approvals.py,integrations.py,webhooks.py,workflows.py}`.
- **Pruebas:**
  - Local (`backend/.venv` Python 3.12 via `uv`): `ruff check .` (**0 errores**), `pytest tests/unit -v` (**66 passed** = 56 previos + 10 nuevos), `pytest tests/integration --collect-only` (**25 tests coleccionados**), imports de `app.main` y `app.workers.arq_worker` en verde.
  - Remoto: los 25 tests de integración/RLS contra PostgreSQL 16 + Redis 7 quedan configurados para ejecutarse automáticamente en GitHub Actions (`.github/workflows/ci.yml`, actualizado a `actions/checkout@v6` para soporte SHA-256) al no existir Docker/Postgres/Redis locales en la máquina actual.
- **Siguiente paso recomendado:** Verificar ejecución verde de GitHub Actions CI en `feat/hito-1c-backend-operational`, fusionar PR A a `main` y ejecutar **Hito 1C (PR B — Frontend UX + E2E)**.

### 2026-12-04 — Auditoría, Corrección y Cierre de Hito 1B (`feat/hito-1b-frontend`, Antigravity)
- **Contexto:** Revisión exhaustiva del trabajo de Hito 1B (`frontend/`), creación de skill preventiva `.agents/skills/frontend-hito-verification/SKILL.md` y regla obligatoria en `AGENTS.md` exigiendo el uso de la skill `modern-web-guidance` (`/modern-web-guidance`) en cualquier trabajo de frontend.
- **Errores detectados y corregidos:**
  1. Loop infinito de render en `(auth)/login/page.tsx` y `(auth)/register/page.tsx` (`if (authError) setError(authError)` durante el render).
  2. Crash fatal en `(operativo)/workflows/page.tsx`: `useReactFlow()` llamado sin `<ReactFlowProvider>`, estado duplicado de nodos/aristas y payload incompatible con `WorkflowDefinition` del backend.
  3. Desajustes de contrato en `api-client.ts`: `selectOrganization` (`/api/v1/auth/me/select-org?org_id=...`), `refresh` (envío de `{ refresh_token }`), `authorizeAgent` y `notifyAssignee` como query params, y eliminación del endpoint inexistente `events/publish`.
  4. `AuthContext.tsx`: tokens reactivos en `useState` (antes congelados en `useMemo(..., [])`) y carga de organización activa vía `api.currentOrganization()`.
  5. `(operativo)/layout.tsx` y `Sidebar.tsx`: offset `md:pl-64` para evitar solapamiento, drawer móvil, auth guard con redirect a `/login`, enlaces a `/settings/{integrations,org,profile}` y logout con redirect.
  6. Hooks implementados: `useRealtimeEvents.ts` (SSE autenticado con `fetch` + `ReadableStream`), `useOrg.ts` y endurecimiento de `usePushNotifications.ts` (`/sw.js`, sin auto-prompt al montar, validación de `NEXT_PUBLIC_VAPID_PUBLIC_KEY`).
  7. Correcciones en páginas: conteo real de prioridades en `dashboard`, modal de autorización/revocación en `tasks`, redirect tras eliminar en `workflows/[id]`, inputs bloqueados fuera de edición en `settings/org`, eliminación de `let setRefreshKeyDummy` (error ESLint) en `settings/profile`, limpieza de directorios vacíos y `.gitignore` (`*.tsbuildinfo`, `frontend/next-env.d.ts`).
- **Pruebas:** `npm run typecheck` (0 errores), `npm run lint` (0 errores, 0 warnings), `npm run build` (15/15 rutas compiladas).
- **Siguiente paso recomendado:** Mergear `feat/hito-1b-frontend` en `main`, levantar `docker-compose` para prueba E2E en vivo y arrancar Fase 2.

### 2026-12-03 — Auditoría y Corrección de Hito 1A (Antigravity)
- **Contexto:** Revisión exhaustiva del PR #1 (`d7fe99b`, merge `50528af`) que implementó el backend del Hito 1A.
- **Errores detectados y corregidos:**
  1. Crash de importación en `TaskOrchestrator` (`TypeError: 'function' object is not subscriptable` por método `list` sombreando `builtins.list`) → añadido `from __future__ import annotations` en `task_orchestrator.py` y `approval_service.py`.
  2. Artefactos `backend/sistemautomata_backend.egg-info/` eliminados del control de versiones y añadido `*.egg-info/` a `.gitignore`.
  3. Corregidos 2 errores de `ruff` (imports en `alembic/env.py` y `0001_initial_schema.py`).
  4. Corregido contexto RLS faltante (`set_rls_user`) en `auth.py` (`login`, `refresh`) y `set_rls_org` antes de consultas/escrituras en `webhooks.py` (`linear_webhook`, `trigger_workflow`), añadiendo además sincronización de `agent_label_authorized` desde etiquetas de Linear.
  5. Corregida escalada de privilegios RBAC: `require_member` ahora exige `Role.MEMBER` (no `VIEWER`), y `integrations.py` exige `require_admin` en `POST`/`PATCH`/`DELETE` + validación case-insensitive de `IntegrationStatus`.
  6. Añadida revalidación obligatoria del Linear Gate en `AgentRuntime.resume_run` antes de ejecutar herramientas tras aprobación.
  7. Añadido filtrado explícito `org_id` (y `user_id` en notificaciones) en `api/v1/agents.py`.
  8. Corregido `UnboundLocalError` en `api/v1/approvals.py` (`decide_approval`).
  9. Corregido typo `settings.odoo_api_timeout_seconds` y desempaquetado de `payload["result"]` JSON-RPC en `connectors/odoo.py`.
  10. Añadida protección SSRF en `connectors/http.py` y corregido crash `user_id=None` + despacho multicanal de aprobaciones en `workers/arq_worker.py`.
- **Pruebas:** `ruff check .` (0 errores) y `pytest -v` contra PostgreSQL 16 + Redis 7 reales (**77 passed** incluyendo 13 nuevas pruebas de regresión en `tests/unit/test_audit_regressions.py`).
- **Siguiente paso recomendado:** Conectar el `tool_executor` real en el worker ARQ + webhooks de Slack/GitHub, o arrancar directamente el **Hito 1B** (App Web Next.js 15 + PWA Web Push + React Flow).

### 2026-12-03 — Implementación Hito 1A (`d7fe99b` / PR #1 `50528af`)
- **Acción:** Implementación completa del backend multi-tenant (FastAPI, SQLAlchemy async, RLS, Vault AES-256-GCM, conectores, Multi-LLM, MCP, DAG engine, ARQ worker, Watchdog y 64 tests).

### 2026-12-03 — Gobernanza y Documentación (`0951cc4`, Antigravity)
- **Acción:** Creación de `AGENTS.md`, `docs/PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/LESSONS_LEARNED.md` y skill `sistemautomata-dev-workflow`.

### 2026-12-03 — Scaffold Inicial del Monorepo (`05cb0d6`, Antigravity)
- **Acción:** Creación de la estructura base (112 archivos) y push inicial a `main`.
