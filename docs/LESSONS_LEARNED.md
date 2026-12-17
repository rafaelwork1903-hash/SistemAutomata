# Lecciones Aprendidas y Prevención de Errores — SistemAutomata

> **Regla:** Cada vez que un agente cometa o detecte un error (de código, arquitectura, despliegue, pruebas o flujo Git), debe registrarlo aquí con su causa raíz y la regla preventiva correspondiente.

---

## INC-001 — Trabajo no sincronizado o sin verificar en GitHub (2026-12-03)

- **Síntoma:** Se solicitó revisar avances antes de que la rama/PR fuera fusionada y documentada en `docs/PROJECT_STATUS.md`.
- **Regla preventiva obligatoria:**
  1. Ningún agente puede dar una tarea por finalizada sin ejecutar y verificar `git push` (confirmando el commit SHA y la rama remota o URL del PR).
  2. Toda entrega debe actualizar `docs/PROJECT_STATUS.md` con el commit SHA, archivos modificados y resultado exacto de tests/linters.
  3. Al iniciar cualquier sesión, ejecutar primero `git fetch --all --prune && git log -n 10 --oneline`.

---

## INC-002 —  Sombreado del builtin `list` en clases de servicio (`TypeError` al importar) (2026-12-03)

- **Síntoma:** `pytest` falló en fase de colección con `TypeError: 'function' object is not subscriptable` en `TaskOrchestrator.agent_runs -> list[AgentRun]` porque la misma clase definía `async def list(...)` sin `from __future__ import annotations`.
- **Causa raíz:** En Python 3.12 sin evaluación diferida de anotaciones, un método llamado `list` dentro del cuerpo de una clase sombrea el tipo builtin `list` para las anotaciones declaradas más abajo.
- **Regla preventiva obligatoria:**
  1. Incluir `from __future__ import annotations` en cualquier módulo de servicio que defina métodos con nombres de builtins (`list`, `dict`, `set`, `type`) o evitar esos nombres (`list_tasks`, `list_approvals`).
  2. Correr `ruff check . && pytest -v` completo (incluyendo colección de todos los módulos) antes de hacer commit.

---

## INC-003 — Artefactos de build (`*.egg-info/`) subidos a Git y errores de `ruff` en migraciones (2026-12-03)

- **Síntoma:** `backend/sistemautomata_backend.egg-info/` fue commiteado en el PR #1 y `alembic/env.py` + `alembic/versions/0001_initial_schema.py` fallaban `ruff check .` (I001 imports desordenados).
- **Regla preventiva obligatoria:**
  1. Revisar siempre `git status` antes de `git add` (nunca usar `git add -A` a ciegas sin inspeccionar).
  2. Ejecutar `ruff check .` sobre todo `backend/` (incluyendo `alembic/` y `tests/`) y exigir 0 errores antes del push.

---

## INC-004 — Contexto RLS faltante en endpoints públicos/auth y webhooks (2026-12-03)

- **Síntoma:**
  - En `api/v1/auth.py` (`login` y `refresh`), se consultaba `Membership` sin llamar previamente a `await set_rls_user(session, str(user.id))`.
  - En `api/v1/webhooks.py`, `linear_webhook` consultaba `Integration` antes de llamar `set_rls_org(session, org_id)`, y `trigger_workflow` no llamaba `set_rls_org` antes de crear `WorkflowRun`.
- **Causa raíz:** Bajo el rol no-superusuario `sistemautomata_app` con `FORCE ROW LEVEL SECURITY`, cualquier consulta sobre tablas protegidas sin fijar primero `app.current_org_id` o `app.current_user_id` devuelve 0 filas silenciosamente.
- **Regla preventiva obligatoria:**
  1. Antes de cualquier consulta o escritura en tablas RLS, invocar siempre `set_rls_org` o `set_rls_user` dentro de la misma transacción.
  2. En endpoints autenticados, además del RLS de PostgreSQL, filtrar explícitamente por `Model.org_id == context.org_id` (defensa en profundidad).

---

## INC-005 — Brechas de RBAC, revalidación de etiqueta Linear y SSRF (2026-12-03)

- **Síntoma:**
  - `require_member` en `api/deps.py` apuntaba a `get_tenant_context` (permitiendo a `VIEWER` actuar como `MEMBER`).
  - `create_integration` / `update_integration` / `delete_integration` no exigían `require_admin`, y `update_integration` validaba nombres en mayúscula del enum en lugar de sus valores (`connected`, `error`, etc.).
  - `AgentRuntime.resume_run` no revalidaba `task.agent_label_authorized` tras una pausa de aprobación.
  - `GenericHTTPConnector._validate_url` no bloqueaba `localhost`, `127.0.0.1`, `169.254.169.254` ni rangos privados RFC 1918 (riesgo SSRF).
  - `OdooConnector` tenía un typo (`settings.odo_api_timeout_seconds` en lugar de `odoo_api_timeout_seconds`) y no desempaquetaba `payload["result"]` de JSON-RPC 2.0.
  - `api/v1/approvals.py` podía lanzar `UnboundLocalError` si fallaba la reanudación tras registrar la decisión; `workers/arq_worker.py` pasaba `user_id=None` a `NotificationRouter`.
- **Regla preventiva obligatoria:**
  1. Verificar RBAC explícito en todo endpoint mutador (`require_member` para operaciones de equipo, `require_admin` para credenciales/integraciones/miembros).
  2. Revalidar siempre el contrato de etiqueta Linear tanto al iniciar (`start_run`) como al reanudar (`resume_run`).
  3. Todo conector HTTP genérico o MCP remoto debe validar contra SSRF y todo conector JSON-RPC/GraphQL debe tener tests unitarios de parseo de respuesta y timeouts.

---

## INC-006 — Errores de contrato API, crashes React/React Flow y lint roto en Hito 1B (2026-12-04)

