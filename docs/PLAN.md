# Plan Maestro de Arquitectura e Implementación — SistemAutomata

## Descripción del Objetivo

**SistemAutomata** es una plataforma SaaS multi-empresa de automatización operativa y orquestación de flujos de trabajo con agentes IA. Combina:

1. **Panel Operativo Central (App Web + PWA):** Interfaz interactiva principal desde la que cualquier usuario de una empresa crea tareas, consulta información, recibe notificaciones en tiempo real, aprueba o rechaza acciones críticas de los agentes IA y supervisa ejecuciones.
2. **Constructor Visual de Flujos:** Editor drag-and-drop basado en nodos + plantillas listas para conectar **Linear, Odoo, GitHub, Slack, Gmail, APIs HTTP genéricas y servidores MCP (Model Context Protocol)**.
3. **Agentes IA Controlados por Contrato en Linear:** Los agentes IA **únicamente** ejecutan tareas autorizadas explícitamente mediante una etiqueta específica en Linear (protegiendo las tareas asignadas exclusivamente a humanos). Soportan 5 capacidades clave desde la Fase 1:
   - **Agente de Programación (GitHub):** análisis de repositorios, diseño técnico, generación de parches y apertura de rama + Draft PR (con aprobación humana).
   - **Agente de Consultas a Odoo:** consultas seguras vía JSON-RPC/XML-RPC a clientes, ventas, facturas, inventario, proyectos y escritura controlada por aprobación.
   - **Agente Revisor de PRs en GitHub:** revisión automática de diffs/checks contrastados contra el issue de Linear.
   - **Agente Centinela (Detector de Fallos y Bloqueos):** monitoreo continuo de CI fallido en GitHub, tareas bloqueadas/vencidas en Linear y fallos de automatizaciones.
   - **Agente de Resúmenes y Reportes a Petición:** agregación de datos entre Linear, Odoo y GitHub bajo demanda.
4. **Sistema de Notificaciones Multicanal:** Notificación física en el teléfono mediante **PWA + Web Push nativo (VAPID)** (Android e iOS 16.4+), **Gmail** y **Slack** (mensajes interactivos con botones de aprobación), además de bandeja in-app en tiempo real.
5. **Estrategia de Construcción Progresiva (Fase 1A → Fase 1B):** Para que puedas empezar a usar los agentes incluso durante el desarrollo del propio proyecto, la **Fase 1** se divide en:
   - **Hito 1A:** Backend SaaS multi-tenant, conectores, router multi-LLM, puente MCP, motor de flujos y agentes IA **ya operables desde Slack y Linear**.
   - **Hito 1B:** App Web interactiva completa (creador de tareas que orquesta Linear + Slack por debajo, centro de notificaciones/aprobaciones, PWA con push físico móvil, inspector de agentes y constructor visual de flujos).

---

## Revisión Requerida por el Usuario

> [!IMPORTANT]
> **Stack Tecnológico Propuesto:**
> - **Backend & Motor de Agentes/Flujos:** Python 3.12 + **FastAPI** + SQLAlchemy 2 (async) + Alembic + **PostgreSQL 16** (aislamiento multi-tenant con `org_id` + políticas RLS) + **Redis 7** + **ARQ** (workers 100% `asyncio` + cron).
> - **Capa IA y Herramientas:** Router multi-LLM agnóstico (**Gemini** vía `google-genai`, **OpenAI**, **Anthropic**, **Ollama**) + **Registro de Herramientas con niveles de riesgo** + **Cliente MCP oficial (`mcp`)** para conectar servidores MCP externos por empresa.
> - **Frontend & PWA Móvil:** **Next.js 15** (App Router, React 19, TypeScript) + Tailwind CSS + shadcn/ui + **`@xyflow/react`** (React Flow para el constructor visual) + Service Worker **PWA con Web Push (VAPID)**.
> - **Infraestructura Local y Despliegue:** Docker Compose (`postgres`, `redis`, `api`, `worker`, `web`) listo para desarrollo local y despliegue en VPS/Cloud.

