"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import type { SentinelConfig, SentinelRunSummary } from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Clock,
  Play,
  Radar,
  RefreshCw,
  RotateCcw,
  Save,
  ShieldAlert,
} from "lucide-react";

interface SentinelFormState {
  enabled: boolean;
  monitor_dlq: boolean;
  monitor_blocked_tasks: boolean;
  monitor_failed_runs: boolean;
  monitor_github_ci: boolean;
  auto_launch_agent: boolean;
  cooldown_minutes: string;
}

const DEFAULT_FORM: SentinelFormState = {
  enabled: false,
  monitor_dlq: true,
  monitor_blocked_tasks: true,
  monitor_failed_runs: true,
  monitor_github_ci: false,
  auto_launch_agent: false,
  cooldown_minutes: "60",
};

const CATEGORY_LABELS: Record<string, string> = {
  dlq: "Webhook DLQ",
  failed_run: "Corrida fallida",
  blocked_task: "Tarea bloqueada/vencida",
  github_ci: "CI GitHub",
};

function formFromConfig(cfg: SentinelConfig): SentinelFormState {
  return {
    enabled: cfg.enabled,
    monitor_dlq: cfg.monitor_dlq,
    monitor_blocked_tasks: cfg.monitor_blocked_tasks,
    monitor_failed_runs: cfg.monitor_failed_runs,
    monitor_github_ci: cfg.monitor_github_ci,
    auto_launch_agent: cfg.auto_launch_agent,
    cooldown_minutes: String(cfg.cooldown_minutes),
  };
}

function formatDateTime(value: string | null): string {
  if (!value) return "Nunca";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString("es-ES", {
    dateStyle: "short",
    timeStyle: "short",
  });
}