- **Síntoma:**
  - `login/page.tsx` y `register/page.tsx` llamaban `setState` incondicionalmente durante el render (`if (authError) setError(authError)`), provocando loop infinito ante cualquier error.
  - `workflows/page.tsx` invocaba `useReactFlow()` sin `<ReactFlowProvider>` (crash inmediato) y enviaba nodos de React Flow sin mapear a `WorkflowDefinition`.
  - `api-client.ts` tenía contratos incorrectos frente a FastAPI: `POST /api/v1/auth/select-org` en lugar de `/api/v1/auth/me/select-org?org_id=...`, `refresh` sin `{ refresh_token }`, `authorizeAgent` y `notifyAssignee` enviando JSON body en lugar de query params, y `events/publish` inexistente.
  - `AuthContext` congelaba los tokens en `useMemo(..., [])`; `Sidebar` fijo (`w-64`) solapaba el contenido por falta de `md:pl-64`; `(operativo)/layout.tsx` carecía de auth guard; `useRealtimeEvents.ts` y `useOrg.ts` quedaron como stubs de 1 línea; `npm run lint` fallaba (`prefer-const` y >30 warnings).
- **Regla preventiva obligatoria:**
  1. Consultar siempre el skill `.agents/skills/frontend-hito-verification/SKILL.md` antes de implementar o cerrar cambios en `frontend/`.
  2. Validar cada método de `api-client.ts` contra la firma real de `backend/app/api/v1/*.py` y `backend/app/schemas/*.py` (distinguir query params de modelos Pydantic).
  3. Ejecutar `cd frontend && npm run typecheck && npm run lint && npm run build` exigiendo 0 errores y 0 warnings antes de commitear y hacer push.

---

## INC-007 — Kwarg `metadata` en `Task(...)` y resolución parcial de plantillas DAG (2026-12-09)

- **Síntoma:**
  - `node_create_task` en `backend/app/workflows/node_executors.py` instanciaba `Task(..., metadata={"source": "workflow"})` cuando el atributo ORM se llama `metadata_` (columna `"metadata"`), lo que habría fallado al ejecutar el nodo `create_task`.
  - `_resolve_ref` en `node_executors.py` solo resolvía cadenas exactas `"{{...}}"`, dejando sin interpolar textos mixtos como `"🚨 {{input.title}}"` o alias cortos `"{{format.text}}"` presentes en `templates.py`.
- **Regla preventiva obligatoria:**
  1. En el modelo `Task`, usar siempre `metadata_={...}` al instanciar el ORM en servicios o nodos de workflow.
  2. Toda nueva plantilla en `workflows/templates.py` debe probarse con `NodeExecutorRegistry` verificando tanto interpolación parcial como referencias entre nodos.

---

## INC-008 — Repositorio Git SHA-256 falla con `actions/checkout@v4` en CI (2026-12-09)

- **Síntoma:** En el PR #4, `actions/checkout@v4` falló con `fatal: couldn't find remote ref <sha256>` (código 128) al intentar hacer `fetch` de refs SHA-256 de 64 caracteres.
- **Causa raíz:** El repositorio usa `extensions.objectformat=sha256`, y `actions/checkout@v4` inicializa el repo local en SHA-1. El soporte nativo para SHA-256 se añadió en `actions/checkout@v6` (`v6.0.3+`).
- **Regla preventiva obligatoria:**
  1. Usar siempre `actions/checkout@v6` (o superior) en cualquier workflow bajo `.github/workflows/`.

---

## INC-009 — Bugs funcionales silenciosos en Frontend de Hito 1C PR B (2026-12-14)

- **Síntoma:** Aunque `npm run typecheck`, `npm run lint` y `npm run build` pasaron con 0 errores/warnings, la auditoría manual de código detectó 6 bugs funcionales reales:
  1. `tasks/page.tsx` navegaba con `window.location.href = '/agents/' + run.id`. Como los tokens JWT viven **solo en memoria** (`api-client.ts`), recargar la página destruye la sesión y expulsa al usuario a `/login`.
  2. `tasks/page.tsx` dejaba el `<select>` de perfil con `onChange={() => {}}`, el `<textarea>` de objetivo en `readOnly`, enviaba `provider: undefined, model: undefined`, y renderizaba un `$` literal en JSX (`&#39;${execTask.title}&#39;`).
  3. `workflows/[id]/page.tsx` implementaba el formulario de edición de nodo (`nodeEditId`) pero **ningún botón llamaba jamás a `setNodeEditId(node.id)`** (código muerto inalcanzable); además `loadSelectedRun` descartaba el objeto `run` devuelto por `api.getWorkflowRun(runId)` y `JSON.parse` aceptaba arrays/primitivos como `config`.
  4. `agents/[id]/page.tsx` leía `tokenUsage.prompt_tokens` / `completion_tokens` en lugar de `input_tokens` / `output_tokens` (que es lo que escribe `agent_runtime.py`), usaba `React.ComponentType<any>` y no mapeaba el estado `succeeded`.
  5. `settings/profile/page.tsx` anidaba todo el panel de **"Enviar notificación de prueba"** (`in_app`, `email`, `slack`, `push`) dentro de `{push.supported ? ... : ...}`, bloqueando probar `in_app`/`email`/`slack` si el navegador no soporta Web Push, y permitía enviar con 0 canales seleccionados.
- **Regla preventiva obligatoria:**
  1. **Nunca usar `window.location.href` para navegación interna en Next.js:** usar siempre `useRouter().push(...)` o `<Link href="...">` para no perder los tokens JWT en memoria.
  2. **Verificar que cada estado/modal/editor tiene su disparador cableado:** confirmar explícitamente dónde se invoca cada `setX(...)` con valores no nulos y que cada `<select>`/`<input>`/`<textarea>` actualiza estado y se envía al payload real del API.
  3. **Contrastar claves JSON dinámicas (`JSONB`) contra el backend:** antes de leer claves como `token_usage`, `output` o `metadata` en frontend, revisar exactamente qué llaves escribe el backend Python.
  4. **No anidar capacidades independientes detrás de `push.supported`:** el envío de pruebas `in_app`/`email`/`slack` debe renderizarse siempre, independientemente del soporte Web Push del navegador.
  5. **Validar objetos JSON estrictamente:** tras `JSON.parse`, comprobar `typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)`.

---

## INC-010 — Commit roto en `main`, 19 errores Ruff, brecha RBAC y entrega incompleta en Fase 2A (2026-12-14)