> [!IMPORTANT]
> **Política de Seguridad y Aprobación Humana (Human-in-the-Loop):**
> Toda herramienta expuesta a un agente IA (nativa o vía MCP) se clasifica obligatoriamente en un nivel de riesgo:
> - `READ` (bajo riesgo): ejecución automática (ej. consultar pedidos en Odoo, leer archivos/PRs en GitHub, leer issues en Linear).
> - `WRITE_SOFT` (riesgo medio): configurable por empresa/flujo (ej. publicar actualización en el hilo de Slack o comentar progreso en Linear).
> - `WRITE_CRITICAL` (alto riesgo): **pausa obligatoria** del agente en estado `WAITING_APPROVAL` y notificación inmediata (Teléfono + Slack + Gmail) con vista previa exacta del cambio (ej. editar/crear registro en Odoo, crear rama/commits/PR en GitHub, escribir en canal público), salvo que un Admin de la empresa active explícitamente `auto_approve` en esa regla/flujo.

> [!WARNING]
> **Alcance del Agente de Programación en Fase 1 vs Fase 2:**
> En **Fase 1**, el Agente de Programación operará en **Modo API-Nativo de GitHub** (lee árbol y archivos del repo vía API, diseña el plan y cambios exactos, solicita aprobación humana con el diff propuesto y, al aprobarse, crea la rama, commits y **Draft PR** vía GitHub API). Esto permite que trabaje desde el día 1 sin riesgos de ejecución de código arbitrario ni dependencias complejas de Docker-in-Docker. En **Fase 2**, se añadirá el **Worker Sandbox en contenedores Docker efímeros** para clonar el repo y correr tests/linters antes de solicitar aprobación.

---

## Arquitectura del Sistema

### Vista General de Alto Nivel

```mermaid
flowchart TD
    subgraph Clients["Superficies de Control y Notificación"]
        WebApp["App Web + PWA (Next.js 15)"]
        Phone["Teléfono (Web Push VAPID)"]
        SlackUI["Slack (Hilos + Botones + Comandos)"]
        LinearUI["Linear (Issues + Etiqueta IA)"]
        GmailUI["Gmail (Alertas y Reportes)"]
    end

    subgraph Core["Núcleo SaaS Multi-Tenant (FastAPI + ARQ)"]
        API["API Gateway REST + SSE + Webhooks"]
        Auth["Auth JWT + RBAC + Contexto Tenant"]
        Vault["Vault de Secretos (AES-256-GCM por Empresa)"]
        Orch["Orquestador de Tareas (Web -> Linear + Slack)"]
        WF["Motor de Flujos DAG (Triggers + Nodos)"]
        Agent["Runtime de Agentes IA (Máquina de Estados)"]
        Approval["Motor de Aprobaciones (Human-in-the-Loop)"]
        Notif["Router de Notificaciones (Push / Gmail / Slack / In-App)"]
    end

    subgraph Tools["Capa de Conectores, LLM y MCP"]
        LLM["Router Multi-LLM (Gemini / OpenAI / Anthropic / Ollama)"]
        MCP["Puente Cliente MCP (SSE / HTTP / stdio)"]
        ConnLinear["Conector Linear (GraphQL)"]
        ConnOdoo["Conector Odoo (JSON-RPC / XML-RPC)"]
        ConnGitHub["Conector GitHub (REST / Git Data API)"]
        ConnSlack["Conector Slack (Web API / Block Kit)"]
    end

    subgraph Data["Persistencia y Colas"]
        PG[("PostgreSQL 16 (Multi-tenant + RLS)")]
        Redis[("Redis 7 (Colas ARQ + Cron + Pub/Sub)")]
    end

    WebApp --> API
    SlackUI <--> API
    LinearUI <--> API
    API --> Auth
    API --> Orch
    API --> WF
    API --> Approval
    Orch --> ConnLinear
    Orch --> ConnSlack
    Orch --> Redis
    WF --> Redis
    Redis --> Agent
    Agent --> LLM
    Agent --> Approval
    Agent --> MCP
    Agent --> ConnLinear
    Agent --> ConnOdoo
    Agent --> ConnGitHub
    Agent --> ConnSlack
    Approval --> Notif
    Agent --> Notif
    Notif --> Phone
    Notif --> GmailUI
    Notif --> SlackUI
    Notif --> WebApp
    API --> PG
    Agent --> PG
    Vault --> PG
```

### Flujo Principal: Creación de Tarea (Humano vs Agente IA) y Aprobación

