"use client";

import { useState, useEffect, useCallback } from "react";
import { ApiError, api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import type { ObservabilitySummary, OrgQuotasUpdatePayload, WindowSuccessRate } from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Gauge,
  RefreshCw,
  RotateCcw,
  Save,
  ShieldAlert,
  SlidersHorizontal,
} from "lucide-react";

const NUMBER_FORMAT = new Intl.NumberFormat("es-ES");

interface QuotaFormState {
  max_agent_runs_per_month: string;
  max_llm_tokens_per_month: string;
  max_sandbox_runs_per_month: string;
  max_active_workflows: string;
}

function formFromSummary(data: ObservabilitySummary): QuotaFormState {
  const q = data.quotas.quotas;
  return {
    max_agent_runs_per_month: String(q.max_agent_runs_per_month),
    max_llm_tokens_per_month: String(q.max_llm_tokens_per_month),
    max_sandbox_runs_per_month: String(q.max_sandbox_runs_per_month),
    max_active_workflows: String(q.max_active_workflows),
  };
}

function quotaVisual(used: number, limit: number, utilization: number) {
  if (limit === 0) {
    return {
      barClass: "bg-zinc-600",
      textClass: "text-zinc-400",
      statusText: "Ilimitado",
      widthPct: used > 0 ? 100 : 0,
    };
  }
  if (used >= limit || utilization >= 100) {
    return {
      barClass: "bg-red-500",
      textClass: "text-red-400",
      statusText: "Límite alcanzado",
      widthPct: 100,
    };
  }
  if (utilization >= 80) {
    return {
      barClass: "bg-amber-400",
      textClass: "text-amber-400",
      statusText: "Cerca del límite",
      widthPct: Math.min(100, Math.max(4, utilization)),
    };
  }
  return {
    barClass: "bg-accent",
    textClass: "text-emerald-400",
    statusText: "Normal",
    widthPct: used > 0 ? Math.min(100, Math.max(3, utilization)) : 0,
  };
}

function successRateDisplay(stats: WindowSuccessRate) {
  const completed = stats.succeeded + stats.failed;
  if (completed === 0) {
    return { value: "—", tone: "text-zinc-300" };
  }
  const tone =
    stats.success_rate_pct >= 90
      ? "text-emerald-400"
      : stats.success_rate_pct >= 70
        ? "text-amber-400"
        : "text-red-400";
  return { value: `${stats.success_rate_pct.toFixed(1)}%`, tone };
}