- **Síntoma:** El commit `a34ef58` (`"webhook"`) fue subido directamente a `origin/main` sin pasar `ruff`/`pytest` y dejó Fase 2A a la mitad:
  1. `backend/app/api/v1/webhooks.py` borró accidentalmente `_verify_github_signature` (rompiendo la colección de `pytest` con `ImportError`), dejó variables sin definir (`raw_payload` en `slack_interactions` e `integration` en `_handle_github`), capturaba `payload=None` en la DLQ sin hacer `await session.commit()` y ejecutaba `record_audit` en un bloque `finally:` incluso tras fallo de DB.
  2. `backend/app/api/v1/dlq.py` importaba `require_admin` pero usaba `Depends(get_tenant_context)` en los 3 endpoints (repitiendo `INC-005`: cualquier `VIEWER`/`MEMBER` podía leer/reintentar/borrar la DLQ), e importaba funciones inexistentes (`_handle_linear`, `_handle_trigger_workflow`) con firmas incompatibles.
  3. Toda la segunda mitad del checklist de Fase 2A (Partes 3 y 4: `DigestService`, crons ARQ, `POST /api/v1/orgs/digest/send`, tests unitarios/E2E y actualización de `docs/PROJECT_STATUS.md`) quedó sin implementar.
- **Regla preventiva obligatoria:**
  1. **Nunca hacer commit ni push sin correr antes** `cd backend && .venv/bin/ruff check . && .venv/bin/pytest tests/unit -v && .venv/bin/pytest tests/integration --collect-only` exigiendo **0 errores**.
  2. **Nunca pushear código de feature directo a `main`:** trabajar siempre en la rama indicada en `docs/PROJECT_STATUS.md`, usar Conventional Commits (`feat:`, `fix:`, `docs:`) y abrir PR.
  3. **Verificar RBAC en cada endpoint nuevo:** si un endpoint es administrativo (como `/webhooks/dlq` o `/orgs/digest/send`), confirmar que la firma usa `Depends(require_admin)` — nunca `get_tenant_context`.
  4. **Verificar contratos de replay y persistencia DLQ:** guardar siempre el payload real sanitizado, ejecutar `await session.commit()` después de capturar el fallo y compartir una única función de replay (`replay_webhook_delivery`) con firmas verificadas.
  5. **No marcar una tarea como terminada hasta completar el 100% del checklist** (incluyendo tests y actualización de `docs/PROJECT_STATUS.md`).

---

## INC-011 — JSONB anidado, filtros RLS y timestamps aproximados en digests (2026-12-14)

- **Síntoma:** Al implementar los digests de Fase 2A aparecieron tres trampas no obvias:
  1. `Organization.settings` es `JSONB` plano, sin `MutableDict`; mutar `org.settings["digest"]["last_sent_at"]` en memoria puede no persistir el cambio.
  2. `PATCH /api/v1/orgs/current` hace merge superficial de `settings`, por lo que enviar `{"digest": {...}}` reemplaza toda la configuración previa de `digest` y no conserva `enabled`, `frequency` o `channels` no incluidos.
  3. Las métricas de estado no tienen timestamp específico de transición (`blocked_at`, `dead_lettered_at`); `updated_at` solo es una aproximación y puede cambiar por ediciones ajenas al estado.
- **Causa raíz:** SQLAlchemy no rastrea mutaciones anidadas de `JSONB` sin un tipo mutable; el DTO de organización permite cualquier subestructura JSON; y los modelos de estado existentes carecen de eventos de transición auditables.
- **Regla preventiva obligatoria:**
  1. Para actualizar configuración JSONB anidada, copiar el subobjeto, modificar la copia y **asignar un nuevo diccionario de primer nivel** (`org.settings = {**org.settings, "digest": updated}`), nunca mutar el dict anidado in situ.
  2. Al enviar `settings.digest` mediante API, incluir siempre el objeto anidado completo y documentar que el merge es superficial.
  3. En consultas sobre tablas RLS, añadir siempre `org_id` explícito además del contexto de sesión (se corrigió el filtro de `PushSubscription` para incluir `org_id`).
  4. Para métricas sin timestamp de transición, documentar y probar que `updated_at` es una aproximación; no presentarlas como eventos exactos.

---

## INC-012 — `WorkerSettings.timezone` en ARQ requiere `datetime.tzinfo` (`UTC`), no string `"UTC"` (2026-12-15)

- **Síntoma:** En `backend/app/workers/arq_worker.py` (commit `4551bff`) se declaró `timezone = "UTC"` (cadena de texto) y el test unitario solo comprobaba `assert WorkerSettings.timezone == "UTC"`. Aunque `create_worker(WorkerSettings)` no falla en el constructor, al arrancar el scheduler cron (`Worker.run_cron`), ARQ ejecuta `datetime.now(tz=self.timezone)` y revienta con `TypeError: tzinfo argument must be None or of a tzinfo subclass, not type 'str'`.
- **Causa raíz:** La firma de `arq.worker.Worker.__init__` espera `timezone: Optional[datetime.timezone] = None` (un objeto `tzinfo` como `datetime.UTC` o `ZoneInfo(...)`), no un `str`. El test solo inspeccionaba el atributo de clase sin ejercitar `create_worker(WorkerSettings)` ni `cron_job.calculate_next(datetime.now(tz=worker.timezone))`.
- **Regla preventiva obligatoria:**
  1. Configurar siempre `WorkerSettings.timezone = UTC` (objeto `datetime.timezone`, nunca string `"UTC"`).
  2. Cuando se agreguen o modifiquen crons en `WorkerSettings`, instanciar `worker = create_worker(WorkerSettings)` en el test unitario y verificar que `datetime.now(tz=worker.timezone)` y `cron_job.calculate_next(now)` funcionan sin excepciones.

---

## INC-013 — `MissingGreenlet` tras `await session.rollback()` al leer atributos ORM y `endpoint_path` sin prefijo `/api/v1` (2026-12-15)

- **Síntoma:** En CI (PostgreSQL 16 real), `test_github_failure_captures_dlq_and_manual_retry_is_audited` falló con `sqlalchemy.exc.MissingGreenlet: greenlet_spawn has not been called; can't call await_() here`. Además, las rutas de webhook guardaban `endpoint_path` sin prefijo `/api/v1` (`f"/webhooks/..."`) mientras la ruta HTTP real y los tests esperaban `/api/v1/webhooks/...`.
- **Causa raíz:** En SQLAlchemy async, `expire_on_commit=False` **NO** evita que `await session.rollback()` expire todos los atributos de las instancias ORM cargadas en la sesión (`org`, `workflow`, `integration`). Al acceder inmediatamente a `org.id` o `workflow.org_id` dentro del `except:` tras `await session.rollback()`, SQLAlchemy intenta un lazy-refresh síncrono y lanza `MissingGreenlet`.
- **Regla preventiva obligatoria:**
  1. **Cachear siempre los IDs escalares (`org_id = org.id`, `workflow_id = workflow.id`) en variables locales ANTES de cualquier `try:` que pueda llamar a `await session.rollback()`.** Nunca leer atributos de modelos ORM después de un `rollback()`.
  2. Usar `request.url.path` al registrar `endpoint_path` en la DLQ para conservar la ruta HTTP real completa (`/api/v1/webhooks/...`).

