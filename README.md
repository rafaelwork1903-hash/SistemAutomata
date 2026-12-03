# SistemAutomata

Plataforma **SaaS multi-empresa** de automatización operativa, notificaciones multicanal y orquestación de flujos de trabajo con agentes IA controlados por contrato en **Linear**.

## Capacidades Principales

- **Panel Operativo Central (App Web + PWA):** Creación de tareas (**Humano vs Agente IA**), bandeja de notificaciones y aprobaciones en tiempo real, inspector de ejecuciones de agentes y centro de reportes.
- **Constructor Visual de Flujos:** Editor drag-and-drop basado en nodos (`@xyflow/react`) + plantillas listas para conectar **Linear, Odoo, GitHub, Slack, Gmail, APIs HTTP y servidores MCP**.
- **Agentes IA Controlados por Linear:** Los agentes únicamente ejecutan tareas que portan la etiqueta autorizada en Linear (protegiendo las tareas asignadas a humanos), con compuerta **Human-in-the-Loop** para acciones críticas.
- **Capa Multi-LLM Agnóstica + MCP:** Soporte intercambiable para **Gemini, OpenAI, Anthropic y Ollama**, más puente **Model Context Protocol (MCP)** por organización.
- **Notificaciones Multicanal:** Notificación física en teléfono (**PWA Web Push VAPID**), **Gmail**, **Slack** interactivo y bandeja in-app (SSE).

## Estructura del Repositorio

```text
SistemAutomata/
├── backend/    # Hito 1A: FastAPI, SQLAlchemy async + RLS, ARQ worker, conectores, LLM/MCP y motor DAG
├── frontend/   # Hito 1B: Next.js 15, React Flow, PWA Web Push y centro operativo
├── docker-compose.yml
├── Makefile
└── .env.example
```

## Inicio Rápido

1. Copia `.env.example` a `.env` y completa tus claves locales.
2. Levanta la infraestructura con `make up`.
3. Aplica migraciones con `make migrate`.