export default function SettingsSentinelPage() {
  const { currentOrganization } = useAuth();
  const [config, setConfig] = useState<SentinelConfig | null>(null);
  const [form, setForm] = useState<SentinelFormState>(DEFAULT_FORM);
  const [lastSummary, setLastSummary] = useState<SentinelRunSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [running, setRunning] = useState(false);
  const [forbidden, setForbidden] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadConfig = useCallback(async (preserveFeedback = false, preserveForm = false) => {
    setLoading(true);
    setError("");
    if (!preserveFeedback) {
      setNotice("");
    }
    setForbidden(false);
    try {
      const cfg = await api.getSentinelConfig();
      setConfig(cfg);
      if (!preserveForm) {
        setForm(formFromConfig(cfg));
      }
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
        setConfig(null);
      } else {
        setError(e instanceof Error ? e.message : "Error cargando configuración del Centinela");
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setLastSummary(null);
    setConfig(null);
    setForm(DEFAULT_FORM);
    setError("");
    setNotice("");
    setForbidden(false);
    void loadConfig(false);
  }, [loadConfig, currentOrganization?.id]);

  const handleReset = () => {
    setForm(config ? formFromConfig(config) : DEFAULT_FORM);
    setError("");
    setNotice("");
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setNotice("");

    const trimmed = form.cooldown_minutes.trim();
    if (!/^\d+$/.test(trimmed)) {
      setError("El cooldown debe ser un número entero entre 15 y 1440 minutos.");
      return;
    }
    const cooldown = Number(trimmed);
    if (!Number.isSafeInteger(cooldown) || cooldown < 15 || cooldown > 1440) {
      setError("El cooldown debe estar entre 15 y 1440 minutos.");
      return;
    }

    setSaving(true);
    try {
      const updated = await api.updateSentinelConfig({
        enabled: form.enabled,
        monitor_dlq: form.monitor_dlq,
        monitor_blocked_tasks: form.monitor_blocked_tasks,
        monitor_failed_runs: form.monitor_failed_runs,
        monitor_github_ci: form.monitor_github_ci,
        auto_launch_agent: form.auto_launch_agent,
        cooldown_minutes: cooldown,
      });
      setConfig(updated);
      setForm(formFromConfig(updated));
      setNotice("Configuración del Agente Centinela guardada y auditada.");
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
      } else {
        setError(e instanceof Error ? e.message : "Error guardando configuración del Centinela");
      }
    } finally {
      setSaving(false);
    }
  };

  const handleRunNow = async () => {
    setError("");
    setNotice("");
    setRunning(true);
    try {
      const summary = await api.runSentinelNow();
      setLastSummary(summary);
      if (summary.deduplicated_cooldown) {
        setNotice(
          `Análisis completado (${summary.total_findings} hallazgo(s)): alerta omitida por ventana de cooldown.`,
        );
      } else if (summary.alert_triggered) {
        setNotice(
          `Análisis completado: ${summary.total_findings} hallazgo(s) detectado(s) y alerta enviada a ${summary.recipients} administrador(es).`,
        );
      } else {
        setNotice("Análisis completado sin anomalías activas en la organización.");
      }
      await loadConfig(true, true);
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
      } else {
        setError(e instanceof Error ? e.message : "Error ejecutando análisis Centinela");
      }
    } finally {
      setRunning(false);
    }
  };

  if (forbidden) {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Agente Centinela Proactivo</h1>
          <p className="text-sm text-zinc-400">
            Vigilancia periódica de webhooks DLQ, corridas fallidas, tareas bloqueadas y CI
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
                Tu rol actual no tiene permisos para configurar ni ejecutar el Agente Centinela en
                esta organización. Solicita a un propietario o administrador gestionar las reglas de
                vigilancia.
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
        <div className="min-w-0">
          <h1 className="text-xl font-bold text-zinc-100">Agente Centinela Proactivo</h1>
          <p className="text-sm text-zinc-400">
            Barridos automáticos cada 15 min para detectar DLQ, fallos, bloqueos y CI en GitHub con
            deduplicación por cooldown
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => void loadConfig(false)}
            disabled={loading || running}
            className="flex items-center gap-2 rounded-lg border border-line bg-surface-raised px-3.5 py-2 text-sm text-zinc-200 hover:bg-surface-overlay disabled:opacity-50 whitespace-nowrap"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            Recargar
          </button>
          <button
            type="button"
            onClick={() => void handleRunNow()}
            disabled={loading || running || saving}
            className="flex items-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-white hover:bg-accent-hover disabled:opacity-60 whitespace-nowrap"
          >
            <Play className="h-4 w-4" />
            {running ? "Analizando…" : "Ejecutar análisis ahora"}
          </button>
        </div>
      </div>

      {notice && (
        <div
          role="status"
          className="flex items-center gap-2.5 rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm text-emerald-200"
        >
          <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
          <span>{notice}</span>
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

      {loading && !config ? (
        <Card className="p-8 text-center text-sm text-zinc-500">
          Cargando configuración del Agente Centinela…
        </Card>
      ) : config ? (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            <Card className="p-4 space-y-1.5">
              <p className="text-xs font-medium text-zinc-400">Vigilancia automática</p>
              <p
                className={`text-xl font-semibold ${
                  config.enabled ? "text-emerald-400" : "text-zinc-300"
                }`}
              >
                {config.enabled ? "Activa (cron 15m)" : "Pausada"}
              </p>
              <p className="text-xs text-zinc-500">
                {config.auto_launch_agent
                  ? "Auto-lanzamiento autorizado ON"
                  : "Solo notificación a admins"}
              </p>
            </Card>

            <Card className="p-4 space-y-1.5">
              <p className="text-xs font-medium text-zinc-400">Ventana cooldown</p>
              <p className="text-xl font-semibold font-mono tabular-nums text-zinc-100">
                {config.cooldown_minutes} min
              </p>
              <p className="text-xs text-zinc-500">Deduplica alertas repetidas</p>
            </Card>

            <Card className="p-4 space-y-1.5">
              <p className="text-xs font-medium text-zinc-400">Último barrido</p>
              <p className="text-base font-semibold tabular-nums text-zinc-100 truncate">
                {formatDateTime(config.last_run_at)}
              </p>
              <p className="text-xs text-zinc-500">Programado o manual</p>
            </Card>

            <Card className="p-4 space-y-1.5">
              <p className="text-xs font-medium text-zinc-400">Última alerta emitida</p>
              <p className="text-base font-semibold tabular-nums text-zinc-100 truncate">
                {formatDateTime(config.last_alert_at)}
              </p>
              <p className="text-xs text-zinc-500">Respeta horarios silenciosos</p>
            </Card>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
            <Card className="lg:col-span-5 p-5 space-y-4">
              <div className="space-y-1">
                <h2 className="text-sm font-semibold text-zinc-100 flex items-center gap-2">
                  <Radar className="h-4 w-4 text-accent" />
                  Reglas de monitoreo y cooldown
                </h2>
                <p className="text-xs text-zinc-500">
                  Configura qué señales inspecciona el Centinela y si puede lanzar agentes en tareas
                  autorizadas.
                </p>
              </div>

              <form onSubmit={handleSave} className="space-y-3.5">
                <label className="flex items-start gap-3 rounded-lg border border-line bg-surface p-3 cursor-pointer hover:border-slate-600">
                  <input
                    type="checkbox"
                    checked={form.enabled}
                    onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
                    className="mt-0.5 h-4 w-4 rounded border-line bg-surface-raised text-accent focus:ring-accent"
                  />
                  <div className="min-w-0">
                    <span className="block text-sm font-medium text-zinc-100">
                      Habilitar barrido periódico
                    </span>
                    <span className="block text-xs text-zinc-400">
                      Ejecuta el análisis cada 15 minutos en segundo plano para esta organización.
                    </span>
                  </div>
                </label>

                <div className="space-y-2 border-y border-line py-3">
                  <p className="text-xs font-medium text-zinc-400">Señales inspeccionadas</p>

                  <label className="flex items-center justify-between gap-3 py-1 cursor-pointer">
                    <span className="text-sm text-zinc-200">Webhooks en Dead-Letter (DLQ)</span>
                    <input
                      type="checkbox"
                      checked={form.monitor_dlq}
                      onChange={(e) => setForm({ ...form, monitor_dlq: e.target.checked })}
                      className="h-4 w-4 rounded border-line bg-surface text-accent"
                    />
                  </label>

                  <label className="flex items-center justify-between gap-3 py-1 cursor-pointer">
                    <span className="text-sm text-zinc-200">
                      Corridas fallidas (agentes y flujos)
                    </span>
                    <input
                      type="checkbox"
                      checked={form.monitor_failed_runs}
                      onChange={(e) => setForm({ ...form, monitor_failed_runs: e.target.checked })}
                      className="h-4 w-4 rounded border-line bg-surface text-accent"
                    />
                  </label>

                  <label className="flex items-center justify-between gap-3 py-1 cursor-pointer">
                    <span className="text-sm text-zinc-200">Tareas bloqueadas o vencidas</span>
                    <input
                      type="checkbox"
                      checked={form.monitor_blocked_tasks}
                      onChange={(e) =>
                        setForm({ ...form, monitor_blocked_tasks: e.target.checked })
                      }
                      className="h-4 w-4 rounded border-line bg-surface text-accent"
                    />
                  </label>

                  <label className="flex items-center justify-between gap-3 py-1 cursor-pointer">
                    <span className="text-sm text-zinc-200">Fallos recientes de GitHub CI</span>
                    <input
                      type="checkbox"
                      checked={form.monitor_github_ci}
                      onChange={(e) => setForm({ ...form, monitor_github_ci: e.target.checked })}
                      className="h-4 w-4 rounded border-line bg-surface text-accent"
                    />
                  </label>
                </div>

                <label className="flex items-start gap-3 rounded-lg border border-amber-500/25 bg-amber-500/5 p-3 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={form.auto_launch_agent}
                    onChange={(e) => setForm({ ...form, auto_launch_agent: e.target.checked })}
                    className="mt-0.5 h-4 w-4 rounded border-line bg-surface text-accent"
                  />
                  <div className="min-w-0">
                    <span className="flex items-center gap-1.5 text-sm font-medium text-amber-200">
                      <Bot className="h-3.5 w-3.5 text-amber-400 shrink-0" />
                      Auto-lanzar agente en tareas autorizadas
                    </span>
                    <span className="block text-xs text-zinc-400 mt-0.5">
                      Contrato Linear estricto: solo actúa sobre tareas con{" "}
                      <code className="font-mono text-zinc-300">assignee_type=&quot;agent&quot;</code>{" "}
                      y etiqueta autorizada. Nunca toca tareas humanas.
                    </span>
                  </div>
                </label>

                <div>
                  <label htmlFor="sentinel-cooldown" className="label">
                    Cooldown de alertas (minutos, 15–1440)
                  </label>
                  <div className="flex items-center gap-2">
                    <Clock className="h-4 w-4 text-zinc-500 shrink-0" />
                    <input
                      id="sentinel-cooldown"
                      type="number"
                      min={15}
                      max={1440}
                      step={1}
                      value={form.cooldown_minutes}
                      onChange={(e) => setForm({ ...form, cooldown_minutes: e.target.value })}
                      className="input font-mono tabular-nums"
                      required
                    />
                  </div>
                </div>

                <div className="flex items-center gap-3 pt-1">
                  <button
                    type="submit"
                    disabled={saving || running}
                    className="flex-1 flex items-center justify-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-white hover:bg-accent-hover disabled:opacity-60 whitespace-nowrap"
                  >
                    <Save className="h-4 w-4" />
                    {saving ? "Guardando…" : "Guardar configuración"}
                  </button>
                  <button
                    type="button"
                    onClick={handleReset}
                    disabled={saving || running}
                    className="flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3 py-2 text-xs text-zinc-300 hover:bg-surface-overlay disabled:opacity-50 whitespace-nowrap"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    Restablecer
                  </button>
                </div>
              </form>
            </Card>

            <Card className="lg:col-span-7 p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-zinc-100 flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 text-accent" />
                  Resultado del último análisis
                </h2>
                {lastSummary && (
                  <span className="text-xs font-mono tabular-nums text-zinc-400">
                    {formatDateTime(lastSummary.checked_at)}
                  </span>
                )}
              </div>

              {!lastSummary ? (
                <div className="rounded-lg border border-dashed border-line bg-surface/60 p-8 text-center space-y-2">
                  <p className="text-sm font-medium text-zinc-200">
                    Sin ejecución manual en esta sesión
                  </p>
                  <p className="text-xs text-zinc-500 max-w-md mx-auto">
                    Pulsa{" "}
                    <span className="text-zinc-300 font-medium">
                      &quot;Ejecutar análisis ahora&quot;
                    </span>{" "}
                    para inspeccionar entregas DLQ, corridas fallidas, tareas bloqueadas y fallos CI
                    en tiempo real para esta organización.
                  </p>
                </div>
              ) : (
                <div className="space-y-4">
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                    <div className="rounded-lg border border-line bg-surface p-3">
                      <p className="text-xs text-zinc-400">DLQ dead-letters</p>
                      <p className="text-lg font-semibold font-mono tabular-nums text-zinc-100">
                        {lastSummary.dlq_dead_letters}
                      </p>
                    </div>
                    <div className="rounded-lg border border-line bg-surface p-3">
                      <p className="text-xs text-zinc-400">Agentes fallidos</p>
                      <p className="text-lg font-semibold font-mono tabular-nums text-zinc-100">
                        {lastSummary.failed_agent_runs}
                      </p>
                    </div>
                    <div className="rounded-lg border border-line bg-surface p-3">
                      <p className="text-xs text-zinc-400">Flujos fallidos</p>
                      <p className="text-lg font-semibold font-mono tabular-nums text-zinc-100">
                        {lastSummary.failed_workflow_runs}
                      </p>
                    </div>
                    <div className="rounded-lg border border-line bg-surface p-3">
                      <p className="text-xs text-zinc-400">Tareas bloqueadas / vencidas</p>
                      <p className="text-lg font-semibold font-mono tabular-nums text-zinc-100">
                        {lastSummary.blocked_tasks + lastSummary.overdue_tasks}
                      </p>
                    </div>
                    <div className="rounded-lg border border-line bg-surface p-3">
                      <p className="text-xs text-zinc-400">Fallos GitHub CI</p>
                      <p className="text-lg font-semibold font-mono tabular-nums text-zinc-100">
                        {lastSummary.github_ci_failures}
                      </p>
                    </div>
                    <div className="rounded-lg border border-line bg-surface p-3">
                      <p className="text-xs text-zinc-400">Agentes lanzados</p>
                      <p className="text-lg font-semibold font-mono tabular-nums text-emerald-400">
                        {lastSummary.agents_launched}
                      </p>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-zinc-400 border-y border-line py-2.5">
                    <span>
                      Estado alerta:{" "}
                      <strong
                        className={
                          lastSummary.alert_triggered
                            ? "text-emerald-400"
                            : lastSummary.deduplicated_cooldown
                              ? "text-amber-300"
                              : "text-zinc-300"
                        }
                      >
                        {lastSummary.alert_triggered
                          ? `Enviada (${lastSummary.recipients} destinatarios)`
                          : lastSummary.deduplicated_cooldown
                            ? "Deduplicada por cooldown"
                            : "Sin hallazgos"}
                      </strong>
                    </span>
                    <span className="tabular-nums">
                      Total hallazgos: {lastSummary.total_findings}
                    </span>
                  </div>

                  {lastSummary.findings.length === 0 ? (
                    <p className="text-sm text-zinc-400">
                      No se detectaron anomalías bajo los monitores habilitados.
                    </p>
                  ) : (
                    <div className="space-y-2 max-h-96 overflow-y-auto pr-1">
                      {lastSummary.findings.map((item) => (
                        <div
                          key={`${item.category}:${item.resource_id}`}
                          className="rounded-lg border border-line bg-surface px-3.5 py-2.5 space-y-1"
                        >
                          <div className="flex items-center justify-between gap-2 min-w-0">
                            <span className="text-sm font-medium text-zinc-100 truncate">
                              {item.title}
                            </span>
                            <span className="text-[11px] font-mono text-zinc-400 shrink-0">
                              {CATEGORY_LABELS[item.category] ?? item.category}
                            </span>
                          </div>
                          <p className="text-xs text-zinc-400 break-words">
                            {item.detail ? `${item.detail} · ` : ""}
                            <span className="font-mono text-zinc-500">{item.resource_id}</span>
                          </p>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </Card>
          </div>
        </>
      ) : null}
    </div>
  );
}