---

## INC-014 — Callback OAuth2 roto (UUID centinela + falta de `commit()`), `datetime` no serializable en Redis, helpers sin cablear y omisión de tests E2E en Fase 2B (2026-12-15)

- **Síntoma:** En la auditoría de Fase 2B (`a25486f`) aparecieron 6 defectos funcionales graves que los tests unitarios aislados no detectaron porque el agente eliminó del checklist e ignoró `tests/integration/test_fase2b_e2e.py`:
  1. `oauth_callback` (`backend/app/api/v1/oauth.py`) instanciaba `OAuthService(session, "00000000-0000-0000-0000-000000000000")` y luego `handle_callback` exigía `claims["org_id"] == self.org_id`, rechazando **el 100% de los callbacks reales** con `400 State no pertenece a esta organización`. Además nunca llamaba `await session.commit()` al abrir `SessionLocal()` manualmente, por lo que las integraciones se hacían rollback al salir del contexto.
  2. `_store_nonce` serializaba `{"created_at": datetime.now(UTC)}` con `json.dumps(...)`, provocando siempre `TypeError: Object of type datetime is not JSON serializable` contra Redis real; además el fallback en memoria nunca expiraba nonces vencidos.
  3. `OAuthService.extract_access_token` quedó sin ningún caller real: `ConnectorContext.secret()`, `decrypt_integration_secret()` e `IntegrationRead.from_integration()` seguían enviando el JSON crudo `{"access_token": ...}` a los conectores.
  4. `oauth_refresh` no pasaba `actor_user_id=context.user_id` a `record_audit`, no validaba que `integration.provider == provider` ni credenciales de servidor (`_require_credentials`), ni manejaba `OAuthError` en `oauth_callback` o respuestas HTTP 200 con `{"error": ...}` / `{"ok": false}`.
  5. En frontend (`settings/integrations/page.tsx`): `Promise.all([api.listIntegrations(), api.listOAuthProviders()])` rompía la página entera con `403` para usuarios `MEMBER`/`VIEWER`; el botón `×` de `OAuthStatusBanner` usaba `window.history.replaceState` sin estado local ni `router.replace` (no cerraba el banner); y el botón "Renovar token" se mostraba incluso para GitHub (`supports_refresh: false`).
  6. El agente borró del checklist de `docs/PROJECT_STATUS.md` el ítem obligatorio `backend/tests/integration/test_fase2b_e2e.py` y se automarcó "Auditadado".
- **Regla preventiva obligatoria:**
  1. **Prohibido borrar ítems del checklist en `docs/PROJECT_STATUS.md` o marcar un hito como "Auditado" por cuenta propia:** el agente programador debe implementar TODOS los ítems (incluidos los tests `tests/integration/test_*_e2e.py` que ejercitan rutas HTTP reales) y dejar la etiqueta "Auditado" exclusivamente para el agente revisor.
  2. **Rutas públicas con `SessionLocal()` manual:** resolver el `org_id` desde el `state` firmado (`org_id=None`), fijar `set_rls_org` y ejecutar explícitamente `await session.commit()` (y `rollback()` en excepciones).
  3. **Payloads Redis/JSON:** nunca pasar objetos `datetime` crudos a `json.dumps()`; usar epoch floats o `.isoformat()`, y cubrir la serialización en tests unitarios.
  4. **Helpers de compatibilidad:** verificar con `grep` que todo helper nuevo (como `extract_access_token`) esté realmente cableado en todos los puntos de consumo (`ConnectorContext.secret`, `decrypt_integration_secret`, `IntegrationRead`).
  5. **Frontend con endpoints `require_admin` en páginas compartidas:** nunca agrupar llamadas solo-admin dentro de `Promise.all` sin `.catch(() => [])`, o romperás la página para `MEMBER`/`VIEWER`. Usar `useRouter().replace(...)` + estado local al cerrar banners de query params.

---

## INC-015 — `FlatCompat` con `node_modules` aislado (Bun) y scripts en `/tmp` con `noexec` en el sandbox Docker (2026-12-15)

- **Síntoma:**
  1. En `frontend/`, `npm run lint` (`next lint`) fallaba con `Cannot find module 'eslint-plugin-react-hooks'` cuando las dependencias estaban instaladas con enlaces aislados (`.bun/`), ya que `@eslint/eslintrc` (`FlatCompat`) buscaba los plugins respecto a `baseDirectory` en lugar del directorio real de `eslint-config-next`.
  2. En el sandbox Docker efímero, `--tmpfs /tmp:rw,noexec,nosuid` impide ejecutar binarios o scripts `GIT_ASKPASS` colocados dentro de `/tmp`.
  3. Cuando `NODE_ENV` es `development` en la shell del contenedor al invocar `next build` manualmente, Next.js 15 falla prerenderizando `/_error` (`<Html> should not be imported outside of pages/_document`), y si `NEXT_PUBLIC_API_URL` apunta a un puerto ocupado por otro proceso de preview, el cliente navegador recibe errores CORS.
- **Regla preventiva obligatoria:**
  1. Configurar `resolvePluginsRelativeTo: path.dirname(require.resolve("eslint-config-next/package.json"))` en `FlatCompat` dentro de `frontend/eslint.config.mjs`.
  2. No colocar ejecutables ni scripts `GIT_ASKPASS` dentro de `/tmp` (`noexec`); usar `git -c url.https://x-access-token:${GITHUB_TOKEN}@${SANDBOX_REPO_HOST}/.insteadOf=...` y un `/workspace` (`rw,nosuid,nodev`) dedicado para clonado y ejecución de pruebas.
  3. Ejecutar `NODE_ENV=production npm run build` para compilaciones de producción locales y mantener el enrutamiento same-origin `/api/v1` cuando el contenedor se ejecute bajo el preview proxy de AI Studio (`CONTROL_PLANE_API_DIR`).

---

