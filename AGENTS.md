# AGENTS.md — Reglas Operativas para Agentes en SistemAutomata

Este archivo define las **reglas obligatorias** para cualquier agente IA o desarrollador que trabaje en el repositorio **SistemAutomata**. Su objetivo es evitar pérdida de contexto, errores repetidos y trabajo no sincronizado.

---

## 1. Protocolo Obligatorio al Iniciar Cualquier Tarea

Antes de escribir o modificar una sola línea de código, **DEBES**:

1. Ejecutar `git fetch --all --prune && git status && git log -n 10 --oneline` para confirmar que trabajas sobre el estado más reciente de GitHub.
2. Leer completo [`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md) para saber exactamente **qué está hecho, qué está en progreso y qué falta**.
3. Leer [`docs/LESSONS_LEARNED.md`](docs/LESSONS_LEARNED.md) para no repetir errores previos.
4. Consultar [`docs/PLAN.md`](docs/PLAN.md) para respetar la arquitectura, modelos y contratos definidos.

---

## 2. Regla de Oro: Documentar Todo Avance (Obligatorio)

**Ninguna tarea se considera terminada si no deja documentación actualizada en el repositorio.**

Al finalizar cada avance (por pequeño que sea), DEBES:

1. **Actualizar [`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md):**
   - Marcar con `[x]` los ítems completados (o `[~]` si quedan parciales, indicando qué falta).
   - Añadir una entrada en la sección **Bitácora de Avances (Delivery Log)** con: fecha, agente/autor, rama/commit, resumen de archivos creados/modificados, resultados de pruebas y siguiente paso recomendado.
2. **Actualizar [`docs/LESSONS_LEARNED.md`](docs/LESSONS_LEARNED.md)** si encontraste algún bug, error de integración, trampa de configuración o decisión técnica no obvia, incluyendo la regla preventiva para futuros agentes.
3. **Actualizar `README.md` o `.env.example`** si añadiste nuevas variables de entorno, servicios, comandos o endpoints relevantes.

---

## 3. Regla de Entrega y Verificación en GitHub

Un error crítico es completar trabajo local sin subirlo o sin verificar que quedó en remoto. Antes de reportar una tarea como completada:

1. Ejecutar validaciones locales:
   - Backend: `cd backend && ruff check . && pytest -v` (cuando existan tests).
   - Frontend (regla obligatoria): **cualquier agente que trabaje en tareas de frontend (`frontend/`, HTML, CSS, React/Next.js o JS de cliente) DEBE usar la skill `modern-web-guidance` (`/modern-web-guidance`)** antes de implementar, consultar [`.agents/skills/frontend-hito-verification/SKILL.md`](.agents/skills/frontend-hito-verification/SKILL.md) y ejecutar `cd frontend && npm run typecheck && npm run lint && npm run build` exigiendo **0 errores y 0 warnings**.
   - Contratos Frontend ↔ Backend: verificar rutas, query params vs body JSON y schemas directamente contra `backend/app/api/v1/*.py` y `backend/app/schemas/*.py`; nunca dejar hooks o servicios como stubs de 1 línea.
2. Hacer `git add` selectivo (nunca subir `.env`, llaves privadas, credenciales ni artefactos generados como `*.egg-info/`, `*.tsbuildinfo` o `frontend/next-env.d.ts`).
3. Hacer `git commit` con mensaje claro siguiendo Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`, `test:`).
4. Hacer `git push` a la rama correspondiente (y abrir PR si se trabaja en una rama de feature).
5. **Verificar explícitamente el push** con `git status` y `git log -n 3 --oneline` (y confirmar que la rama remota refleja el commit).

---

## 4. Invariantes de Arquitectura (No Negociables)

1. **Aislamiento Multi-Tenant Estricto:**
   - Toda tabla de negocio debe tener `org_id` indexado y política PostgreSQL **Row-Level Security (RLS)** usando `app.current_org_id`.
   - Toda consulta de servicio debe recibir y validar explícitamente el `org_id` del contexto autenticado.
2. **Seguridad de Credenciales (Vault):**
   - Nunca almacenar API keys, tokens o contraseñas de integraciones en texto plano.
   - Cifrar siempre con `AES-256-GCM` y clave derivada por organización (`HKDF-SHA256`), y nunca exponer secretos en logs o respuestas API.
3. **Contrato de Etiqueta en Linear:**
   - Los agentes IA **SOLO** pueden tomar y ejecutar tareas que tengan activa la etiqueta IA configurada en Linear (por defecto `ai-agent`).
   - Las tareas asignadas a humanos **nunca** deben llevar la etiqueta IA ni ser tocadas por agentes.
   - El runtime debe revalidar la etiqueta antes de iniciar y antes de reanudar tras una aprobación.
4. **Compuerta Human-in-the-Loop (`WRITE_CRITICAL`):**
   - Toda herramienta (nativa o vía MCP) debe declarar `risk_level`: `READ`, `WRITE_SOFT` o `WRITE_CRITICAL`.
   - Cualquier acción `WRITE_CRITICAL` (editar/crear en Odoo, crear rama/commits/Draft PR en GitHub, publicar en canales públicos, herramientas MCP sin clasificar) **DEBE** pausar la corrida en `WAITING_APPROVAL`, crear un `ApprovalRequest` y notificar por Web Push, Slack y Gmail, salvo que el Admin haya habilitado `auto_approve` explícitamente para esa regla.
5. **Capa Multi-LLM Agnóstica y MCP:**
   - No acoplar el runtime de agentes a un solo proveedor LLM; todo debe pasar por `app/ai/llm_router.py` (Gemini, OpenAI, Anthropic, Ollama).
   - Las herramientas externas adicionales se integran mediante el puente MCP (`app/ai/mcp_bridge.py`).
