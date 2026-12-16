"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import { ApiError, api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import { useAuth } from "@/contexts/AuthContext";
import {
  AUDIT_ACTOR_LABELS,
  type AuditExportFormat,
  type AuditLogEntry,
  type AuditLogPage,
  type AuditLogQueryParams,
  type AuditRetentionPolicy,
  type AuditSummary,
} from "@/lib/types";
import {
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Database,
  Download,
  Filter,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";

const NUMBER_FORMAT = new Intl.NumberFormat("es-ES");

interface AuditFilterForm {
  search: string;
  action: string;
  resource_type: string;
  actor_type: string;
  date_from: string;
  date_to: string;
}

const EMPTY_FILTERS: AuditFilterForm = {
  search: "",
  action: "",
  resource_type: "",
  actor_type: "",
  date_from: "",
  date_to: "",
};

function toIsoBoundary(value: string): string | undefined {
  const trimmed = value.trim();
  if (!trimmed) return undefined;
  const parsed = new Date(trimmed);
  if (Number.isNaN(parsed.getTime())) return undefined;
  return parsed.toISOString();
}

function buildQueryParams(
  filters: AuditFilterForm,
  limit: number,
  offset: number,
): AuditLogQueryParams {
  return {
    search: filters.search.trim() || undefined,
    action: filters.action.trim() || undefined,
    resource_type: filters.resource_type.trim() || undefined,
    actor_type: filters.actor_type.trim() || undefined,
    date_from: toIsoBoundary(filters.date_from),
    date_to: toIsoBoundary(filters.date_to),
    limit,
    offset,
  };
}

function topEntry(map: Record<string, number>): { key: string; count: number } | null {
  const entries = Object.entries(map);
  if (entries.length === 0) return null;
  entries.sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  return { key: entries[0][0], count: entries[0][1] };
}

function formatDateTime(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString("es-ES", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function triggerBlobDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function SettingsAuditPage() {
  const { currentOrganization } = useAuth();
  const [summaryHours, setSummaryHours] = useState<number>(24);
  const [summary, setSummary] = useState<AuditSummary | null>(null);
  const [pageData, setPageData] = useState<AuditLogPage | null>(null);
  const [draftFilters, setDraftFilters] = useState<AuditFilterForm>(EMPTY_FILTERS);
  const [appliedFilters, setAppliedFilters] = useState<AuditFilterForm>(EMPTY_FILTERS);
  const [limit, setLimit] = useState<number>(20);
  const [offset, setOffset] = useState<number>(0);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [exportingFmt, setExportingFmt] = useState<AuditExportFormat | null>(null);
  const [forbidden, setForbidden] = useState<boolean>(false);
  const [error, setError] = useState<string>("");
  const [notice, setNotice] = useState<string>("");
  const [retentionPolicy, setRetentionPolicy] = useState<AuditRetentionPolicy | null>(null);
  const [retentionInput, setRetentionInput] = useState<string>("0");
  const [isCustomRetention, setIsCustomRetention] = useState<boolean>(false);
  const [retentionSaving, setRetentionSaving] = useState<boolean>(false);
  const [retentionError, setRetentionError] = useState<string>("");
  const [retentionNotice, setRetentionNotice] = useState<string>("");

  const loadLogsOnly = useCallback(
    async (
      filters: AuditFilterForm,
      currentLimit: number,
      currentOffset: number,
      preserveNotice = false,
    ) => {
      setLoading(true);
      setError("");
      if (!preserveNotice) {
        setNotice("");
      }
      setForbidden(false);
      try {
        const logsResp = await api.listAuditLogs(
          buildQueryParams(filters, currentLimit, currentOffset),
        );
        setPageData(logsResp);
      } catch (e: unknown) {
        if (e instanceof ApiError && e.status === 403) {
          setForbidden(true);
          setPageData(null);
          setSummary(null);
        } else {
          setError(e instanceof Error ? e.message : "Error cargando el registro de auditoría");
        }
      } finally {
        setLoading(false);
      }
    },
    [],
  );

  const loadSummaryOnly = useCallback(async (hours: number) => {
    setError("");
    try {
      const summaryResp = await api.getAuditSummary(hours);
      setSummary(summaryResp);
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
        setPageData(null);
        setSummary(null);
      } else {
        setError(e instanceof Error ? e.message : "Error cargando el resumen de auditoría");
      }
    }
  }, []);

  const loadAuditData = useCallback(
    async (
      filters: AuditFilterForm,
      currentLimit: number,
      currentOffset: number,
      hours: number,
      preserveNotice = false,
    ) => {
      setLoading(true);
      setError("");
      if (!preserveNotice) {
        setNotice("");
      }
      setForbidden(false);
      try {
        const [logsResp, summaryResp, retentionResp] = await Promise.all([
          api.listAuditLogs(buildQueryParams(filters, currentLimit, currentOffset)),
          api.getAuditSummary(hours),
          api.getAuditRetention(),
        ]);
        setPageData(logsResp);
        setSummary(summaryResp);
        setRetentionPolicy(retentionResp);
        setRetentionInput(String(retentionResp.retention_days));
        setIsCustomRetention(![0, 90, 180, 365].includes(retentionResp.retention_days));
      } catch (e: unknown) {
        if (e instanceof ApiError && e.status === 403) {
          setForbidden(true);
          setPageData(null);
          setSummary(null);
          setRetentionPolicy(null);
        } else {
          setError(e instanceof Error ? e.message : "Error cargando el registro de auditoría");
        }
      } finally {
        setLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    setDraftFilters(EMPTY_FILTERS);
    setAppliedFilters(EMPTY_FILTERS);
    setOffset(0);
    setExpandedId(null);
    setSummary(null);
    setPageData(null);
    setRetentionPolicy(null);
    setRetentionInput("0");
    setIsCustomRetention(false);
    setRetentionError("");
    setRetentionNotice("");
    setNotice("");
    setError("");
    void loadAuditData(EMPTY_FILTERS, limit, 0, summaryHours, false);
    // Reset filters and retention state only when the active organization changes; limit and summaryHours have dedicated handlers.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentOrganization?.id, loadAuditData]);

  const handleApplyFilters = (e: React.FormEvent) => {
    e.preventDefault();
    const fromIso = toIsoBoundary(draftFilters.date_from);
    const toIso = toIsoBoundary(draftFilters.date_to);
    if (fromIso && toIso && fromIso > toIso) {
      setError("La fecha 'Desde' no puede ser posterior a la fecha 'Hasta'.");
      return;
    }
    const nextFilters = { ...draftFilters };
    setAppliedFilters(nextFilters);
    setOffset(0);
    setExpandedId(null);
    void loadLogsOnly(nextFilters, limit, 0, false);
  };

  const handleClearFilters = () => {
    setDraftFilters(EMPTY_FILTERS);
    setAppliedFilters(EMPTY_FILTERS);
    setOffset(0);
    setExpandedId(null);
    void loadLogsOnly(EMPTY_FILTERS, limit, 0, false);
  };

  const handlePageChange = (nextOffset: number) => {
    const safeOffset = Math.max(0, nextOffset);
    setOffset(safeOffset);
    setExpandedId(null);
    void loadLogsOnly(appliedFilters, limit, safeOffset, true);
  };

  const handleLimitChange = (nextLimit: number) => {
    setLimit(nextLimit);
    setOffset(0);
    setExpandedId(null);
    void loadLogsOnly(appliedFilters, nextLimit, 0, true);
  };

  const handleSummaryHoursChange = (nextHours: number) => {
    setSummaryHours(nextHours);
    void loadSummaryOnly(nextHours);
  };

  const handleExport = async (fmt: AuditExportFormat) => {
    setExportingFmt(fmt);
    setError("");
    setNotice("");
    try {
      const { blob, filename } = await api.exportAuditLogs(
        fmt,
        buildQueryParams(appliedFilters, limit, 0),
      );
      triggerBlobDownload(blob, filename);
      setNotice(
        `Exportación ${fmt.toUpperCase()} generada (${filename}) y registrada como audit.exported.`,
      );
      await loadAuditData(appliedFilters, limit, offset, summaryHours, true);
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
      } else {
        setError(e instanceof Error ? e.message : "Error exportando auditoría");
      }
    } finally {
      setExportingFmt(null);
    }
  };

  const handleSaveRetention = async (e: React.FormEvent) => {
    e.preventDefault();
    setRetentionError("");
    setRetentionNotice("");
    const trimmed = retentionInput.trim();
    if (!/^\d+$/.test(trimmed)) {
      setRetentionError("Ingresa un número entero válido (0 o entre 30 y 3650 días).");
      return;
    }
    const parsedDays = Number(trimmed);
    if (parsedDays !== 0 && (parsedDays < 30 || parsedDays > 3650)) {
      setRetentionError("La retención debe ser 0 (sin purga) o entre 30 y 3650 días.");
      return;
    }
    setRetentionSaving(true);
    try {
      const updated = await api.updateAuditRetention(parsedDays);
      setRetentionPolicy(updated);
      setRetentionInput(String(updated.retention_days));
      setIsCustomRetention(![0, 90, 180, 365].includes(updated.retention_days));
      setRetentionNotice(
        updated.auto_purge_enabled
          ? `Política guardada: purga automática tras ${updated.retention_days} días (evento audit.retention_updated registrado).`
          : "Política guardada: sin purga automática (retención ilimitada).",
      );
      await loadAuditData(appliedFilters, limit, offset, summaryHours, true);
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
      } else {
        setRetentionError(
          e instanceof Error ? e.message : "No se pudo guardar la política de retención",
        );
      }
    } finally {
      setRetentionSaving(false);
    }
  };

  if (forbidden) {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Auditoría y cumplimiento</h1>
          <p className="text-sm text-zinc-400">
            Registro inmutable de acciones por organización con exportación CSV/JSON segura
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
                Solo propietarios y administradores pueden consultar y exportar el historial de
                auditoría de la organización.
              </p>
            </div>
          </div>
        </Card>
      </div>
    );
  }

  const items: AuditLogEntry[] = pageData?.items ?? [];
  const total = pageData?.total ?? 0;
  const startRow = total === 0 ? 0 : offset + 1;
  const endRow = Math.min(offset + items.length, total);

  const topAction = summary ? topEntry(summary.by_action) : null;
  const topResource = summary ? topEntry(summary.by_resource_type) : null;
  const topActor = summary ? topEntry(summary.by_actor_type) : null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-zinc-100 flex items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-accent" />
            Auditoría y cumplimiento
          </h1>
          <p className="text-sm text-zinc-400">
            Historial inmutable por tenant con filtros combinables y exportación autenticada
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void loadAuditData(appliedFilters, limit, offset, summaryHours, false)}
            disabled={loading}
            className="flex items-center gap-1.5 rounded-lg border border-line bg-surface-raised px-3 py-2 text-xs font-medium text-zinc-200 hover:bg-surface-overlay disabled:opacity-50 whitespace-nowrap"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Actualizar
          </button>
          <button
            type="button"
            onClick={() => void handleExport("csv")}
            disabled={exportingFmt !== null || loading}
            className="flex items-center gap-1.5 rounded-lg border border-line bg-surface-raised px-3 py-2 text-xs font-medium text-zinc-100 hover:bg-surface-overlay disabled:opacity-50 whitespace-nowrap"
          >
            <Download className="h-3.5 w-3.5 text-accent-cyan" />
            {exportingFmt === "csv" ? "Exportando CSV…" : "Exportar CSV"}
          </button>
          <button
            type="button"
            onClick={() => void handleExport("json")}
            disabled={exportingFmt !== null || loading}
            className="flex items-center gap-1.5 rounded-lg bg-accent px-3 py-2 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50 whitespace-nowrap"
          >
            <Download className="h-3.5 w-3.5" />
            {exportingFmt === "json" ? "Exportando JSON…" : "Exportar JSON"}
          </button>
        </div>
      </div>

      {notice && (
        <div
          role="status"
          className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm text-emerald-200"
        >
          {notice}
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

      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs font-medium uppercase tracking-wider text-zinc-500">
            Resumen de actividad
          </span>
          <div className="flex items-center gap-2 text-xs text-zinc-400">
            <label htmlFor="audit-summary-window">Ventana:</label>
            <select
              id="audit-summary-window"
              value={summaryHours}
              onChange={(e) => handleSummaryHoursChange(Number(e.target.value))}
              className="rounded-lg border border-line bg-surface-raised px-2.5 py-1 text-xs text-zinc-200 focus:border-accent-cyan focus:outline-none"
            >
              <option value={24}>Últimas 24 h</option>
              <option value={168}>Últimos 7 días</option>
              <option value={720}>Últimos 30 días</option>
            </select>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
          <Card className="p-4 space-y-1">
            <p className="text-xs text-zinc-400">Eventos registrados</p>
            <p className="text-2xl font-semibold tabular-nums text-zinc-100">
              {summary ? NUMBER_FORMAT.format(summary.total_events) : "—"}
            </p>
            <p className="text-xs text-zinc-500">
              Ventana de {summary?.window_hours ?? summaryHours} horas
            </p>
          </Card>

          <Card className="p-4 space-y-1">
            <p className="text-xs text-zinc-400">Acción principal</p>
            <p className="text-sm font-mono font-semibold text-zinc-100 truncate">
              {topAction ? topAction.key : "Sin actividad"}
            </p>
            <p className="text-xs text-zinc-500 tabular-nums">
              {topAction
                ? `${NUMBER_FORMAT.format(topAction.count)} eventos · ${Object.keys(summary?.by_action ?? {}).length} acciones distintas`
                : "0 eventos"}
            </p>
          </Card>

          <Card className="p-4 space-y-1">
            <p className="text-xs text-zinc-400">Recurso más auditado</p>
            <p className="text-sm font-mono font-semibold text-zinc-100 truncate">
              {topResource ? topResource.key : "Sin actividad"}
            </p>
            <p className="text-xs text-zinc-500 tabular-nums">
              {topResource
                ? `${NUMBER_FORMAT.format(topResource.count)} registros · ${Object.keys(summary?.by_resource_type ?? {}).length} tipos`
                : "0 registros"}
            </p>
          </Card>

          <Card className="p-4 space-y-1">
            <p className="text-xs text-zinc-400">Origen predominante</p>
            <p className="text-sm font-semibold text-zinc-100 truncate">
              {topActor ? (AUDIT_ACTOR_LABELS[topActor.key] ?? topActor.key) : "Sin actividad"}
            </p>
            <p className="text-xs text-zinc-500 tabular-nums truncate">
              {summary && summary.total_events > 0
                ? Object.entries(summary.by_actor_type)
                    .map(([k, v]) => `${AUDIT_ACTOR_LABELS[k] ?? k}: ${v}`)
                    .join(" · ")
                : "Sin actores en ventana"}
            </p>
          </Card>
        </div>
      </div>

      {/* Política de retención automática (Fase 3E) */}
      <Card className="p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-zinc-400">
            <Database className="h-3.5 w-3.5 text-accent-cyan" />
            Política de retención
          </div>
          <span className="text-xs text-zinc-400 tabular-nums">
            Estado actual:{" "}
            <strong className="text-zinc-200 font-medium">
              {retentionPolicy
                ? retentionPolicy.auto_purge_enabled
                  ? `${retentionPolicy.retention_days} días (purga diaria UTC)`
                  : "0 — Sin purga automática"
                : "Cargando…"}
            </strong>
          </span>
        </div>

        <form onSubmit={handleSaveRetention} className="flex flex-wrap items-end justify-between gap-3">
          <div className="flex flex-wrap items-end gap-3">
            <div>
              <label htmlFor="audit-retention-preset" className="label">
                Preajuste
              </label>
              <select
                id="audit-retention-preset"
                value={
                  !isCustomRetention && ["0", "90", "180", "365"].includes(retentionInput.trim())
                    ? retentionInput.trim()
                    : "custom"
                }
                disabled={retentionSaving}
                onChange={(e) => {
                  setRetentionError("");
                  setRetentionNotice("");
                  if (e.target.value === "custom") {
                    setIsCustomRetention(true);
                    if (["0", "90", "180", "365"].includes(retentionInput.trim())) {
                      setRetentionInput("60");
                    }
                  } else {
                    setIsCustomRetention(false);
                    setRetentionInput(e.target.value);
                  }
                }}
                className="input text-xs min-w-[190px]"
              >
                <option value="0">0 = Sin purga automática</option>
                <option value="90">90 días</option>
                <option value="180">180 días</option>
                <option value="365">365 días</option>
                <option value="custom">Personalizado (30–3650)</option>
              </select>
            </div>

            <div>
              <label htmlFor="audit-retention-days" className="label">
                Días de retención
              </label>
              <input
                id="audit-retention-days"
                type="number"
                min={0}
                max={3650}
                step={1}
                value={retentionInput}
                disabled={retentionSaving}
                onChange={(e) => {
                  const val = e.target.value;
                  setRetentionError("");
                  setRetentionNotice("");
                  setRetentionInput(val);
                  setIsCustomRetention(!["0", "90", "180", "365"].includes(val.trim()));
                }}
                className="input font-mono text-xs w-32 tabular-nums"
              />
            </div>

            <p className="text-[11px] text-zinc-400 pb-2">
              Usa <code className="font-mono">0</code> para conservar indefinidamente o entre{" "}
              <code className="font-mono">30</code> y <code className="font-mono">3650</code> días.
            </p>
          </div>

          <button
            type="submit"
            disabled={retentionSaving || loading}
            className="flex items-center gap-1.5 rounded-lg bg-accent px-3.5 py-2 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50 whitespace-nowrap"
          >
            <Save className="h-3.5 w-3.5" />
            {retentionSaving ? "Guardando…" : "Guardar retención"}
          </button>
        </form>

        {retentionError && (
          <div
            role="alert"
            className="rounded-lg border border-red-500/30 bg-red-500/10 p-2.5 text-xs text-red-200"
          >
            {retentionError}
          </div>
        )}
        {retentionNotice && (
          <div
            role="status"
            className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-2.5 text-xs text-emerald-200"
          >
            {retentionNotice}
          </div>
        )}
      </Card>

      <Card className="p-4">
        <form onSubmit={handleApplyFilters} className="space-y-3">
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-zinc-400">
            <Filter className="h-3.5 w-3.5 text-accent" />
            Filtros de auditoría
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-3">
            <div>
              <label htmlFor="audit-search" className="label">
                Búsqueda libre
              </label>
              <div className="relative">
                <Search className="h-3.5 w-3.5 text-zinc-500 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  id="audit-search"
                  type="text"
                  value={draftFilters.search}
                  onChange={(e) => setDraftFilters({ ...draftFilters, search: e.target.value })}
                  placeholder="acción, ID o JSON…"
                  className="input pl-8 text-xs"
                />
              </div>
            </div>

            <div>
              <label htmlFor="audit-action" className="label">
                Acción exacta
              </label>
              <input
                id="audit-action"
                type="text"
                value={draftFilters.action}
                onChange={(e) => setDraftFilters({ ...draftFilters, action: e.target.value })}
                placeholder="ej. audit.exported"
                className="input font-mono text-xs"
              />
            </div>

            <div>
              <label htmlFor="audit-resource" className="label">
                Tipo de recurso
              </label>
              <input
                id="audit-resource"
                type="text"
                value={draftFilters.resource_type}
                onChange={(e) =>
                  setDraftFilters({ ...draftFilters, resource_type: e.target.value })
                }
                placeholder="ej. workflow, audit_log"
                className="input font-mono text-xs"
              />
            </div>

            <div>
              <label htmlFor="audit-actor-type" className="label">
                Tipo de actor
              </label>
              <select
                id="audit-actor-type"
                value={draftFilters.actor_type}
                onChange={(e) => setDraftFilters({ ...draftFilters, actor_type: e.target.value })}
                className="input text-xs"
              >
                <option value="">Todos</option>
                <option value="user">Usuario (user)</option>
                <option value="agent">Agente IA (agent)</option>
                <option value="system">Sistema (system)</option>
                <option value="webhook">Webhook (webhook)</option>
              </select>
            </div>

            <div>
              <label htmlFor="audit-date-from" className="label">
                Desde
              </label>
              <input
                id="audit-date-from"
                type="datetime-local"
                value={draftFilters.date_from}
                onChange={(e) => setDraftFilters({ ...draftFilters, date_from: e.target.value })}
                className="input text-xs"
              />
            </div>

            <div>
              <label htmlFor="audit-date-to" className="label">
                Hasta
              </label>
              <input
                id="audit-date-to"
                type="datetime-local"
                value={draftFilters.date_to}
                onChange={(e) => setDraftFilters({ ...draftFilters, date_to: e.target.value })}
                className="input text-xs"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <div className="flex items-center gap-2 text-xs text-zinc-400">
              <label htmlFor="audit-limit">Filas por página:</label>
              <select
                id="audit-limit"
                value={limit}
                onChange={(e) => handleLimitChange(Number(e.target.value))}
                className="rounded-lg border border-line bg-surface-raised px-2 py-1 text-xs text-zinc-200 focus:border-accent-cyan focus:outline-none"
              >
                <option value={20}>20</option>
                <option value={50}>50</option>
                <option value={100}>100</option>
              </select>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleClearFilters}
                className="flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3 py-1.5 text-xs text-zinc-300 hover:bg-surface-overlay whitespace-nowrap"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Limpiar
              </button>
              <button
                type="submit"
                className="rounded-lg bg-accent px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover whitespace-nowrap"
              >
                Aplicar filtros
              </button>
            </div>
          </div>
        </form>
      </Card>

      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-line bg-surface-overlay/50 text-[11px] font-mono uppercase tracking-wider text-zinc-400">
                <th className="py-3 px-4">Fecha</th>
                <th className="py-3 px-4">Actor</th>
                <th className="py-3 px-4">Acción</th>
                <th className="py-3 px-4">Recurso</th>
                <th className="py-3 px-4">IP / Detalle</th>
                <th className="py-3 px-4 text-right">Datos</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line/70 text-xs">
              {loading && items.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-10 px-4 text-center text-zinc-500">
                    Cargando registros de auditoría…
                  </td>
                </tr>
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-10 px-4 text-center text-zinc-500">
                    No se encontraron eventos de auditoría con los filtros seleccionados.
                  </td>
                </tr>
              ) : (
                items.map((entry) => {
                  const isExpanded = expandedId === entry.id;
                  return (
                    <Fragment key={entry.id}>
                      <tr className="hover:bg-surface-overlay/35 transition-colors align-top">
                        <td className="py-3 px-4 font-mono text-zinc-300 whitespace-nowrap tabular-nums">
                          {formatDateTime(entry.created_at)}
                        </td>
                        <td className="py-3 px-4 whitespace-nowrap">
                          <span className="font-medium text-zinc-200">
                            {AUDIT_ACTOR_LABELS[entry.actor_type] ?? entry.actor_type}
                          </span>
                          {entry.actor_user_id && (
                            <span className="block text-[11px] font-mono text-zinc-500">
                              {entry.actor_user_id.slice(0, 8)}…
                            </span>
                          )}
                        </td>
                        <td className="py-3 px-4 font-mono text-accent-cyan whitespace-nowrap">
                          {entry.action}
                        </td>
                        <td className="py-3 px-4">
                          <span className="font-mono text-zinc-200">{entry.resource_type}</span>
                          {entry.resource_id && (
                            <span className="block text-[11px] font-mono text-zinc-500 truncate max-w-[200px]">
                              {entry.resource_id}
                            </span>
                          )}
                        </td>
                        <td className="py-3 px-4 text-zinc-400 max-w-[260px]">
                          {entry.detail && (
                            <p className="text-zinc-300 break-words">{entry.detail}</p>
                          )}
                          <p className="text-[11px] font-mono text-zinc-500">
                            {entry.ip_address || "IP no registrada"}
                          </p>
                        </td>
                        <td className="py-3 px-4 text-right whitespace-nowrap">
                          <button
                            type="button"
                            onClick={() => setExpandedId(isExpanded ? null : entry.id)}
                            aria-expanded={isExpanded}
                            className="inline-flex items-center gap-1 rounded-md border border-line bg-surface px-2.5 py-1 text-[11px] text-zinc-300 hover:bg-surface-overlay"
                          >
                            {isExpanded ? (
                              <ChevronDown className="h-3.5 w-3.5" />
                            ) : (
                              <ChevronRight className="h-3.5 w-3.5" />
                            )}
                            {isExpanded ? "Ocultar JSON" : "Ver JSON"}
                          </button>
                        </td>
                      </tr>
                      {isExpanded && (
                        <tr className="bg-surface/80">
                          <td colSpan={6} className="px-4 py-3 border-t border-line/50">
                            <div className="space-y-2">
                              <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] font-mono text-zinc-400">
                                <span>id: {entry.id}</span>
                                <span>org_id: {entry.org_id}</span>
                                {entry.actor_user_id && (
                                  <span>actor_user_id: {entry.actor_user_id}</span>
                                )}
                                {entry.resource_id && <span>resource_id: {entry.resource_id}</span>}
                              </div>
                              <pre className="rounded-lg border border-line bg-surface-raised p-3 text-[11px] font-mono text-zinc-200 overflow-x-auto max-h-64">
                                {JSON.stringify(entry.data ?? {}, null, 2)}
                              </pre>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-4 py-3 text-xs text-zinc-400">
          <span className="tabular-nums">
            Mostrando {NUMBER_FORMAT.format(startRow)}–{NUMBER_FORMAT.format(endRow)} de{" "}
            {NUMBER_FORMAT.format(total)} eventos
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => handlePageChange(offset - limit)}
              disabled={offset <= 0 || loading}
              className="inline-flex items-center gap-1 rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-surface-overlay disabled:opacity-40"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
              Anterior
            </button>
            <button
              type="button"
              onClick={() => handlePageChange(offset + limit)}
              disabled={offset + items.length >= total || loading}
              className="inline-flex items-center gap-1 rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-surface-overlay disabled:opacity-40"
            >
              Siguiente
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </Card>
    </div>
  );
}