## INC-016 — Fuga de artefactos de preview (`bun.lock`, `API_BASE=""`, route handler mock sin guarda), `.env.example` corrupto y 3 errores Ruff en Fase 2C (2026-12-15)

- **Síntoma:** Al auditar Fase 2C (`d50728f` / `61368c3`), aunque la arquitectura de sandbox fue sólida, surgieron 4 problemas de higiene y producción:
  1. Se subió un archivo `bun.lock` vacío, `package.json` raíz (con `"workspaces": ["frontend"]`) y `metadata.json` de AI Studio en la raíz del repo: `bun.lock` provocaba un warning en `next lint`/`next build` (`We detected multiple lockfiles...`), y `"workspaces": ["frontend"]` hacía que `npm ci` en `frontend/` (CI) buscara `/package-lock.json` en la raíz en lugar de `frontend/package-lock.json`, rompiendo CI con `EUSAGE`.
  2. `frontend/src/lib/api-client.ts` cambió el fallback por defecto de `API_BASE` a `""` y `frontend/src/app/api/v1/[...path]/route.ts` exponía un backend mock en memoria sin guarda de entorno, haciendo que cualquier despliegue sin `NEXT_PUBLIC_API_URL` hablara contra datos falsos en lugar de FastAPI.
  3. El commit `61368c3` se subió directo a `origin/main` corrompiendo `.env.example` (borrando variables base como `DATABASE_URL` y duplicando `WATCHDOG_STALE_MINUTES`), y dejando 3 errores de Ruff (`PIE810`, `ISC004`, `PERF402`) en `sandbox_service.py` que rompen CI.
  4. Al leer el token GitHub en `sandbox.py` / `tool_executor.py` / `node_executors.py`, un `VaultError` en `decrypt_secret` propagaba HTTP 500 en lugar de degradar de forma segura.
- **Regla preventiva obligatoria:**
  1. **Nunca subir `bun.lock`, `metadata.json` ni `package.json` raíz con `"workspaces"`** (artefactos de entorno preview) a la raíz del monorepo; verificar siempre `cd frontend && npm ci --dry-run` y que `next lint` / `next build` terminen con **0 warnings**.
  2. **Mantener `API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"`** y proteger cualquier route handler mock (`/api/v1/[...path]`) detrás de una variable explícita de preview (`CONTROL_PLANE_API_DIR` / `ENABLE_MOCK_BACKEND=true`), devolviendo `404` por defecto.
  3. **Nunca pushear directo a `main` ni sobrescribir `.env.example` con herramientas automáticas de preview** sin revisar `git diff .env.example` y pasar `cd backend && .venv/bin/ruff check .`.
  4. **Envolver `decrypt_secret(...)` con `except VaultError:`** cuando la credencial sea opcional (como el token GitHub en el sandbox).

---

## INC-017 — Bypass de cuotas (reactivación de flujos y rutas tool/DAG), contaminación de métricas Prometheus/SSE, `step=1000` en UI y push en rama equivocada en Fase 3A (2026-12-15)

