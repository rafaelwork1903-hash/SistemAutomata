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

### Digest organizacional programado

Un administrador habilita el digest enviando el objeto `digest` completo (el endpoint reemplaza su configuración anidada):

```json
{
  "settings": {
    "digest": {
      "enabled": true,
      "frequency": "daily",
      "channels": ["in_app", "email"]
    }
  }
}
```

El envío manual administrativo se realiza con `POST /api/v1/orgs/digest/send?channels=in_app&window_hours=24`.

## Desarrollo del backend en local (sin Docker)

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/uvicorn app.main:app --reload
```
