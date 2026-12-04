# Estado del Proyecto — SistemAutomata

> **Regla obligatoria:** Todo agente que trabaje en este repositorio **DEBE** leer este archivo al comenzar y actualizarlo antes de hacer `git push`.

**Última actualización:** 2026-12-04  
**Rama principal:** `main` (PR de Hito 1B en `feat/hito-1b-frontend`)  
**Estado general:** **Hito 1A y Hito 1B completados, auditados y corregidos** (Backend: 77 pruebas en verde, 0 errores Ruff; Frontend: `typecheck`, `lint` con 0 errores/warnings y `next build` 15/15 rutas en verde). Listo para merge a `main` y pruebas E2E en vivo / **Fase 2**.

---

## Resumen de Hitos

| Hito | Descripción | Estado | Avance |
| :--- | :--- | :--- | :---: |
| **Fase 0** | Plan maestro, scaffold monorepo y gobernanza de agentes | ✅ Completado | 100% |
| **Hito 1A** | Backend SaaS multi-tenant, RLS, Vault, conectores, Multi-LLM, MCP, motor DAG, agentes IA, ARQ worker y tests | ✅ Completado (auditado) | 95% |
| **Hito 1B** | App Web Next.js 15, creador de tareas Humano/IA, aprobaciones, PWA Web Push y editor visual React Flow | ✅ Completado (auditado) | 100% |
| **Fase 2** | Sandbox Docker efímero para Agente Programador, OAuth2 completo, DLQ de webhooks y digests | ⏳ Pendiente | 0% |
| **Fase 3** | App móvil nativa/Expo opcional (FCM/APNs), SSO/SAML, facturación y OpenTelemetry | ⏳ Pendiente | 0% |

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
- [x] `backend/tests/` — Suite de pruebas unitarias, integración API, RLS real en PostgreSQL y Watchdog (77 tests en verde).
- [~] Pendiente menor para cierre 100% operativo vía Slack/GitHub: añadir endpoints de webhooks entrantes de Slack (`/webhooks/slack/commands`, `/webhooks/slack/interactions`) y GitHub (`/webhooks/github`), además de conectar un `tool_executor` real en el worker ARQ (actualmente el runtime requiere inyectar `tool_executor` para ejecutar herramientas contra conectores reales).

---

## Checklist — Hito 1B (Completado y Auditado)

- [x] Cliente API tipado (`frontend/src/lib/api-client.ts`, `types.ts`) y flujo de autenticación/selección de organización (`(auth)/login`, `(auth)/register`, `AuthContext.tsx`, `useOrg.ts`).
- [x] Layout principal responsivo (`(operativo)/layout.tsx`, `Sidebar.tsx`) con auth guard + hook SSE en tiempo real (`useRealtimeEvents.ts`) + registro Web Push VAPID (`usePushNotifications.ts`).
- [x] Centro de Mando (`/dashboard`) y Gestión de Tareas (`/tasks`) con modal creador **Humano vs Agente IA** y control de autorización Linear.
- [x] Bandeja de Aprobaciones Human-in-the-Loop (`/approvals`) y Notificaciones (`/notifications`) con refresco SSE y toggle Web Push.
- [x] Inspector de Agentes IA (`/agents`) con estado en tiempo real y cancelación.
- [x] Estudio Visual de Flujos (`/workflows` y `/workflows/[id]`) con `@xyflow/react`, `ReactFlowProvider`, mapeo a `WorkflowDefinition` del backend y galería de plantillas.
- [x] Hub de Configuración (`/settings/integrations`, `/settings/org`, `/settings/profile`).
- [~] Pendientes opcionales para Fase 2: endpoint `PATCH /api/v1/auth/me` para edición de perfil, editor de propiedades por nodo en React Flow, vista de detalle `/agents/[id]` con ledger de pasos y tests E2E Playwright/Vitest.

---

## Bitácora de Avances (Delivery Log)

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
