---
name: frontend-hito-verification
description: >-
  Checklist and technical guardrails for developing, auditing, and verifying
  Next.js 15 frontend milestones in SistemAutomata against the FastAPI backend.
  Use this skill whenever implementing, modifying, or reviewing frontend pages,
  API client methods, React Flow workflows, auth context, SSE/Web Push hooks,
  or before declaring a frontend milestone complete.
---

# Verificación de Frontend — SistemAutomata

> **Prerrequisito obligatorio:** Antes de implementar o modificar cualquier código de frontend (HTML, CSS, componentes React/Next.js o JS de cliente), **DEBES activar y seguir la skill `modern-web-guidance` (`/modern-web-guidance`)** según la regla establecida en `AGENTS.md`.

Usa este runbook para evitar los errores recurrentes detectados en la auditoría del Hito 1B.

## 1. Contrato API Frontend ↔ Backend (FastAPI)

Antes de agregar o modificar llamadas en `frontend/src/lib/api-client.ts`, verifica la firma real en `backend/app/api/v1/*.py` y `backend/app/schemas/*.py`:

- **Query params vs JSON body en FastAPI:**
  - Los parámetros escalares o `Query(...)` sin modelo Pydantic (`BaseModel`) se envían en la **query string**, NO en el cuerpo JSON:
    - `POST /api/v1/auth/me/select-org?org_id=<uuid>` (no `/auth/select-org`, no JSON body).
    - `POST /api/v1/tasks/{task_id}/authorize-agent?authorized=<bool>`.
    - `POST /api/v1/tasks/{task_id}/notify?channels=in_app&channels=push`.
  - Los parámetros con `BaseModel` sí van en JSON body:
    - `POST /api/v1/auth/refresh` requiere `{ "refresh_token": "<token>" }`.
    - `POST /api/v1/approvals/{id}/decide` requiere `{ "approve": true|false, "note": "..." }`.
- **No inventar endpoints:** solo llamar rutas existentes en `backend/app/api/v1/`. Por ejemplo, `events.py` solo expone `GET /api/v1/events` (SSE), no existe `POST /api/v1/events/publish`.
- **Tipado estricto:** devolver tipos de `frontend/src/lib/types.ts` en `api-client.ts` en lugar de `unknown` / `any`.

## 2. Reglas de React, Auth y Layout

- **Nunca llamar `setState` durante el render:**
  - Prohibido: `if (authError) setError(authError);` dentro del cuerpo del componente (provoca loop infinito `Too many re-renders`).
  - Correcto: derivar en render (`const displayError = localError || authError;`).
- **Tokens reactivos en `AuthContext`:**
  - Nunca memorizar `getTokens()` con `useMemo(..., [])` porque nunca se actualiza tras `login`, `register` o `selectOrganization`. Mantener tokens en `useState` sincronizado.
  - Al cargar sesión (`loadMe`), obtener la organización activa con `api.currentOrganization()` (no adivinar por `slug`).
  - En páginas operativas, recargar datos cuando cambie `currentOrganization?.id`.
- **Layout operativo (`(operativo)/layout.tsx` y `Sidebar.tsx`):**
  - Proteger rutas privadas: si `!loading && !user`, redirigir con `router.replace("/login")`.
  - Si `Sidebar` es `fixed w-64`, el contenedor principal **debe** tener `md:pl-64` y soporte de drawer móvil (`open`/`onClose`) para no solapar el contenido.
  - Incluir en la navegación del sidebar **todas** las secciones implementadas (incluido `/settings/integrations`, `/settings/org`, `/settings/profile`).
  - No dejar botones sin `onClick`, `<select>` con `onChange={() => {}}`, ni editores/modales sin disparador que abra su estado (`INC-009`).
  - **Navegación interna:** usar siempre `router.push(...)` o `<Link>` — **nunca `window.location.href`**, porque los JWT viven solo en memoria y una recarga completa cierra la sesión (`INC-009`).
  - **Campos JSONB dinámicos:** contrastar siempre claves como `token_usage` (`input_tokens`/`output_tokens`) contra `backend/app/` y validar `typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)` en editores JSON (`INC-009`).
  - **Canales independientes de Web Push:** nunca anidar controles de `in_app`/`email`/`slack` dentro de `push.supported` (`INC-009`).

## 3. React Flow (`@xyflow/react`)

- **Provider obligatorio:** si se usa `useReactFlow()`, envolver siempre el árbol en `<ReactFlowProvider>`. Preferir `useNodesState` y `useEdgesState` para mantener una única fuente de verdad del estado del canvas.
- **Transformación al schema del backend:** el backend (`WorkflowDefinition`) exige:
  - Nodos: `{ id, type, label, config, position: { x, y } }` (NO el objeto crudo de React Flow con `data.label`).
  - Aristas: `{ source, target, branch }`.
- Usar `pointer-events-none` en overlays vacíos sobre el canvas.

## 4. Tiempo real (SSE) y Web Push (PWA)

- **SSE autenticado (`useRealtimeEvents.ts`):** `EventSource` nativo no soporta headers `Authorization: Bearer`. Usar `fetch` con `Accept: text/event-stream` + `ReadableStream` + reconexión con backoff exponencial y `AbortController` en cleanup.
- **Web Push (`usePushNotifications.ts`):**
  - Registrar explícitamente `/sw.js`.
  - **Nunca** llamar `Notification.requestPermission()` automáticamente en `useEffect` al montar (los navegadores lo bloquean sin gesto del usuario y falla con 401 si no hay sesión).
  - Validar que `NEXT_PUBLIC_VAPID_PUBLIC_KEY` esté configurada antes de suscribir.

## 5. Checklist obligatorio antes de cerrar el hito

1. Verificar que no queden archivos stub de 1 línea en `frontend/src/hooks/`, `frontend/src/components/` o `frontend/src/lib/`.
2. Eliminar directorios vacíos heredados de reestructuraciones de rutas.
3. Ejecutar y confirmar salida limpia (0 errores, 0 warnings):
   ```bash
   cd frontend
   npm run typecheck
   npm run lint
   npm run build
   ```
4. Revisar `git status` para asegurar que no hay archivos generados sin ignorar (`*.tsbuildinfo`, `next-env.d.ts`).
5. Actualizar `docs/PROJECT_STATUS.md` (y `docs/LESSONS_LEARNED.md` si se detectaron nuevos errores) con el avance, verificaciones y pendientes.