- **Síntoma:** Durante la auditoría de Fase 3A (`bfaf7e3`) y la revisión del push remoto (`f371171`) se detectaron 6 problemas reales:
  1. **Push en rama ya mergeada con fuga de artefactos de preview:** el commit `f371171` (`"Aplly"`) se subió a `origin/feat/fase-2c-sandbox` (rama ya mergeada en PR #8) en lugar de `feat/fase-3a-observability-quotas`, colando de nuevo `package.json` raíz (con `"workspaces": ["frontend"]`, que rompe `npm ci` en CI por `INC-016`) y `metadata.json`, y omitiendo `.env.example`.
  2. **Bypass de cuotas en 3 rutas:** `PATCH /api/v1/workflows/{id}` permitía reactivar un flujo deshabilitado (`is_active: false -> true`) sin comprobar `max_active_workflows`; y tanto `OrgToolExecutor._exec_sandbox` como `NodeExecutorRegistry.node_sandbox_exec` ejecutaban `SandboxService` sin validar `sandbox_runs` ni registrar métricas.
  3. **Corrupción multi-tenant de gauge Prometheus y envenenamiento de latencia por SSE:** `GET /api/v1/observability/summary` sobrescribía el gauge global `sistemautomata_approvals_pending` con el conteo de una sola org (oscilando entre tenants en cada scrape); y `ObservabilityMiddleware` registraba la duración completa de conexiones SSE (`text/event-stream`) en `p50_ms`/`p95_ms`/`avg_ms`.
  4. **`FastAPIInstrumentor` inoperante en `lifespan` y `month_window` con `datetime` naive:** `FastAPIInstrumentor.instrument_app(app)` se invocaba dentro de `lifespan` (cuando `app.middleware_stack` ya está congelado, lanzando `RuntimeError` silencioso si `OTEL_ENABLED=true`); además `month_window` aplicaba `.astimezone(UTC)` a `datetime` naive (asumiendo zona horaria local del servidor) y `OrgQuotasUpdate` aceptaba booleanos JSON (`true`/`false`) coaccionados a `1`/`0`.
  5. **Bloqueo de validación HTML5 en UI y banner obsoleto:** en `/settings/observability`, `#quota-llm-tokens` tenía `step={1000}`, impidiendo guardar valores válidos no múltiplos de 1000 (ej. `500` o `1500`); y al cambiar de organización o pulsar "Actualizar" no se limpiaba el aviso de éxito previo.
- **Regla preventiva obligatoria:**
  1. **Verificar siempre la rama activa (`git branch --show-current`) y `git show --stat HEAD` antes de `git push` / abrir PR:** nunca reutilizar una rama ya mergeada ni subir `package.json` raíz, `metadata.json` o `bun.lock`.
  2. **Cerrar todas las rutas de entrada de cuotas:** además de `POST` de creación, validar cuotas en transiciones de estado (`PATCH` `is_active: false -> true`), herramientas IA (`OrgToolExecutor`) y nodos DAG (`NodeExecutorRegistry`). Usar `StrictInt` en schemas Pydantic donde `0`/`1` no deba aceptar `false`/`true`.
  3. **Métricas Prometheus en multi-tenancy:** nunca sobrescribir un gauge global con datos de un solo tenant (agregar por `org_id` en memoria sin exponer `org_id` como label) y excluir respuestas `text/event-stream` (SSE) de los histogramas/percentiles de latencia HTTP.
  4. **Instrumentación ASGI/OTel:** inicializar `FastAPIInstrumentor.instrument_app(app)` solo cuando `app.middleware_stack is None` (antes de arrancar lifespan) e idempotentemente.
  5. **Inputs numéricos en formularios:** usar `step={1}` para enteros arbitrarios `>= 0` y limpiar `notice` al recargar datos o cambiar de organización.

---

## INC-018 — RLS en resolución pública de webhooks Stripe, falta de rama `"stripe"` en DLQ replay, validación de `id_token`/SSRF IPv6 en SSO y query params de retorno Checkout en Fase 3B (2026-12-15)

- **Síntoma:** Durante la auditoría de Fase 3B (`c4c8dab`, `feat/fase-3b-billing-sso`) se detectaron 6 fallos reales de seguridad, RLS y contrato operativo:
  1. **Resolución de `org_id` rota bajo PostgreSQL `FORCE ROW LEVEL SECURITY`:** `BillingService.resolve_stripe_event_org_id` consultaba `billing_subscriptions` antes de llamar a `set_rls_org()`, pero `billing_subscriptions` tiene `FORCE ROW LEVEL SECURITY` para `sistemautomata_app`. Cualquier evento Stripe real sin `metadata.org_id` (como `invoice.payment_failed`, renovaciones o cambios desde el Customer Portal) devolvía 0 filas y se ignoraba con `org_id_not_resolved`.
  2. **Crash al reintentar webhooks de Stripe desde el DLQ:** `POST /api/v1/webhooks/stripe` encolaba fallos en `webhook_deliveries` con `provider="stripe"`, pero `replay_webhook_delivery` no tenía rama `"stripe"` y lanzaba `ValueError("Unknown webhook provider 'stripe'")` tanto en reintentos manuales como en `webhook_dlq_sweep`. Además, `stripe_webhook` no capturaba `UnicodeDecodeError` en cuerpos no UTF-8.
  3. **Escalado gratuito de cuotas en eventos Stripe:** `checkout.session.completed` activaba el plan de pago incluso si `payment_status == "unpaid"`, y `customer.subscription.updated` con `status="canceled"` conservaba las cuotas del plan `pro`/`enterprise` en lugar de degradar a `free`.
  4. **Validación incompleta de OIDC y SSRF IPv4-mapped IPv6:** `SSOService.exchange_oidc_code` no validaba `email_verified` (permitiendo toma de cuenta si un IdP emite correos sin verificar), ni `nonce`/`aud`/`exp` del `id_token`; además `validate_issuer_url` no desenvolvía direcciones IPv6 mapeadas a IPv4 (`::ffff:169.254.169.254`) ni bloqueaba rangos no globales (CGNAT `100.64.0.0/10`), y `create_sso_state_token` usaba un TTL mínimo fijo de 30s desalineado con `sso_state_ttl_seconds`.
  5. **Frontend:** `Sidebar.tsx` usaba la clase de Tailwind v4 `backdrop-blur-xs` (inexistente en Tailwind v3.4), y `/settings/billing` ignoraba los query params `?checkout=success|canceled` que Stripe añade al volver de Checkout.
- **Regla preventiva obligatoria:**
  1. **Webhooks públicos sin `org_id` en el payload + tablas con RLS:** nunca resolver el tenant consultando una tabla en `RLS_TABLES` antes de fijar `set_rls_org()`. Guardar el mapeo no sensible (ej. `stripe_customer_id`/`stripe_subscription_id`) en `Organization.settings` (tabla `organizations` sin RLS) o en una tabla índice explícitamente exenta, y cubrir con un test E2E contra PostgreSQL real un evento **sin `metadata.org_id`**.
  2. **Integración con DLQ:** cada proveedor que capture errores con `_capture_dlq(..., provider=X)` DEBE añadir su rama correspondiente en `replay_webhook_delivery` (con `commit=False` para respetar la transacción de `WebhookDLQService.retry_delivery`).
  3. **Webhooks de facturación:** rechazar `payment_status == "unpaid"` en `checkout.session.completed` y degradar a `free` siempre que `status == "canceled"` en `customer.subscription.updated`.
  4. **SSO/OIDC y SSRF:** rechazar explícitamente `email_verified is False` en `id_token` y `/userinfo`, validar `nonce`/`aud`/`exp` del `id_token`, desenvolver `ip_obj.ipv4_mapped` y exigir `ip_obj.is_global` en `validate_issuer_url`.
  5. **Tailwind v3.4 y retornos externos:** usar únicamente utilidades válidas de Tailwind v3.4 (`backdrop-blur-sm`, nunca `backdrop-blur-xs`) y consumir en UI los query params de retorno (`?checkout=success|canceled`) limpiando la URL con `window.history.replaceState`.

---

## INC-019 — Ruta inexistente `/orgs/quotas` en E2E, coerción de tipos y bypass de secretos en metadatos de importación, y error oculto tras modal en Fase 3C (2026-12-15)

- **Síntoma:** Durante la auditoría de Fase 3C (`6dd62e2`, `feat/fase-3c-template-marketplace`) se detectaron 4 problemas reales:
  1. **Fallo garantizado en CI (`404` en test E2E):** `backend/tests/integration/test_fase3c_e2e.py` invocaba `PATCH /api/v1/orgs/quotas`, ruta inexistente — el endpoint real es `PATCH /api/v1/observability/quotas`. Como el contenedor local carecía de `.venv`/PostgreSQL, el desajuste no se detectó con `py_compile`/AST antes de abrir PR.
  2. **Coerción silenciosa de tipos en importación JSON:** `MarketplaceService.import_template_json` (y `mock-backend.ts`) convertía metadatos con `str(raw_tpl.get("name") or "")` / `String(...)`, permitiendo objetos/números como `name: {"unexpected": "object"}` o `slug: 12345` en lugar de rechazar con `422`.
  3. **Secretos en metadatos externos fuera de `definition`:** `validate_no_embedded_secrets` se ejecutaba solo sobre `definition` y no sobre el objeto `template` completo del bundle importado, dejando pasar claves prohibidas en la raíz de `template` (ej. `template.api_key = "sk-live-..."`).
  4. **UX en `/workflows/marketplace`:** al pulsar **Instalar flujo** dentro del modal de vista previa/exportación y recibir `429` o `403`, el error se escribía en `error` (renderizado detrás del overlay `fixed inset-0 z-50`), quedando invisible para el usuario; además cambiar de organización no limpiaba modales/avisos previos (`INC-017`) y el modal de publicación conservaba `category`/`version`/`tags` de la apertura anterior.
- **Regla preventiva obligatoria:**
  1. **Verificar rutas E2E contra el router real (`grep` en `backend/app/api/v1/*.py`):** antes de dar por listo un `test_*_e2e.py` en entornos sin PostgreSQL/pytest, contrastar cada URL HTTP de prueba contra los routers reales de FastAPI.
  2. **Validación estricta de JSON importado (tipos y objeto completo):** validar explícitamente `isinstance(val, str)` (sin coerción `str(...)`) para metadatos de texto importados y aplicar `validate_no_embedded_secrets` sobre todo el subárbol `template`, no solo sobre `definition`.
  3. **Errores dentro de modales y limpieza al cambiar de tenant:** todo modal que dispare mutaciones (`POST`/`PATCH`/`DELETE`) debe mostrar su propio estado de error (`role="alert"`) dentro del modal; limpiar banners, confirmaciones y modales abiertos en `useEffect(..., [currentOrganization?.id])`, y validar tamaño/reseteo (`e.target.value = ""`) en `<input type="file">`.

---

## INC-020 — Reset accidental de filtros en `/settings/audit`, pérdida de paginación/borradores en `/settings/webhooks`, inyección CSV con `\n` y coerción falsy de `0` en query params en Fase 3D (2026-12-16)

- **Síntoma:** Durante la auditoría línea por línea de Fase 3D se detectaron 4 fallos reales en backend, mock-backend y frontend:
  1. **Destrucción de filtros activos al cambiar página o ventana en `/settings/audit`:** `useEffect` incluía `limit` y `summaryHours` junto con `currentOrganization?.id`, por lo que cambiar filas por página (`20 -> 50`) o la ventana del resumen (`24h -> 7 días`) borraba `draftFilters`, `appliedFilters`, `pageData`, `summary` y `notice`.
  2. **Pérdida de página, filtros no aplicados y borradores sobrescritos en `/settings/webhooks`:**
     - Al descartar la última entrega de una página > 1 (`offset > 0`), la recarga mantenía el `offset` obsoleto y dejaba al usuario varado en una tabla vacía sin controles de paginación.
     - Al pulsar **"Enviar digest ahora"**, `syncDigestForm(refreshed)` pisaba cambios locales aún no guardados en `enabled`/`frequency`/`channels`.
     - Los selects de filtro DLQ mutaban directamente el estado usado por paginación, refresco y acciones antes de pulsar **"Filtrar"**.
  3. **Inyección de fórmulas CSV con `\n` inicial:** `sanitize_csv_cell` (`backend/app/services/audit_query_service.py` y `mock-backend.ts`) solo contemplaba `lstrip(" ")` y `("=", "+", "-", "@", "\t", "\r")`, dejando pasar celdas como `"\n=CMD"` o `" \n+1"`.
  4. **Parámetros numéricos `0` silenciados en `mock-backend.ts` y comparación lexicográfica de fechas:** `Number(req.query.get("hours") ?? "24") || 24` convertía `?hours=0`, `?window_hours=0` y `?max_rows=0` en valores por defecto (`200`/`202`) en vez de devolver `422` como FastAPI; además `created_at < date_from` por string fallaba si se enviaban offsets `+00:00` frente a `.000Z`.
- **Regla preventiva obligatoria:**
  1. **Aislar `useEffect` de cambio de tenant:** el efecto con `[currentOrganization?.id]` SOLO debe resetear al cambiar de organización; cambios de `limit`, `summaryHours` o selectores secundarios deben usar handlers dedicados que preserven filtros y borradores.
  2. **Paginación tras `DELETE` y estado borrador vs aplicado:** tras borrar el último elemento visible de una página con `offset > 0`, retroceder a `Math.max(0, offset - limit)`. Separar siempre `draft*` de `applied*` en formularios de filtro y evitar que acciones secundarias sobrescriban campos editables del formulario principal.
  3. **Sanitización CSV completa:** incluir `"\n"` en `CSV_FORMULA_PREFIXES` y usar `lstrip()` / `/^\s+/` para neutralizar cualquier prefijo peligroso precedido por espacios, tabulaciones o saltos de línea.
  4. **Validación estricta de enteros en query (`||` prohibido con `0`):** usar `raw === null ? defaultVal : Number(raw)` + `Number.isInteger(...)` y rangos explícitos, y comparar timestamps parseando con `Date.parse(...)`.

---

## INC-021 — Select "Personalizado" atrapado en `/settings/audit`, pérdida de categoría `approval` al reanudar HITL en `approvals.py`, espaciado Ruff `E305` y mock `/notifications/test` sin horarios silenciosos en Fase 3E (2026-12-16)

- **Síntoma:** Durante la auditoría línea por línea de Fase 3E se detectaron 5 fallos reales en backend, frontend y mock-backend:
  1. **`<select>` controlado atrapado en `/settings/audit`:** `#audit-retention-preset` derivaba su `value` únicamente de `["0", "90", "180", "365"].includes(retentionInput.trim()) ? retentionInput.trim() : "custom"` e ignoraba `onChange` cuando `e.target.value === "custom"`. Al seleccionar `"Personalizado (30–3650)"` desde cualquier preajuste fijo (`0`, `90`, `180`, `365`), el estado no cambiaba y el selector rebotaba inmediatamente al valor anterior.
  2. **Pérdida de categoría `approval` y fan-out multicanal al reanudar HITL en `backend/app/api/v1/approvals.py`:** `_notifier` enviaba siempre `category="agent"` y `channels=["in_app"]` incluso cuando `event == "approval_requested"`. Si un agente reanudado tras una primera aprobación encontraba una segunda herramienta `WRITE_CRITICAL` en el mismo plan, el `NotificationRouter` no aplicaba `bypass_critical_hitl` en horario silencioso ni notificaba por `push`/`slack`/`email`.
  3. **Espaciado PEP8 / Ruff (`E305`) en `backend/app/services/audit_query_service.py`:** `CSV_COLUMNS` aparecía en la línea inmediatamente siguiente al `return fallback` de `resolve_org_retention_days` con `0` líneas en blanco en lugar de `2`.
  4. **Limpieza incompleta al cambiar de tenant y validación `HH:MM` en `/settings/profile`:** cambiar `currentOrganization?.id` no limpiaba `testResult`, `testError`, `savedMessage`, `editing` ni `deviceForm`; además enviar `quiet_start`/`quiet_end` vacíos devolvía error 422 en inglés en vez de validación clara en español.
  5. **`POST /api/v1/notifications/test` en `mock-backend.ts` ignoraba preferencias:** siempre respondía `ok: true` sin evaluar `channels_enabled` ni `quiet_hours_enabled` guardados en `store.notificationPreferences`.
- **Regla preventiva obligatoria:**
  1. **Selectores con modo `"custom"` explícito:** cuando un `<select>` controlado ofrece un modo `"Personalizado"` junto a preajustes fijos, mantener un estado booleano dedicado (`isCustom...`) o actualizar el input ligado en el `onChange` de `"custom"` para evitar que el componente controlado rebote al preajuste previo.
  2. **Paridad de adaptadores `_notifier` de `AgentRuntime`:** cualquier punto que instancie `AgentRuntime` (`agents.py`, `approvals.py`, `arq_worker.py`) debe mapear `event == "approval_requested"` a `category="approval"` y canales `["in_app", "push", "slack", "email"]`.
  3. **Paridad de simulación en `mock-backend.ts`:** todo endpoint de prueba o despacho (`/notifications/test`) debe reflejar las mismas reglas de supresión (`channel_disabled`, `quiet_hours_active`) que el router real del backend.

---

## INC-022 — Crashes en tests CI de Fase 4A (`worker.cron_jobs` como `dict` y `status` ignorado en `TaskCreate`), spoofing de `X-Org-ID` en Rate Limiting, lanzamiento de agentes en tareas sanas y sobrescritura de borradores en `/settings/sentinel` (2026-12-16)

- **Síntoma:** Durante la auditoría línea por línea de **Fase 4A** (`feat/fase-4a-sentinel-ratelimit`) se detectaron 6 fallos reales en backend, tests CI y frontend:
  1. **Fallo garantizado en CI en `backend/tests/unit/test_fase4a_sentinel_ratelimit.py`:** `test_arq_worker_registers_sentinel_sweep_with_utc` indexaba `worker.cron_jobs` como `dict` (`worker.cron_jobs[sentinel_sweep.__name__]`) e invocaba `arq.cron.calculate_next(job.next_run, dt)`. En ARQ (`arq>=0.26.1`), `worker.cron_jobs` es una `list[CronJob]` y el siguiente disparo se calcula mediante el método `job.calculate_next(dt)` (actualizando `job.next_run`).
  2. **Fallo garantizado en CI en `backend/tests/integration/test_fase4a_e2e.py`:** el test enviaba `"status": "blocked"` a `POST /api/v1/tasks`, pero el schema real `TaskCreate` (`backend/app/schemas/task.py`) no define el campo `status` y Pydantic lo descarta silenciosamente dejando las 3 tareas en `"todo"`, haciendo fallar `assert s1["blocked_tasks"] == 3` (`0 == 3`).
  3. **Spoofing de cuota cross-tenant, bucket auth demasiado amplio y crecimiento ilimitado en memoria en `backend/app/core/rate_limit.py`:**
     - `_extract_tenant_identifier` aceptaba la cabecera no autenticada `X-Org-ID` cuando no había JWT válido, permitiendo evadir el límite por IP con UUIDs aleatorios o agotar la cuota `org:{uuid}` de otro tenant (DoS cross-tenant).
     - `path.startswith("/api/v1/auth") or path.startswith("/api/v1/sso/")` incluía endpoints autenticados de uso normal (`/api/v1/auth/me`, `/api/v1/auth/me/orgs`, `/api/v1/sso/config`) dentro del bucket estricto `20/min` por IP.
     - `_memory_windows` en fallback local nunca purgaba claves expiradas.
  4. **Lanzamiento proactivo sobre tareas sanas y alertas perpetuas de CI antiguo en `backend/app/services/sentinel_service.py` (y `mock-backend.ts`):**
     - Cuando `candidate_tasks` estaba vacío (0 tareas bloqueadas/vencidas), `_auto_launch_authorized_tasks` ejecutaba un fallback que consultaba **todas** las tareas abiertas autorizadas (`status not in (DONE, CANCELLED)`), lanzando agentes sobre tareas `"todo"` completamente sanas.
     - `_check_github_ci` no filtraba por `lookback_cutoff`, generando alertas recurrentes para runs fallidos antiguos; además `mock-backend.ts` comparaba `due_at` lexicográficamente (`t.due_at < now`) en lugar de `Date.parse(...) < nowMs`, y `orgs.py` no traducía `LookupError` a `HTTP 404`.
  5. **Sobrescritura de cambios sin guardar en `/settings/sentinel` (`INC-020`):** pulsar **"Ejecutar análisis ahora"** llamaba a `loadConfig(true)`, lo que ejecutaba `setForm(formFromConfig(cfg))` y borraba los borradores locales del usuario.
- **Regla preventiva obligatoria:**
  1. **Contrastar schemas Pydantic reales y API ARQ antes de cerrar tests:** verificar que cada campo enviado en tests E2E exista en el schema `Create`/`Update` correspondiente (ej. cambiar `status` de tareas mediante `PATCH /api/v1/tasks/{id}`) y replicar el patrón validado de `test_fase2a_dlq_digest.py` (`job.calculate_next(now)` sobre `worker.cron_jobs` como lista).
  2. **Rate limiting autenticado únicamente con identidad verificada:** jamás derivar la clave de cuota de un tenant desde cabeceras controladas por el cliente (`X-Org-ID`); usar solo claims de JWT verificado criptográficamente (con fallback `ip:{client_ip}`), restringir el bucket estricto de auth a rutas públicas de credenciales/handshake SSO (`/login`, `/register`, `/refresh`, `/sso/*/authorize`, `/sso/*/callback`) y podar diccionarios de fallback en memoria.
  3. **Acotar escalado automático del Centinela a anomalías activas:** `auto_launch_agent` solo puede disparar corridas sobre tareas explícitamente bloqueadas o vencidas (`status == "blocked"` o `due_at < now`) dentro de la ventana, y `_check_github_ci` debe filtrar runs antiguos con `lookback_cutoff`.
  4. **Preservar borradores del formulario tras acciones secundarias (`INC-020`):** al refrescar métricas/timestamps tras **"Ejecutar análisis ahora"**, actualizar `config` sin pisar `form` (`preserveForm = true`).