```mermaid
sequenceDiagram
    actor User as Usuario (App Web)
    participant API as SistemAutomata API
    participant Linear as Linear API
    participant Slack as Slack API
    participant Worker as Agente IA (ARQ Worker)
    participant Ext as Odoo / GitHub / MCP
    participant Notif as Notificador (Push + Gmail + Slack)

    User->>API: Crear Tarea (título, contexto, asignado: Humano o Agente IA)
    API->>Linear: Crear Issue (añade etiqueta "ai-agent" SOLO si es Agente IA)
    Linear-->>API: linear_issue_id + url
    API->>Slack: Abrir mensaje/hilo vinculado en canal del equipo
    Slack-->>API: slack_channel_id + slack_thread_ts
    API-->>User: Tarea creada y sincronizada (SSE en tiempo real)

    alt Tarea asignada a Humano
        Note over API,Worker: Sin etiqueta IA -> Ningún agente puede tocar esta tarea
    else Tarea asignada a Agente IA
        API->>Worker: Encolar AgentRun (vinculado a linear_issue_id)
        Worker->>Linear: Verificar etiqueta IA activa y estado válido
        Worker->>Ext: Ejecutar herramientas READ (Odoo / GitHub / Linear)
        Ext-->>Worker: Datos recopilados
        Worker->>Worker: Planificar acción de escritura (WRITE_CRITICAL)
        Worker->>API: Pausar en WAITING_APPROVAL + guardar diff/payload
        API->>Notif: Enviar solicitud de aprobación (Web Push + Slack + Gmail)
        User->>API: Aprobar acción (desde App Web o botón en Slack)
        API->>Worker: Reanudar AgentRun con sello de aprobación auditado
        Worker->>Ext: Ejecutar escritura aprobada (ej. Draft PR o update Odoo)
        Worker->>Linear: Publicar resultado y actualizar estado
        Worker->>Slack: Publicar resumen en el hilo de la tarea
        Worker->>Notif: Notificar finalización (Teléfono + In-App + Slack)
    end
```

### Modelo de Datos Multi-Tenant (Entidades Principales)

```mermaid
erDiagram
    ORGANIZATIONS ||--o{ MEMBERSHIPS : has
    USERS ||--o{ MEMBERSHIPS : belongs_to
    USERS ||--o{ PUSH_SUBSCRIPTIONS : registers
    ORGANIZATIONS ||--o{ INTEGRATION_CREDENTIALS : owns
    ORGANIZATIONS ||--o{ MCP_SERVERS : configures
    ORGANIZATIONS ||--o{ LLM_CONFIGS : configures
    ORGANIZATIONS ||--o{ AGENT_PROFILES : defines
    ORGANIZATIONS ||--o{ TASKS : contains
    ORGANIZATIONS ||--o{ WORKFLOWS : contains
    TASKS ||--o{ AGENT_RUNS : triggers
    WORKFLOWS ||--o{ WORKFLOW_RUNS : executes
    AGENT_RUNS ||--o{ AGENT_STEPS : logs
    AGENT_RUNS ||--o{ APPROVAL_REQUESTS : pauses_for
    WORKFLOW_RUNS ||--o{ APPROVAL_REQUESTS : pauses_for
    ORGANIZATIONS ||--o{ NOTIFICATIONS : dispatches
    ORGANIZATIONS ||--o{ AUDIT_LOGS : records

    ORGANIZATIONS {
        uuid id PK
        string slug UK
        string name
        jsonb settings
        timestamp created_at
    }
    USERS {
        uuid id PK
        string email UK
        string password_hash
        string full_name
        jsonb notification_prefs
        timestamp created_at
    }
    MEMBERSHIPS {
        uuid id PK
        uuid org_id FK
        uuid user_id FK
        string role
        jsonb external_identities
    }
    TASKS {
        uuid id PK
        uuid org_id FK
        uuid created_by FK
        string title
        text description
        string assignee_type
        uuid assigned_user_id FK
        uuid agent_profile_id FK
        string status
        string linear_issue_id
        string linear_issue_url
        string slack_channel_id
        string slack_thread_ts
    }
    AGENT_RUNS {
        uuid id PK
        uuid org_id FK
        uuid task_id FK
        string linear_issue_id
        string status
        string llm_provider
        string llm_model
        jsonb context_state
        int prompt_tokens
        int completion_tokens
    }
    APPROVAL_REQUESTS {
        uuid id PK
        uuid org_id FK
        uuid agent_run_id FK
        uuid workflow_run_id FK
        string tool_name
        string risk_level
        jsonb proposed_payload
        string status
        uuid decided_by FK
        timestamp decided_at
    }
```

