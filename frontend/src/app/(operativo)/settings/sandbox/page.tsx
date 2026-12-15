"use client";

import { useState, useEffect, useCallback } from "react";
import { ApiError, api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import {
  SANDBOX_STATUS_LABELS,
  type SandboxRun,
  type SandboxStatus,
} from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Play,
  RefreshCw,
  ShieldAlert,
  Terminal,
  Trash2,
  XCircle,
} from "lucide-react";

type StatusFilter = "all" | "succeeded" | "failed" | "timed_out";

function statusVisual(status: SandboxStatus) {
  switch (status) {
    case "succeeded":
      return { Icon: CheckCircle2, cls: "text-emerald-400" };
    case "failed":
    case "cancelled":
      return { Icon: XCircle, cls: "text-red-400" };
    case "timed_out":
      return { Icon: AlertTriangle, cls: "text-amber-400" };
    default:
      return { Icon: Clock, cls: "text-zinc-400" };
  }
}

export default function SettingsSandboxPage() {
  const { currentOrganization } = useAuth();
  const [runs, setRuns] = useState<SandboxRun[]>([]);
  const [selectedRun, setSelectedRun] = useState<SandboxRun | null>(null);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [forbidden, setForbidden] = useState(false);
  const [unavailableNotice, setUnavailableNotice] = useState("");
  const [error, setError] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const [commandsText, setCommandsText] = useState("python --version\npytest -q");
  const [repoUrl, setRepoUrl] = useState("");
  const [gitRef, setGitRef] = useState("");
  const [timeoutSeconds, setTimeoutSeconds] = useState("120");
  const [useGithubToken, setUseGithubToken] = useState(true);

  const loadRuns = useCallback(async () => {
    setLoading(true);
    setError("");
    setForbidden(false);
    try {
      const params: Record<string, string> = { limit: "50" };
      if (statusFilter !== "all") {
        params.status = statusFilter;
      }
      const data = await api.listSandboxRuns(params);
      const items = data.items || [];
      setRuns(items);
      setSelectedRun((prev) => {
        if (!items.length) return null;
        if (prev) {
          const updated = items.find((item) => item.id === prev.id);
          if (updated) return updated;
        }
        return items[0];
      });
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
        setRuns([]);
        setSelectedRun(null);
      } else {
        setError(e instanceof Error ? e.message : "Error cargando corridas de sandbox");
      }
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    loadRuns();
  }, [loadRuns, currentOrganization?.id]);

  const handleSelectRun = async (runId: string) => {
    setError("");
    try {
      const detail = await api.getSandboxRun(runId);
      setSelectedRun(detail);
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
      } else {
        setError(e instanceof Error ? e.message : "Error cargando detalle de corrida");
      }
    }
  };

  const handleExecute = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setUnavailableNotice("");
    const commands = commandsText
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean);
    if (commands.length === 0) {
      setError("Ingresa al menos un comando para ejecutar en el sandbox.");
      return;
    }

    const parsedTimeout = Number(timeoutSeconds);
    if (!Number.isFinite(parsedTimeout) || parsedTimeout < 1 || parsedTimeout > 600) {
      setError("El tiempo límite debe estar entre 1 y 600 segundos.");
      return;
    }

    setRunning(true);
    try {
      const created = await api.execSandbox({
        commands,
        repo_url: repoUrl.trim() || undefined,
        ref: gitRef.trim() || undefined,
        timeout_seconds: Math.round(parsedTimeout),
        use_github_token: useGithubToken,
      });
      setSelectedRun(created);
      await loadRuns();
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
      } else if (e instanceof ApiError && e.status === 503) {
        setUnavailableNotice(e.message);
      } else {
        setError(e instanceof Error ? e.message : "Error ejecutando comandos en sandbox");
      }
    } finally {
      setRunning(false);
    }
  };

  const handleDelete = async (runId: string) => {
    setDeletingId(runId);
    setError("");
    try {
      await api.deleteSandboxRun(runId);
      setConfirmDeleteId(null);
      if (selectedRun?.id === runId) {
        setSelectedRun(null);
      }
      await loadRuns();
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
      } else {
        setError(e instanceof Error ? e.message : "Error eliminando registro de sandbox");
      }
    } finally {
      setDeletingId(null);
    }
  };

  if (forbidden) {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Sandbox Docker</h1>
          <p className="text-sm text-zinc-400">
            Ejecución efímera aislada para pruebas y linters de agentes
          </p>
        </div>

        <Card className="p-6 max-w-2xl">
          <div className="flex items-start gap-3">
            <ShieldAlert className="h-5 w-5 text-amber-400 shrink-0 mt-0.5" />
            <div className="space-y-1.5">
              <h2 className="text-sm font-semibold text-zinc-100">
                Acceso restringido a administradores
              </h2>
              <p className="text-sm text-zinc-400">
                Tu rol actual no tiene permisos para consultar o ejecutar contenedores en el
                sandbox. Solicita a un propietario o administrador de la organización revisar
                las corridas o ajustar tu rol.
              </p>
            </div>
          </div>
        </Card>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Sandbox Docker</h1>
          <p className="text-sm text-zinc-400">
            Contenedores efímeros aislados para validar repositorios, pruebas y linters antes de abrir Draft PRs
          </p>
        </div>
        <button
          type="button"
          onClick={loadRuns}
          disabled={loading}
          className="flex items-center gap-2 rounded-lg border border-line bg-surface-raised px-4 py-2 text-sm text-zinc-200 hover:bg-surface-overlay disabled:opacity-50 whitespace-nowrap shrink-0"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
          Actualizar
        </button>
      </div>

      {unavailableNotice && (
        <div
          role="status"
          className="flex items-start gap-3 rounded-lg border border-amber-500/30 bg-amber-500/10 p-4 text-sm text-amber-200"
        >
          <AlertTriangle className="h-5 w-5 text-amber-400 shrink-0 mt-0.5" />
          <div>
            <p className="font-medium">Sandbox deshabilitado o Docker no disponible</p>
            <p className="text-xs text-amber-200/80 mt-0.5">{unavailableNotice}</p>
          </div>
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200"
        >
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        <Card className="lg:col-span-5 p-5">
          <h2 className="text-sm font-semibold text-zinc-100 mb-4 flex items-center gap-2">
            <Terminal className="h-4 w-4 text-accent" />
            Ejecución de prueba
          </h2>

          <form onSubmit={handleExecute} className="space-y-4">
            <div>
              <label htmlFor="sandbox-commands" className="label">
                Comandos secuenciales (uno por línea)
              </label>
              <textarea
                id="sandbox-commands"
                rows={4}
                value={commandsText}
                onChange={(e) => setCommandsText(e.target.value)}
                placeholder={"ruff check .\npytest -q"}
                className="input font-mono text-xs"
                required
              />
            </div>

            <div>
              <label htmlFor="sandbox-repo-url" className="label">
                Repositorio HTTPS (opcional)
              </label>
              <input
                id="sandbox-repo-url"
                type="url"
                value={repoUrl}
                onChange={(e) => setRepoUrl(e.target.value)}
                placeholder="https://github.com/organizacion/repositorio.git"
                className="input"
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label htmlFor="sandbox-ref" className="label">
                  Rama o ref (opcional)
                </label>
                <input
                  id="sandbox-ref"
                  type="text"
                  value={gitRef}
                  onChange={(e) => setGitRef(e.target.value)}
                  placeholder="main"
                  className="input"
                />
              </div>
              <div>
                <label htmlFor="sandbox-timeout" className="label">
                  Timeout (segundos)
                </label>
                <input
                  id="sandbox-timeout"
                  type="number"
                  min={1}
                  max={600}
                  value={timeoutSeconds}
                  onChange={(e) => setTimeoutSeconds(e.target.value)}
                  className="input tabular-nums"
                  required
                />
              </div>
            </div>

            <label className="flex items-center gap-2 text-xs text-zinc-300 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={useGithubToken}
                onChange={(e) => setUseGithubToken(e.target.checked)}
                className="rounded border-line bg-surface-overlay text-accent focus:ring-accent"
              />
              Usar token GitHub de la organización si existe integración conectada
            </label>

            <button
              type="submit"
              disabled={running}
              className="w-full flex items-center justify-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-white hover:bg-accent-hover disabled:opacity-60 whitespace-nowrap"
            >
              <Play className="h-4 w-4" />
              {running ? "Ejecutando en sandbox…" : "Ejecutar en sandbox"}
            </button>
          </form>
        </Card>

        <Card className="lg:col-span-7 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-zinc-100">Inspector de salida</h2>
            {selectedRun && (
              <div className="flex items-center gap-2 text-xs text-zinc-400 font-mono tabular-nums">
                <span>{selectedRun.image}</span>
                <span aria-hidden="true">·</span>
                <span>exit {selectedRun.exit_code ?? "—"}</span>
                {selectedRun.duration_ms !== null && (
                  <>
                    <span aria-hidden="true">·</span>
                    <span>{selectedRun.duration_ms} ms</span>
                  </>
                )}
              </div>
            )}
          </div>

          {!selectedRun ? (
            <div className="py-10 text-center text-sm text-zinc-500">
              Selecciona una corrida de la tabla o lanza una ejecución de prueba para inspeccionar
              los logs.
            </div>
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-zinc-300 border-b border-line pb-3">
                <span className="font-medium">
                  Estado: {SANDBOX_STATUS_LABELS[selectedRun.status] || selectedRun.status}
                </span>
                <span aria-hidden="true" className="text-zinc-600">
                  ·
                </span>
                <span className="font-mono tabular-nums text-zinc-400">
                  ID {selectedRun.id.slice(0, 8)}
                </span>
                {selectedRun.repo_url && (
                  <>
                    <span aria-hidden="true" className="text-zinc-600">
                      ·
                    </span>
                    <span className="truncate max-w-xs text-zinc-400">
                      {selectedRun.repo_url}
                      {selectedRun.ref ? ` (${selectedRun.ref})` : ""}
                    </span>
                  </>
                )}
                {selectedRun.truncated && (
                  <>
                    <span aria-hidden="true" className="text-zinc-600">
                      ·
                    </span>
                    <span className="text-amber-400">Salida truncada al límite configurado</span>
                  </>
                )}
              </div>

              <div>
                <p className="label">Comandos</p>
                <pre className="rounded-lg border border-line bg-surface p-3 text-xs font-mono text-zinc-200 overflow-x-auto">
                  {selectedRun.commands.join("\n")}
                </pre>
              </div>

              <div>
                <p className="label">Stdout</p>
                <pre className="max-h-56 overflow-auto rounded-lg border border-line bg-surface p-3 text-xs font-mono text-zinc-200 whitespace-pre-wrap break-words">
                  {selectedRun.stdout || "(sin salida estándar)"}
                </pre>
              </div>

              <div>
                <p className="label">Stderr</p>
                <pre className="max-h-40 overflow-auto rounded-lg border border-line bg-surface p-3 text-xs font-mono text-red-200/90 whitespace-pre-wrap break-words">
                  {selectedRun.stderr || "(sin errores estándar)"}
                </pre>
              </div>
            </div>
          )}
        </Card>
      </div>

      <Card className="p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-zinc-100">Historial de corridas</h2>
          <div className="flex items-center gap-1 rounded-lg bg-surface p-1 border border-line">
            {(
              [
                ["all", "Todas"],
                ["succeeded", "Exitosas"],
                ["failed", "Fallidas"],
                ["timed_out", "Timeout"],
              ] as const
            ).map(([value, label]) => (
              <button
                key={value}
                type="button"
                onClick={() => setStatusFilter(value)}
                className={`px-3 py-1 text-xs font-medium rounded-md transition-colors whitespace-nowrap shrink-0 ${
                  statusFilter === value
                    ? "bg-surface-overlay text-zinc-100"
                    : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-line text-xs text-zinc-400">
                <th className="py-2.5 pr-3 font-medium">Comandos</th>
                <th className="py-2.5 px-3 font-medium">Estado</th>
                <th className="py-2.5 px-3 font-medium text-right">Exit code</th>
                <th className="py-2.5 px-3 font-medium text-right">Duración</th>
                <th className="py-2.5 px-3 font-medium">Fecha</th>
                <th className="py-2.5 pl-3 font-medium text-right">Acciones</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {loading ? (
                <tr>
                  <td colSpan={6} className="py-6 text-center text-sm text-zinc-500">
                    Cargando corridas de sandbox…
                  </td>
                </tr>
              ) : runs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-8 text-center text-sm text-zinc-500">
                    No hay corridas registradas todavía. Ejecuta una prueba desde el formulario
                    superior.
                  </td>
                </tr>
              ) : (
                runs.map((run) => {
                  const { Icon, cls } = statusVisual(run.status);
                  const isSelected = selectedRun?.id === run.id;
                  const confirming = confirmDeleteId === run.id;
                  return (
                    <tr
                      key={run.id}
                      className={`transition-colors ${
                        isSelected ? "bg-surface-overlay/80" : "hover:bg-surface-overlay/50"
                      }`}
                    >
                      <td className="py-2.5 pr-3">
                        <button
                          type="button"
                          onClick={() => handleSelectRun(run.id)}
                          className="text-left group"
                        >
                          <div className="font-mono text-xs text-zinc-200 group-hover:text-accent truncate max-w-xs">
                            {run.commands[0] || "Sin comandos"}
                          </div>
                          <div className="text-xs text-zinc-500 truncate max-w-xs">
                            {run.repo_url
                              ? `${run.repo_url}${run.ref ? ` · ${run.ref}` : ""}`
                              : `${run.commands.length} comando(s) · ${run.image}`}
                          </div>
                        </button>
                      </td>
                      <td className="py-2.5 px-3">
                        <span className={`inline-flex items-center gap-1.5 text-xs font-medium ${cls}`}>
                          <Icon className="h-3.5 w-3.5 shrink-0" />
                          {SANDBOX_STATUS_LABELS[run.status] || run.status}
                        </span>
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono text-xs tabular-nums text-zinc-300">
                        {run.exit_code ?? "—"}
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono text-xs tabular-nums text-zinc-400">
                        {run.duration_ms !== null ? `${run.duration_ms} ms` : "—"}
                      </td>
                      <td className="py-2.5 px-3 text-xs tabular-nums text-zinc-400 whitespace-nowrap">
                        {new Date(run.created_at).toLocaleString()}
                      </td>
                      <td className="py-2.5 pl-3 text-right whitespace-nowrap">
                        {confirming ? (
                          <div className="inline-flex items-center gap-2">
                            <button
                              type="button"
                              disabled={deletingId === run.id}
                              onClick={() => handleDelete(run.id)}
                              className="text-xs font-medium text-red-400 hover:underline disabled:opacity-50"
                            >
                              {deletingId === run.id ? "Eliminando…" : "Confirmar"}
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteId(null)}
                              className="text-xs text-zinc-400 hover:text-zinc-200"
                            >
                              Cancelar
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(run.id)}
                            aria-label={`Eliminar corrida ${run.id.slice(0, 8)}`}
                            className="inline-flex items-center gap-1 text-xs text-red-400 hover:underline"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                            Eliminar
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
