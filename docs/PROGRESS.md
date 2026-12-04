# Estado y Bitácora del Proyecto — SistemAutomata

> **Fuente de verdad para todos los agentes.** Lee este documento al empezar cualquier sesión y actualízalo al terminar tu trabajo (ver regla en `AGENTS.md`).

---

## Resumen de Ramas y Entorno

| Rama | Estado | Contenido |
| :--- | :--- | :--- |
| `main` | Base inicial (`05cb0d6`) | Scaffold inicial del monorepo |
| `dsh-403a5583-f7de` | Rama de trabajo previa | Hito 1A (backend) + commits iniciales de Hito 1B |
| `feat/hito-1b-frontend` | Rama lista para PR en GitHub | Hito 1A + Hito 1B (frontend auditado y corregido) + reglas (`AGENTS.md`), skill y `docs/PROGRESS.md` |

---

## Mapa de Hitos

| Hito | Alcance | Estado | Notas / Verificación |
| :--- | :--- | :--- | :--- |
| **Hito 0** | Scaffold del monorepo (`backend/`, `frontend/`, `docker-compose.yml`, `Makefile`) | Completado | Commit `05cb0d6` |
| **Hito 1A** | Backend multi-tenant: FastAPI, SQLAlchemy async + RLS (12 políticas), Alembic, bóveda AES-256-GCM, JWT + RBAC, ARQ worker, conectores (Linear, GitHub, Slack, Gmail, Odoo, HTTP, Web Push), Multi-LLM + MCP, motor DAG, 4 plantillas, API v1 completa | Completado | Commit `d7fe99b` — 64 tests passing, `ruff` limpio |
| **Hito 1B** | Frontend operativo: Next.js 15, App Router, AuthContext, layout responsivo, Dashboard, Tareas (Humano vs Agente IA), Agentes IA, Aprobaciones HITL, Notificaciones + PWA Web Push + SSE, Constructor visual DAG (`@xyflow/react`), Configuración (Integraciones, Organización, Perfil) | Completado (auditado y corregido) | `typecheck`, `lint` (0 errores / 0 warnings) y `next build` verificados |
| **Hito 2** | Integración E2E en vivo (backend + frontend + Postgres/Redis), edición de perfil (`PATCH /api/v1/auth/me`), inspector de pasos de agente y configuración por nodo en React Flow, tests E2E (Playwright/Vitest) | Pendiente | Siguiente fase recomendada |
| **Hito 3** | Despliegue, observabilidad, hardening de producción y merge a `main` | Pendiente | — |

---

## Qué Falta por Hacer (Backlog Priorizado)

1. **Merge de integración:** Revisar y fusionar `dsh-403a5583-f7de` en `main` cuando el usuario lo apruebe.
2. **Pruebas E2E en vivo (Docker Compose):** Levantar `make up && make migrate`, probar flujo completo registro → login → crear tarea → autorizar agente → aprobación HITL → notificación SSE → constructor y ejecución de workflow.
3. **Edición de perfil en backend:** Implementar `PATCH /api/v1/auth/me` en `backend/app/api/v1/auth.py` y conectarlo en `frontend/src/app/(operativo)/settings/profile/page.tsx`.
4. **Editor de propiedades de nodos en React Flow:** Permitir configurar `label`, `config` y etiquetas de ramas (`branch`) por nodo/arista en `frontend/src/app/(operativo)/workflows/page.tsx`, además de editar flujos existentes.
5. **Inspector de ejecuciones de agentes:** Vista de detalle `/agents/[id]` para ver el ledger de pasos (`thought`, `action`, `observation`, `tool_call`, `output`) y uso de tokens.
6. **Tests automatizados de frontend:** Añadir suite de tests unitarios (Vitest) y E2E (Playwright) para flujos críticos.
7. **Limpieza menor en backend:** Eliminar `backend/sistemautomata_backend.egg-info/` del tracking de git (ya agregado a `.gitignore`).

---

## Bitácora de Avances

### 2026-12-04 — Auditoría y corrección completa del Hito 1B + Reglas y Skill
- **Rama:** `dsh-403a5583-f7de` (worktree `.agents/worktrees/dsh-403a5583-f7de`)
- **Errores detectados y corregidos en Hito 1B:**
  1. **Loop infinito en Login/Register:** eliminado `if (authError) setError(authError)` ejecutado durante el render en `login/page.tsx` y `register/page.tsx`.
  2. **Crash fatal en `/workflows`:** `useReactFlow()` se invocaba sin `<ReactFlowProvider>` y con estado duplicado; migrado a `ReactFlowProvider` + `useNodesState`/`useEdgesState`, mapeo de nodos/aristas al schema `WorkflowDefinition` del backend, campo de nombre y enlaces a `/workflows/[id]`.
  3. **Contratos API corregidos en `api-client.ts`:**
     - `selectOrganization`: corregido a `POST /api/v1/auth/me/select-org?org_id=...` (antes `/auth/select-org` con body).
     - `refresh`: ahora envía `{ refresh_token }` en el body.
     - `authorizeAgent`: corregido a query param `?authorized=...`.
     - `notifyAssignee`: corregido a query params `?channels=...`.
     - Eliminado `publishEvent` (endpoint inexistente en backend) y añadidos tipos estrictos.
  4. **`AuthContext.tsx`:** tokens movidos a `useState` reactivo (antes `useMemo(..., [])`), `currentOrganization` cargada vía `api.currentOrganization()`, dependencias de hooks corregidas.
  5. **Layout y navegación (`(operativo)/layout.tsx` y `Sidebar.tsx`):** agregado `md:pl-64` para evitar solapamiento del sidebar fijo, drawer móvil funcional, auth guard con redirect a `/login`, enlaces a `/settings/{integrations,org,profile}` y logout con redirect.
  6. **Hooks implementados:** `useRealtimeEvents.ts` (SSE autenticado con `fetch` + `ReadableStream` y reconexión), `useOrg.ts`, y `usePushNotifications.ts` (registro de `/sw.js`, sin auto-prompt en mount, validación de `NEXT_PUBLIC_VAPID_PUBLIC_KEY`).
  7. **Correcciones en páginas:** conteo real de prioridades en `dashboard/page.tsx`, modal de autorización/revocación corregido en `tasks/page.tsx`, redirect tras eliminar en `workflows/[id]/page.tsx`, inputs bloqueados fuera de modo edición en `settings/org/page.tsx`, eliminado `let setRefreshKeyDummy` (error de ESLint) en `settings/profile/page.tsx`.
  8. **Higiene:** eliminados directorios vacíos heredados en `frontend/src/app/`, actualizado `.gitignore` (`*.tsbuildinfo`, `frontend/next-env.d.ts`, `*.egg-info/`).
- **Documentación y automatización creada:**
  - `AGENTS.md`: regla obligatoria de documentación de avances y verificación por hito.
  - `.agents/skills/frontend-hito-verification/SKILL.md`: skill con guardrails y checklist para frontend.
  - `docs/PROGRESS.md`: este documento vivo de seguimiento.

### 2026-12-03 — Hito 1A (Backend multi-tenant)
- **Commit:** `d7fe99b` en `dsh-403a5583-f7de`.
- Implementación completa del backend FastAPI + RLS + ARQ + conectores + Multi-LLM/MCP + DAG engine + 64 tests pasando.