export default function SettingsObservabilityPage() {
  const { currentOrganization } = useAuth();
  const [summary, setSummary] = useState<ObservabilitySummary | null>(null);
  const [form, setForm] = useState<QuotaFormState>({
    max_agent_runs_per_month: "500",
    max_llm_tokens_per_month: "2000000",
    max_sandbox_runs_per_month: "100",
    max_active_workflows: "50",
  });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [forbidden, setForbidden] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadSummary = useCallback(async (preserveNotice = false) => {
    setLoading(true);
    setError("");
    if (!preserveNotice) {
      setNotice("");
    }
    setForbidden(false);
    try {
      const data = await api.getObservabilitySummary();
      setSummary(data);
      setForm(formFromSummary(data));
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
        setSummary(null);
      } else {
        setError(e instanceof Error ? e.message : "Error cargando observabilidad");
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadSummary(false);
  }, [loadSummary, currentOrganization?.id]);

  const handleReset = () => {
    if (summary) {
      setForm(formFromSummary(summary));
    }
    setError("");
    setNotice("");
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setNotice("");

    const entries: [keyof OrgQuotasUpdatePayload, string][] = [
      ["max_agent_runs_per_month", form.max_agent_runs_per_month],
      ["max_llm_tokens_per_month", form.max_llm_tokens_per_month],
      ["max_sandbox_runs_per_month", form.max_sandbox_runs_per_month],
      ["max_active_workflows", form.max_active_workflows],
    ];

    const payload: OrgQuotasUpdatePayload = {};
    for (const [key, raw] of entries) {
      const trimmed = raw.trim();
      if (!/^\d+$/.test(trimmed)) {
        setError("Todas las cuotas deben ser números enteros mayores o iguales a 0.");
        return;
      }
      const parsed = Number(trimmed);
      if (!Number.isSafeInteger(parsed) || parsed < 0) {
        setError("Las cuotas no pueden ser negativas.");
        return;
      }
      payload[key] = parsed;
    }

    setSaving(true);
    try {
      const updatedQuotas = await api.updateObservabilityQuotas(payload);
      setSummary((prev) => (prev ? { ...prev, quotas: updatedQuotas } : prev));
      setNotice("Cuotas actualizadas y registradas en el historial de auditoría.");
      await loadSummary(true);
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
      } else {
        setError(e instanceof Error ? e.message : "Error actualizando cuotas");
      }
    } finally {
      setSaving(false);
    }
  };

  if (forbidden) {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Observabilidad y cuotas</h1>
          <p className="text-sm text-zinc-400">
            Métricas operativas, latencia HTTP y límites mensuales por organización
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
                Tu rol actual no tiene permisos para consultar las métricas operativas ni editar
                las cuotas de la organización. Solicita a un propietario o administrador ajustar tu
                rol o revisar el consumo.
              </p>
            </div>
          </div>
        </Card>
      </div>
    );
  }

  const quotaRows = summary
    ? [
        {
          key: "agent_runs",
          label: "Ejecuciones de agentes IA",
          used: summary.quotas.usage.agent_runs,
          limit: summary.quotas.quotas.max_agent_runs_per_month,
          utilization: summary.quotas.utilization.agent_runs,
          unit: "corridas / mes",
        },
        {
          key: "llm_tokens",
          label: "Tokens LLM consumidos",
          used: summary.quotas.usage.llm_tokens,
          limit: summary.quotas.quotas.max_llm_tokens_per_month,
          utilization: summary.quotas.utilization.llm_tokens,
          unit: "tokens / mes",
        },
        {
          key: "sandbox_runs",
          label: "Corridas de sandbox Docker",
          used: summary.quotas.usage.sandbox_runs,
          limit: summary.quotas.quotas.max_sandbox_runs_per_month,
          utilization: summary.quotas.utilization.sandbox_runs,
          unit: "corridas / mes",
        },
        {
          key: "workflows",
          label: "Flujos activos",
          used: summary.quotas.usage.workflows,
          limit: summary.quotas.quotas.max_active_workflows,
          utilization: summary.quotas.utilization.workflows,
          unit: "activos",
        },
      ]
    : [];

  const agentRate = summary ? successRateDisplay(summary.agent_runs_7d) : null;
  const workflowRate = summary ? successRateDisplay(summary.workflow_runs_7d) : null;
  const sandboxRate = summary ? successRateDisplay(summary.sandbox_runs_7d) : null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Observabilidad y cuotas</h1>
          <p className="text-sm text-zinc-400">
            Salud de ejecuciones en 7 días, latencia HTTP y control de límites mensuales de la
            organización
          </p>
        </div>
        <button
          type="button"
          onClick={() => loadSummary(false)}
          disabled={loading}
          className="flex items-center gap-2 rounded-lg border border-line bg-surface-raised px-4 py-2 text-sm text-zinc-200 hover:bg-surface-overlay disabled:opacity-50 whitespace-nowrap shrink-0"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
          Actualizar
        </button>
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

      {loading && !summary ? (
        <Card className="p-8 text-center text-sm text-zinc-500">
          Cargando métricas de observabilidad y cuotas…
        </Card>
      ) : summary ? (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            <Card className="p-4 space-y-1.5">
              <p className="text-xs font-medium text-zinc-400">Éxito Agentes (7d)</p>
              <p className={`text-2xl font-semibold tabular-nums ${agentRate?.tone}`}>
                {agentRate?.value}
              </p>
              <p className="text-xs text-zinc-500 tabular-nums">
                {summary.agent_runs_7d.succeeded} exitosas · {summary.agent_runs_7d.failed} fallidas
                · {summary.agent_runs_7d.total} total
              </p>
            </Card>

            <Card className="p-4 space-y-1.5">
              <p className="text-xs font-medium text-zinc-400">Éxito Flujos (7d)</p>
              <p className={`text-2xl font-semibold tabular-nums ${workflowRate?.tone}`}>
                {workflowRate?.value}
              </p>
              <p className="text-xs text-zinc-500 tabular-nums">
                {summary.workflow_runs_7d.succeeded} exitosas · {summary.workflow_runs_7d.failed}{" "}
                fallidas · {summary.workflow_runs_7d.total} total
              </p>
            </Card>

            <Card className="p-4 space-y-1.5">
              <p className="text-xs font-medium text-zinc-400">Éxito Sandbox (7d)</p>
              <p className={`text-2xl font-semibold tabular-nums ${sandboxRate?.tone}`}>
                {sandboxRate?.value}
              </p>
              <p className="text-xs text-zinc-500 tabular-nums">
                {summary.sandbox_runs_7d.succeeded} exitosas · {summary.sandbox_runs_7d.failed}{" "}
                fallidas · {summary.sandbox_runs_7d.total} total
              </p>
            </Card>

            <Card className="p-4 space-y-1.5">
              <p className="text-xs font-medium text-zinc-400">Aprobaciones y DLQ</p>
              <div className="flex items-baseline gap-3 tabular-nums">
                <span
                  className={`text-2xl font-semibold ${
                    summary.approvals_pending > 0 ? "text-amber-400" : "text-zinc-100"
                  }`}
                >
                  {summary.approvals_pending}
                </span>
                <span className="text-xs text-zinc-400">HITL pendientes</span>
              </div>
              <p className="text-xs tabular-nums flex items-center gap-1.5 text-zinc-500">
                {summary.webhook_dlq_dead_letters > 0 && (
                  <AlertTriangle className="h-3.5 w-3.5 text-red-400 shrink-0" />
                )}
                <span
                  className={
                    summary.webhook_dlq_dead_letters > 0 ? "text-red-400 font-medium" : ""
                  }
                >
                  {summary.webhook_dlq_dead_letters} webhooks en dead-letter
                </span>
              </p>
            </Card>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
            <div className="lg:col-span-7 space-y-6">
              <Card className="p-5 space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-sm font-semibold text-zinc-100 flex items-center gap-2">
                    <Gauge className="h-4 w-4 text-accent" />
                    Consumo y cuotas del periodo
                  </h2>
                  <span className="text-xs font-mono tabular-nums text-zinc-400">
                    Periodo {summary.quotas.period} (UTC)
                  </span>
                </div>

                <div className="space-y-4">
                  {quotaRows.map((item) => {
                    const visual = quotaVisual(item.used, item.limit, item.utilization);
                    return (
                      <div key={item.key} className="space-y-1.5">
                        <div className="flex flex-wrap items-baseline justify-between gap-2">
                          <span className="text-sm font-medium text-zinc-200">{item.label}</span>
                          <div className="flex items-center gap-2 text-xs tabular-nums">
                            <span className="font-mono text-zinc-200">
                              {NUMBER_FORMAT.format(item.used)}
                              {" / "}
                              {item.limit === 0 ? "∞" : NUMBER_FORMAT.format(item.limit)}
                            </span>
                            <span className="text-zinc-600" aria-hidden="true">
                              ·
                            </span>
                            <span className={`font-medium ${visual.textClass}`}>
                              {item.limit === 0
                                ? visual.statusText
                                : `${item.utilization.toFixed(1)}% · ${visual.statusText}`}
                            </span>
                          </div>
                        </div>

                        <div
                          className="h-2 w-full rounded-sm bg-surface overflow-hidden border border-line/60"
                          role="progressbar"
                          aria-label={item.label}
                          aria-valuenow={item.used}
                          aria-valuemin={0}
                          aria-valuemax={item.limit > 0 ? item.limit : undefined}
                        >
                          <div
                            className={`h-full transition-all duration-300 ${visual.barClass}`}
                            style={{ width: `${visual.widthPct}%` }}
                          />
                        </div>
                        <p className="text-xs text-zinc-500">{item.unit}</p>
                      </div>
                    );
                  })}
                </div>
              </Card>

              <Card className="p-5 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-sm font-semibold text-zinc-100 flex items-center gap-2">
                    <Activity className="h-4 w-4 text-accent" />
                    Latencia HTTP y telemetría
                  </h2>
                  <span className="text-xs text-zinc-500 font-mono">
                    {summary.telemetry.otel_service_name}
                  </span>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 border-y border-line py-4">
                  <div>
                    <p className="text-xs text-zinc-500">Solicitudes</p>
                    <p className="text-lg font-semibold font-mono tabular-nums text-zinc-100">
                      {NUMBER_FORMAT.format(summary.http_metrics.total_requests)}
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-zinc-500">Latencia p50</p>
                    <p className="text-lg font-semibold font-mono tabular-nums text-zinc-100">
                      {summary.http_metrics.p50_ms.toFixed(1)} ms
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-zinc-500">Latencia p95</p>
                    <p className="text-lg font-semibold font-mono tabular-nums text-zinc-100">
                      {summary.http_metrics.p95_ms.toFixed(1)} ms
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-zinc-500">Errores 5xx</p>
                    <p
                      className={`text-lg font-semibold font-mono tabular-nums ${
                        summary.http_metrics.errors_5xx > 0 ? "text-red-400" : "text-emerald-400"
                      }`}
                    >
                      {summary.http_metrics.errors_5xx}
                    </p>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-zinc-400">
                  <span>
                    OpenTelemetry:{" "}
                    <strong
                      className={
                        summary.telemetry.otel_active ? "text-emerald-400" : "text-zinc-300"
                      }
                    >
                      {summary.telemetry.otel_active
                        ? "Activo"
                        : summary.telemetry.otel_enabled
                          ? "Configurado (SDK ausente)"
                          : "Desactivado (no-op)"}
                    </strong>
                  </span>
                  <span aria-hidden="true" className="text-zinc-600">
                    ·
                  </span>
                  <span>
                    Prometheus <code className="font-mono text-zinc-300">/metrics</code>:{" "}
                    <strong
                      className={
                        summary.telemetry.metrics_enabled ? "text-emerald-400" : "text-zinc-400"
                      }
                    >
                      {summary.telemetry.metrics_enabled ? "Habilitado" : "Deshabilitado"}
                    </strong>
                  </span>
                  <span aria-hidden="true" className="text-zinc-600">
                    ·
                  </span>
                  <span className="tabular-nums">
                    Promedio HTTP: {summary.http_metrics.avg_ms.toFixed(1)} ms
                  </span>
                </div>
              </Card>
            </div>

            <Card className="lg:col-span-5 p-5">
              <h2 className="text-sm font-semibold text-zinc-100 mb-1 flex items-center gap-2">
                <SlidersHorizontal className="h-4 w-4 text-accent" />
                Límites de cuota de la organización
              </h2>
              <p className="text-xs text-zinc-500 mb-4">
                Cuando se alcanza un límite, las nuevas operaciones devuelven HTTP 429. Usa{" "}
                <span className="font-mono text-zinc-300">0</span> para establecer un recurso como
                ilimitado.
              </p>

              <form onSubmit={handleSave} className="space-y-4">
                <div>
                  <label htmlFor="quota-agent-runs" className="label">
                    Máx. ejecuciones de agentes / mes
                  </label>
                  <input
                    id="quota-agent-runs"
                    type="number"
                    min={0}
                    step={1}
                    value={form.max_agent_runs_per_month}
                    onChange={(e) =>
                      setForm({ ...form, max_agent_runs_per_month: e.target.value })
                    }
                    className="input font-mono tabular-nums"
                    required
                  />
                </div>

                <div>
                  <label htmlFor="quota-llm-tokens" className="label">
                    Máx. tokens LLM / mes
                  </label>
                  <input
                    id="quota-llm-tokens"
                    type="number"
                    min={0}
                    step={1}
                    value={form.max_llm_tokens_per_month}
                    onChange={(e) =>
                      setForm({ ...form, max_llm_tokens_per_month: e.target.value })
                    }
                    className="input font-mono tabular-nums"
                    required
                  />
                </div>

                <div>
                  <label htmlFor="quota-sandbox-runs" className="label">
                    Máx. corridas de sandbox / mes
                  </label>
                  <input
                    id="quota-sandbox-runs"
                    type="number"
                    min={0}
                    step={1}
                    value={form.max_sandbox_runs_per_month}
                    onChange={(e) =>
                      setForm({ ...form, max_sandbox_runs_per_month: e.target.value })
                    }
                    className="input font-mono tabular-nums"
                    required
                  />
                </div>

                <div>
                  <label htmlFor="quota-active-workflows" className="label">
                    Máx. flujos activos
                  </label>
                  <input
                    id="quota-active-workflows"
                    type="number"
                    min={0}
                    step={1}
                    value={form.max_active_workflows}
                    onChange={(e) => setForm({ ...form, max_active_workflows: e.target.value })}
                    className="input font-mono tabular-nums"
                    required
                  />
                </div>

                <div className="flex items-center gap-3 pt-1">
                  <button
                    type="submit"
                    disabled={saving}
                    className="flex-1 flex items-center justify-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-white hover:bg-accent-hover disabled:opacity-60 whitespace-nowrap"
                  >
                    <Save className="h-4 w-4" />
                    {saving ? "Guardando…" : "Guardar cuotas"}
                  </button>
                  <button
                    type="button"
                    onClick={handleReset}
                    disabled={saving}
                    className="flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3 py-2 text-xs text-zinc-300 hover:bg-surface-overlay disabled:opacity-50 whitespace-nowrap"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    Restablecer
                  </button>
                </div>
              </form>
            </Card>
          </div>
        </>
      ) : null}
    </div>
  );
}
