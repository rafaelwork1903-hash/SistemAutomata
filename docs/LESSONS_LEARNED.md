# Lecciones Aprendidas y Prevención de Errores — SistemAutomata

> **Regla:** Cada vez que un agente cometa o detecte un error (de código, arquitectura, despliegue, pruebas o flujo Git), debe registrarlo aquí con su causa raíz y la regla preventiva correspondiente.

---

## INC-001 — Trabajo de Hito 1A no reflejado en GitHub (2026-12-03)

- **Síntoma:** Se solicitó revisar la implementación del Hito 1A realizada por un agente, pero en `rafaelwork1903-hash/SistemAutomata` solo existía el commit inicial de scaffold (`05cb0d6`), sin ramas nuevas ni Pull Requests.
- **Causa raíz probable:** El agente no ejecutó `git commit` + `git push` (o trabajó sin verificar que el push llegara al remoto / sin crear PR), ni dejó registro de avance en el repositorio.
- **Regla preventiva obligatoria:**
  1. Ningún agente puede dar una tarea por finalizada sin ejecutar y verificar `git push` (confirmando el commit SHA y la rama remota o URL del PR).
  2. Toda entrega debe actualizar `docs/PROJECT_STATUS.md` con el commit SHA, archivos modificados y resultado exacto de tests/linters.
  3. Al iniciar cualquier sesión, verificar primero `git fetch --all --prune` y `git log -n 10 --oneline` para confirmar el punto real de partida.
