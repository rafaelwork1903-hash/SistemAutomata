# Estado del Proyecto — SistemAutomata

> **Regla obligatoria:** Todo agente que trabaje en este repositorio **DEBE** leer este archivo al comenzar y actualizarlo antes de hacer `git push`.

**Última actualización:** 2026-12-03  
**Rama principal:** `main`  
**Estado general:** Estructura base creada; **Hito 1A pendiente de implementación**.

---

## Resumen de Hitos

| Hito | Descripción | Estado | Avance |
| :--- | :--- | :--- | :---: |
| **Fase 0** | Plan maestro, scaffold monorepo y gobernanza de agentes | ✅ Completado | 100% |
| **Hito 1A** | Backend SaaS multi-tenant, conectores, Multi-LLM, MCP, motor DAG y agentes operables vía Slack/Linear | ⏳ Pendiente | 0% |
| **Hito 1B** | App Web Next.js 15, creador de tareas Humano/IA, aprobaciones, PWA Web Push y editor visual React Flow | ⏳ Pendiente | 0% |
| **Fase 2** | Sandbox Docker efímero para Agente Programador, OAuth2 completo, DLQ de webhooks y digests | ⏳ Pendiente | 0% |
| **Fase 3** | App móvil nativa/Expo opcional (FCM/APNs), SSO/SAML, facturación y OpenTelemetry | ⏳ Pendiente | 0% |

---

## Checklist Detallado — Hito 1A (Siguiente Objetivo)

### 1. Núcleo SaaS, Seguridad y Base de Datos
- [ ] `backend/app/core/config.py` — Configuración Pydantic Settings (DB, Redis, JWT, KEK, VAPID, CORS).
- [ ] `backend/app/core/crypto.py` — Envelope Encryption AES-256-GCM + HKDF por `org_id`.
- [ ] `backend/app/core/security.py` y `rbac.py` — JWT Access/Refresh, hashing bcrypt/argon2 y roles (`owner`, `admin`, `member`, `viewer`).
- [ ] `backend/app/db/base.py` y `session.py` — Motor async SQLAlchemy 2.0 + contexto RLS (`SET LOCAL app.current_org_id`).
- [ ] `backend/app/db/models/` — Todos los modelos ORM multi-tenant (`Organization`, `User`, `Membership`, `PushSubscription`, `IntegrationCredential`, `LlmConfig`, `McpServerConfig`, `Task`, `AgentProfile`, `AgentRun`, `AgentStep`, `Workflow`, `WorkflowRun`, `WorkflowStepRun`, `ApprovalRequest`, `Notification`, `AuditLog`).
- [ ] `backend/alembic/env.py` + migración inicial con tablas, índices y políticas PostgreSQL RLS.

### 2. Conectores Empresariales y Notificaciones
- [ ] `backend/app/connectors/linear.py` — Cliente GraphQL + etiquetas IA + verificador HMAC de webhooks.
- [ ] `backend/app/connectors/slack.py` — Web API, tarjetas Block Kit, hilos, `/automata`, interactividad y verificador `X-Slack-Signature`.
- [ ] `backend/app/connectors/github.py` — REST & Git Data API (lectura repo/PRs/diffs/checks, comentarios, ramas, commits, Draft PRs) + webhooks HMAC.
- [ ] `backend/app/connectors/odoo.py` — Conector JSON-RPC/XML-RPC (`search_read`, `fields_get`, `read_group`, `create`, `write`) con clasificación de riesgo.
- [ ] `backend/app/connectors/gmail.py` — Envío SMTP async (`aiosmtplib`) + plantillas HTML.
- [ ] `backend/app/connectors/webpush.py` — Envío Web Push VAPID (`pywebpush`) para teléfonos PWA.
- [ ] `backend/app/connectors/http.py` — Conector HTTP genérico con protección SSRF.

### 3. Capa Multi-LLM, Puente MCP y Runtime de Agentes
- [ ] `backend/app/ai/llm_router.py` — Router unificado para Gemini, OpenAI, Anthropic y Ollama con fallback y conteo de tokens.
- [ ] `backend/app/ai/tool_registry.py` — Registro tipado de herramientas con `risk_level` (`READ`, `WRITE_SOFT`, `WRITE_CRITICAL`).
- [ ] `backend/app/ai/mcp_bridge.py` — Cliente MCP oficial (`mcp`) por organización con descubrimiento de herramientas.
- [ ] `backend/app/ai/agent_runtime.py` — Máquina de estados durable con validación de etiqueta Linear y pausa/reanudación en `WAITING_APPROVAL`.
- [ ] `backend/app/ai/profiles.py` — 5 perfiles base (`coder`, `odoo_analyst`, `pr_reviewer`, `watchdog`, `reporter`).

### 4. Servicios, Motor DAG, API v1 y Worker ARQ
- [ ] `backend/app/services/task_orchestrator.py` — Flujo Web/Slack → Linear (con/sin etiqueta IA) → Hilo Slack → Dispatch agente.
- [ ] `backend/app/services/approval_service.py` — Creación, resolución y reanudación auditada de aprobaciones.
- [ ] `backend/app/services/notification_router.py` — Despacho multicanal (Web Push, Gmail, Slack, In-App/SSE).
- [ ] `backend/app/services/watchdog.py` — Detección periódica de fallos CI, tareas bloqueadas y flujos fallidos.
- [ ] `backend/app/workflows/` — Motor DAG (`dag_engine.py`, `node_executors.py`, `templates.py` con 5 plantillas).
- [ ] `backend/app/api/v1/` y `backend/app/schemas/` — Endpoints completos REST + Webhooks + SSE.
- [ ] `backend/app/workers/arq_worker.py` — Jobs async + cron del watchdog.
- [ ] `backend/tests/` — Suite de pruebas unitarias e integración (`pytest`) verificada en verde.

---

## Bitácora de Avances (Delivery Log)

### 2026-12-03 — Gobernanza y Auditoría Inicial (Antigravity)
- **Acción:** Auditoría del repositorio en GitHub tras solicitud de revisión del Hito 1A.
- **Hallazgo:** No se encontraron commits, ramas ni Pull Requests del Hito 1A en GitHub; el repositorio únicamente contenía el commit de scaffold `05cb0d6`.
- **Archivos añadidos:** `AGENTS.md`, `docs/PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/LESSONS_LEARNED.md`.
- **Siguiente paso:** Confirmar si el agente previo tiene trabajo local sin subir o iniciar directamente la implementación del Hito 1A desde el bloque 1 del checklist.

### 2026-12-03 — Scaffold Inicial del Monorepo (`05cb0d6`, Antigravity)
- **Acción:** Creación de la estructura completa del proyecto (`backend/`, `frontend/`, `docker-compose.yml`, `Makefile`, `.env.example`, `README.md`) y push inicial a `main`.
- **Archivos:** 112 archivos base listos para implementación de Hito 1A y Hito 1B.