---

## Cambios Propuestos

El repositorio [SistemAutomata](file:///home/antigravity/rafaelwork1903-hash/SistemAutomata) se estructurará como un monorepo limpio y modular:

```text
SistemAutomata/
├── docker-compose.yml              # Orquestación local (postgres, redis, api, worker, web)
├── .env.example                    # Variables de entorno documentadas (VAPID, KEK, DB, etc.)
├── Makefile                        # Comandos rápidos (dev, test, migrate, lint, seed)
├── README.md                       # Guía de arranque, arquitectura y operación vía Slack/Linear/Web
├── backend/                        # HITO 1A — FastAPI + ARQ + Conectores + Agentes IA + MCP
│   ├── pyproject.toml
│   ├── Dockerfile
│   ├── alembic.ini
│   ├── alembic/versions/
│   ├── app/
│   │   ├── main.py                 # Entrypoint FastAPI, middlewares, SSE, CORS, lifespan
│   │   ├── core/                   # config.py, security.py, crypto.py (AES-256-GCM), rbac.py
│   │   ├── db/                     # session.py (RLS tenant context), base.py, models/
│   │   ├── schemas/                # Pydantic v2 DTOs (auth, orgs, tasks, workflows, agents, notifications)
│   │   ├── api/v1/                 # Routers REST + Webhooks + SSE
│   │   ├── connectors/             # linear.py, slack.py, github.py, odoo.py, gmail.py, webpush.py, http.py
│   │   ├── ai/                     # llm_router.py, mcp_bridge.py, tool_registry.py, agent_runtime.py, profiles.py
│   │   ├── workflows/              # dag_engine.py, node_executors.py, templates.py
│   │   ├── services/               # task_orchestrator.py, approval_service.py, notification_router.py, watchdog.py
│   │   └── workers/                # arq_worker.py (tareas async + cron watchdog)
│   └── tests/                      # Pruebas unitarias y de integración (pytest + mocks de APIs)
└── frontend/                       # HITO 1B — Next.js 15 + React Flow + PWA Web Push
    ├── package.json
    ├── Dockerfile
    ├── public/
    │   ├── manifest.webmanifest    # Manifiesto PWA instalable (Android / iOS)
    │   └── sw.js                   # Service Worker para notificaciones físicas Web Push
    └── src/
        ├── app/                    # Rutas App Router (login, dashboard, tasks, agents, workflows, approvals, settings)
        ├── components/             # UI modular, TaskCreatorModal, ApprovalCard, WorkflowCanvas (React Flow)
        ├── hooks/                  # useRealtimeEvents (SSE), usePushNotifications (VAPID), useOrg
        └── lib/                    # api-client.ts, types.ts
```

---

### Hito 1A — Infraestructura Base, Multi-Tenancy y Seguridad

#### [NEW] `docker-compose.yml`
Define 5 servicios reproducibles (`postgres:16-alpine`, `redis:7-alpine`, `api`, `worker`, `web`) con healthchecks, volúmenes persistentes y red interna aislada.

#### [NEW] `backend/app/core/crypto.py`
Implementa **cifrado de sobre (Envelope Encryption AES-256-GCM)** con derivación de clave por organización (`HKDF-SHA256(master_kek, salt=org_id)`), garantizando que las credenciales de Linear, Odoo, GitHub, Slack, Gmail y LLMs nunca se guarden en texto plano ni se filtren en logs o respuestas API.

#### [NEW] `backend/app/core/rbac.py` y `backend/app/db/session.py`
- Autenticación JWT (Access + Refresh Tokens con rotación) y contexto de organización activa (`X-Org-ID` o slug en URL).
- Roles estrictos por organización: `owner`, `admin`, `member`, `viewer`.
- Cada sesión de base de datos fija `SET LOCAL app.current_org_id = '<org_id>'` para activar **Row-Level Security (RLS)** en PostgreSQL como segunda línea de defensa sobre los filtros explícitos por `org_id`.

#### [NEW] `backend/app/db/models/`
Modelos SQLAlchemy 2.0 async + migración inicial Alembic cubriendo:
- `Organization`, `User`, `Membership` (incluyendo `external_identities`: `slack_user_id`, `linear_user_id`, `github_username`, `odoo_user_id`).
- `IntegrationCredential`, `LlmConfig`, `McpServerConfig`.
- `Task`, `AgentProfile`, `AgentRun`, `AgentStep`.
- `Workflow`, `WorkflowRun`, `WorkflowStepRun`.
- `ApprovalRequest`, `Notification`, `PushSubscription`, `AuditLog`.

---

### Hito 1A — Conectores Empresariales y Notificaciones

#### [NEW] `backend/app/connectors/linear.py`
- Cliente GraphQL async (`httpx`) para crear issues, resolver/crear etiquetas (ej. `ai-agent`, `agent:coder`, `agent:odoo`, `agent:reviewer`, `agent:report`), leer detalles/comentarios, actualizar estados y verificar si la etiqueta IA sigue vigente antes de cada paso del agente.
- Verificador de firma **HMAC-SHA256** para webhooks entrantes de Linear (`POST /api/v1/webhooks/linear/{org_slug}`).

#### [NEW] `backend/app/connectors/slack.py`
- Cliente async para Slack Web API: creación de tarjetas estructuradas en **Block Kit** al crearse una tarea, respuestas dentro del hilo (`thread_ts`), mensajes directos a usuarios y tarjetas de aprobación interactivas (`approve_action` / `reject_action`).
- Soporte completo de entrada con verificación de firma `X-Slack-Signature`:
  - Slash command `/automata` (permite crear tareas, pedir reportes o consultar estado desde Slack antes y después de tener la Web UI).
  - Interactivity endpoint (`POST /api/v1/webhooks/slack/interactions/{org_slug}`) para aprobar/rechazar acciones con un clic desde Slack.

#### [NEW] `backend/app/connectors/github.py`
- Cliente REST async (con soporte de Token/PAT y preparado para GitHub App):
  - `READ`: listar repos, explorar árbol de archivos, leer contenido de archivos, listar/inspeccionar PRs, obtener diffs y estado de checks/GitHub Actions.
  - `WRITE_SOFT` / `WRITE_CRITICAL`: publicar comentarios de revisión de PR, crear ramas, crear commits multi-archivo vía Git Data API y abrir **Draft Pull Requests**.
- Receptor de webhooks de GitHub (`HMAC-SHA256`) para eventos `pull_request` y `workflow_run` (detección de fallos CI y disparo automático del revisor de PRs).

#### [NEW] `backend/app/connectors/odoo.py`
- Conector universal **Odoo JSON-RPC / XML-RPC** compatible con Odoo 15–18 (Community, Enterprise, Odoo.sh y Odoo Online) usando URL, base de datos, usuario y API Key.
- Operaciones tipadas con clasificación de riesgo:
  - `READ`: `search_read`, `fields_get`, `read_group` (con límites de filas y lista blanca/negra opcional de modelos configurables por Admin).
  - `WRITE_CRITICAL`: `create`, `write` (siempre pasan por compuerta de aprobación humana salvo auto-aprobación explícita).

#### [NEW] `backend/app/connectors/gmail.py` y `backend/app/connectors/webpush.py`
- **Gmail:** Adaptador async SMTP (`aiosmtplib`) con App Password (configuración en minutos) bajo interfaz `EmailProvider` lista para extender a Gmail OAuth2 API. Plantillas HTML claras para alertas críticas, solicitudes de aprobación y reportes.
- **Web Push (Teléfono Físico):** Implementación RFC 8291 con `pywebpush` y llaves **VAPID** gestionadas en backend, enviando notificaciones nativas con título, cuerpo, badge, vibración y `click_action` directo a la tarjeta de aprobación o tarea en la PWA.

---

### Hito 1A — Capa Multi-LLM, Puente MCP y Runtime de Agentes IA

#### [NEW] `backend/app/ai/llm_router.py`
Interfaz unificada de chat + tool calling + conteo de tokens sobre 4 proveedores intercambiables por empresa, flujo o perfil de agente:
```python
class BaseLLMProvider(Protocol):
    async def complete(
        self,
        messages: list[LLMMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.2,
    ) -> LLMResponse: ...
```
- `GeminiProvider` (`google-genai`, proveedor por defecto recomendado)
- `OpenAIProvider` (`openai`, compatible con endpoints OpenAI-like)
- `AnthropicProvider` (`anthropic`)
- `OllamaProvider` (`httpx` contra instancia local/privada de Ollama)
- Fallback automático configurable si el proveedor principal responde con rate-limit o error transitorio.

#### [NEW] `backend/app/ai/tool_registry.py` y `backend/app/ai/mcp_bridge.py`
- **Registro Unificado de Herramientas:** Cada herramienta declara `name`, `description`, `input_schema` (Pydantic → JSON Schema), `risk_level` (`READ` | `WRITE_SOFT` | `WRITE_CRITICAL`) y handler async.
- **Puente Cliente MCP:** Usa el SDK oficial `mcp` para conectarse a servidores MCP configurados por cada organización (Streamable HTTP / SSE), descubre sus herramientas dinámicamente (`list_tools`) y las inyecta al agente con nivel de riesgo conservador (`WRITE_CRITICAL` por defecto salvo que el Admin marque una herramienta como `READ`).

#### [NEW] `backend/app/ai/agent_runtime.py` y `backend/app/ai/profiles.py`
Máquina de estados durable (`PENDING` → `VALIDATING_LINEAR` → `RUNNING` → `WAITING_APPROVAL` → `COMPLETED` | `FAILED` | `CANCELLED`):
1. **Validación estricta de contrato Linear:** Antes de iniciar y antes de reanudar tras una aprobación, verifica que el issue en Linear mantenga la etiqueta IA autorizada.
2. **Bucle ReAct controlado:** Límite configurable de pasos (`max_iterations`, presupuesto de tokens por corrida), registro de cada pensamiento/llamada/respuesta en `agent_steps` y emisión en tiempo real vía Redis Pub/Sub.
3. **Pausa y reanudación durable:** Si el modelo invoca una herramienta `WRITE_CRITICAL`, el runtime serializa el estado de conversación en `agent_runs.context_state`, crea un `ApprovalRequest`, dispara notificaciones (Teléfono + Slack + Gmail + In-App) y libera el worker hasta recibir decisión humana.
4. **5 Perfiles de Agente Preconfigurados:**
   - `coder` (`agent:coder`): lectura de repo GitHub, diseño técnico, generación de cambios y creación de rama + Draft PR tras aprobación.
   - `odoo_analyst` (`agent:odoo`): consultas analíticas y operaciones controladas en Odoo.
   - `pr_reviewer` (`agent:reviewer`): revisión de PRs de GitHub en contexto con el issue de Linear.
   - `watchdog` (`agent:watchdog`): detección de fallos de CI, tareas bloqueadas/vencidas y anomalías del sistema.
   - `reporter` (`agent:report`): resúmenes ejecutivos y reportes cruzados bajo demanda.

---

### Hito 1A — Motor de Flujos DAG, Orquestador de Tareas y Worker ARQ

#### [NEW] `backend/app/services/task_orchestrator.py`
Implementa el flujo central:
- Recibe creación de tarea (desde App Web o desde `/automata` en Slack).
- Crea issue en **Linear** añadiendo la etiqueta IA únicamente si `assignee_type == "ai_agent"`.
- Crea hilo en **Slack** con tarjeta vinculada al issue de Linear y enlace a SistemAutomata.
- Despacha automáticamente el `AgentRun` solo para tareas IA; las tareas humanas quedan protegidas y solo envían notificación al humano asignado.

#### [NEW] `backend/app/workflows/dag_engine.py` y `backend/app/workflows/templates.py`
- Ejecutor topológico de grafos DAG compatibles 1:1 con React Flow (`nodes`, `edges`), con soporte de interpolación de variables (`{{trigger.payload.title}}`), nodos condicionales, llamadas HTTP/Conectores/MCP, nodo `ai.agent`, nodo `human.approval` (pausa/reanudación durable) y nodo `notify.dispatch`.
- **5 Plantillas Iniciales Instalables en 1 Clic:**
  1. *Flujo Maestro de Tareas (Web → Linear + Slack → Agente IA)*
  2. *Revisión Inteligente de PRs en GitHub*
  3. *Agente Programador Controlado por Linear*
  4. *Reportes y Consultas Odoo bajo Demanda*
  5. *Centinela de Fallos CI y Bloqueos en Linear*

#### [NEW] `backend/app/workers/arq_worker.py`
Worker async de ARQ que ejecuta:
- `run_agent_job` / `resume_agent_job`
- `run_workflow_job` / `resume_workflow_job`
- `dispatch_notification_job` (con reintentos exponenciales por canal)
- Cron `watchdog_scan_job` (cada 15/30 min según configuración de cada empresa) para detectar CI roto, tareas bloqueadas o flujos fallidos.

---

### Hito 1B — App Web Interactiva Central + PWA Push + Constructor Visual

#### [NEW] `frontend/public/manifest.webmanifest` y `frontend/public/sw.js`
- Configuración PWA instalable en Android y iOS ("Agregar a pantalla de inicio").
- Service Worker que escucha eventos `push`, renderiza la notificación física del sistema operativo en el teléfono con vibración/icono y abre directamente la ruta exacta (`/approvals/:id` o `/tasks/:id`) al tocarla.

#### [NEW] `frontend/src/app/` (Vistas Principales de la Plataforma)
- **Centro de Mando y Tareas (`/dashboard`, `/tasks`):**
  - Botón prominente **"Nueva Tarea"** con selector claro **Humano vs Agente IA** (y perfil de agente), prioridad, proyecto/equipo y herramientas habilitadas.
  - Al crearla, muestra en vivo los enlaces creados por debajo (Issue de Linear + Hilo de Slack) y el stream de progreso del agente en tiempo real (SSE).
  - Panel de reportes rápidos a petición ("Pedir resumen de hoy / consultar Odoo / revisar PRs abiertos").
- **Bandeja de Notificaciones y Aprobaciones (`/approvals`, `/notifications`):**
  - Tarjetas claras con nivel de riesgo, vista previa del payload/diff exacto (ej. cambios de código propuestos o registro a escribir en Odoo) y botones de **Aprobar / Rechazar con comentario**.
  - Activación en 1 clic de **Notificaciones Push en este dispositivo** + botón **"Enviar notificación de prueba al teléfono / Gmail / Slack"**.
- **Inspector de Agentes IA (`/agents`):**
  - Lista de ejecuciones activas e históricas con línea de tiempo paso a paso (pensamiento, herramienta llamada, resultado, consumo de tokens, enlace a Linear/Slack) y botón de **Pausar / Cancelar**.
- **Estudio Visual de Flujos (`/workflows`, `/workflows/[id]`):**
  - Galería de plantillas listas para instalar + **Editor Visual Drag-and-Drop (`@xyflow/react`)** con paleta de nodos (Triggers, Linear, Odoo, GitHub, Slack, MCP, HTTP, Agente IA, Condición, Aprobación, Notificación), panel lateral de propiedades, validación de grafo y botón de ejecución de prueba.
- **Hub de Integraciones, LLMs y MCP (`/settings/integrations`, `/settings/org`, `/settings/profile`):**
  - Formularios guiados para configurar credenciales de empresa (Linear, Odoo, GitHub, Slack, Gmail, Gemini/OpenAI/Anthropic/Ollama y servidores MCP) con botón **"Probar Conexión"** y estado de salud.
  - Gestión de miembros y roles RBAC (`owner`, `admin`, `member`, `viewer`).
  - Perfil personal del usuario: vinculación de cuentas externas (`Slack`, `Linear`, `GitHub`, `Odoo`), Gmail de destino, dispositivos Push registrados y horarios silenciosos.

---

### Hoja de Ruta Post-Fase 1 (Visión Completa del Producto)

| Fase | Alcance Principal | Valor Añadido |
| :--- | :--- | :--- |
| **Fase 1A** | Backend SaaS multi-tenant, Vault, conectores (Linear, Odoo, GitHub, Slack, Gmail, Push), Multi-LLM, MCP, Agentes IA + Motor DAG operables desde **Slack y Linear** | Los agentes empiezan a trabajar de inmediato (incluyendo soporte al propio desarrollo del proyecto). |
| **Fase 1B** | App Web Next.js 15 central, creador de tareas Humano/IA, bandeja de aprobaciones, PWA con notificación física móvil y constructor visual React Flow | Interfaz interactiva unificada para cualquier usuario de empresa sin depender de configuraciones manuales. |
| **Fase 2** | **Sandbox Docker efímero** para el Agente Programador (clonar repo, correr tests/lint antes de abrir PR), flujos OAuth2 completos (Slack/GitHub/Google/Linear), DLQ de webhooks y digests programados | Autonomía verificada con pruebas automáticas y onboarding empresarial en 1 clic. |
| **Fase 3** | App móvil nativa/Expo opcional (FCM/APNs), SSO/SAML, cuotas/facturación por empresa, marketplace interno de plantillas y observabilidad OpenTelemetry | Escalabilidad comercial SaaS enterprise. |

---

## Preguntas Abiertas Menores (Opcionales antes de arrancar)

> [!NOTE]
> Podemos empezar **Hito 1A** en cuanto apruebes este plan. Solo dime si tienes alguna preferencia puntual sobre estos 2 puntos (de lo contrario aplicaré las opciones por defecto indicadas):
> 1. **Nombre de la etiqueta IA en Linear por defecto:** Propongo `ai-agent` (como interruptor maestro) + sub-etiquetas opcionales `agent:coder`, `agent:odoo`, `agent:reviewer`, `agent:report` (todo personalizable por empresa en Configuración).
> 2. **Modelo LLM por defecto al arrancar:** Propongo **Gemini (`gemini-2.5-flash` para operaciones rápidas/resúmenes y `gemini-2.5-pro` para programación/revisión de PRs)**, con soporte inmediato ya implementado para OpenAI, Anthropic y Ollama.

---

## Plan de Verificación

### Pruebas Automatizadas

Al completar **Hito 1A (Backend)**:
```bash
# Levantar dependencias (PostgreSQL + Redis)
docker compose up -d postgres redis

# Ejecutar migraciones Alembic
cd backend && alembic upgrade head

# Suite completa de pruebas unitarias e integración (multi-tenancy, RLS, cifrado Vault,
# contrato de etiqueta Linear, pausa/reanudación de aprobaciones, conectores mockeados,
# router multi-LLM, puente MCP y motor DAG)
cd backend && pytest -v --cov=app
```

Al completar **Hito 1B (Frontend + Integración E2E)**:
```bash
# Type-check, lint y build de producción Next.js
cd frontend && npm run lint && npm run typecheck && npm run build

# Pruebas unitarias de componentes (TaskCreator, WorkflowCanvas, ApprovalCard)
cd frontend && npm run test

# Levantamiento completo del stack en Docker
docker compose up --build -d
```

### Verificación Manual End-to-End

1. **Aislamiento Multi-Empresa:** Crear Organización A y Organización B; confirmar que credenciales, tareas, agentes y notificaciones de A son inaccesibles desde B.
2. **Separación Humano vs Agente IA:**
   - Crear una tarea asignada a **Humano** → verificar que se crea el issue en Linear **sin** etiqueta `ai-agent`, se abre el hilo en Slack y **ningún agente** se dispara.
   - Crear una tarea asignada a **Agente IA** → verificar issue en Linear **con** etiqueta `ai-agent`, hilo en Slack creado y arranque automático del agente.
3. **Aprobación Humana (Human-in-the-Loop) y Notificaciones Multicanal:**
   - Disparar una tarea que lea datos de **Odoo** (ejecución automática) y proponga crear/editar un registro o abrir un **Draft PR en GitHub** (pausa en `WAITING_APPROVAL`).
   - Confirmar llegada de la notificación en **teléfono físico (PWA Web Push)**, **Gmail** y **Slack** (con botones interactivos).
   - Aprobar desde Slack o desde la App Web y verificar reanudación, ejecución final, comentario en Linear, actualización en el hilo de Slack y registro en `audit_logs`.
4. **Control Directo desde Slack y Linear (Hito 1A):** Crear un issue en Linear con etiqueta `ai-agent` o usar `/automata` en Slack y verificar ciclo completo antes de usar la UI.
5. **Constructor Visual de Flujos (Hito 1B):** Instalar una plantilla en el estudio visual, modificar nodos/conexiones en el canvas drag-and-drop, guardar y ejecutar una corrida de prueba.
