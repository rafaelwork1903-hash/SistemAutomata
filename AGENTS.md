# Reglas del Proyecto — SistemAutomata

Estas reglas aplican a **todos los agentes** que trabajen en este repositorio.

## 1. Documentación obligatoria de avances (REGLA CRÍTICA)

Para optimizar el trabajo entre sesiones y agentes, **todo avance debe quedar documentado** en `docs/PROGRESS.md`:

1. **Al iniciar cualquier tarea:** lee `docs/PROGRESS.md` antes de escribir código para conocer exactamente qué hitos están completados, en qué rama/worktree se trabaja, qué decisiones técnicas se tomaron y qué falta por hacer.
2. **Al finalizar cualquier hito, funcionalidad o corrección:** actualiza `docs/PROGRESS.md` con:
   - Estado actualizado del hito o tarea (`Pendiente`, `En progreso`, `Completado`).
   - Resumen concreto de cambios y rutas de archivos relevantes.
   - Comandos de verificación ejecutados y su resultado real (tests, lint, typecheck, build).
   - Problemas conocidos, deuda técnica o pendientes exactos para el siguiente agente.
   - Nueva entrada fechada en la **Bitácora de avances**.
3. **No cierres una tarea sin documentar el avance** ni dejes trabajo terminado sin commitear en la rama correspondiente.

## 2. Verificación obligatoria antes de dar por terminado un hito

- **Backend (`backend/`):**
  - Ejecutar `ruff check` y `pytest` (unit + integration cuando haya servicios disponibles).
  - No commitear artefactos generados (`*.egg-info/`, `__pycache__/`, `.pytest_cache/`).
- **Frontend (`frontend/`):**
  - Consultar el skill `.agents/skills/frontend-hito-verification/SKILL.md` antes de implementar o cerrar cambios de frontend.
  - Ejecutar siempre:
    ```bash
    cd frontend && npm run typecheck && npm run lint && npm run build
    ```
  - Exigir **0 errores y 0 warnings** de ESLint y TypeScript, y build de producción limpio.
- **Contratos Frontend ↔ Backend:**
  - Verificar cada endpoint nuevo o consumido directamente contra `backend/app/api/v1/*.py` y `backend/app/schemas/*.py` (ruta exacta, método HTTP, query params vs body JSON, esquema de respuesta).
  - Nunca dejar hooks, páginas o servicios como stubs de 1 línea si forman parte del alcance del hito.
- **Higiene de Git:**
  - Limpiar directorios vacíos tras mover rutas.
  - No commitear archivos generados (`*.tsbuildinfo`, `frontend/next-env.d.ts`, `frontend/.next/`).
