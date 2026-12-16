"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import { useAuth } from "@/contexts/AuthContext";
import {
  DLQ_STATUS_LABELS,
  type DigestChannel,
  type DigestConfig,
  type DigestFrequency,
  type DigestSendResult,
  type WebhookDeliveryItem,
  type WebhookDeliveryPage,
} from "@/lib/types";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Mail,
  RefreshCw,
  RotateCcw,
  Save,
  Send,
  ShieldAlert,
  Trash2,
  Webhook,
} from "lucide-react";

const DLQ_LIMIT = 20;

const DIGEST_CHANNEL_OPTIONS: { id: DigestChannel; label: string; hint: string }[] = [
  { id: "in_app", label: "In-App", hint: "Bandeja de notificaciones en la app" },
  { id: "email", label: "Correo electrónico", hint: "Gmail / SMTP configurado" },
  { id: "slack", label: "Slack", hint: "Canal operativo en integración Slack" },
];

function statusTone(status: string): string {
  switch (status) {
    case "succeeded":
      return "text-emerald-400";
    case "retrying":
      return "text-amber-400";
    case "dead_letter":
      return "text-red-400 font-medium";
    default:
      return "text-sky-400";
  }
}

function formatDateTime(iso: string | null): string {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString("es-ES", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function SettingsWebhooksPage() {
  const { currentOrganization } = useAuth();

  // DLQ state
  const [dlqPage, setDlqPage] = useState<WebhookDeliveryPage | null>(null);
  const [draftStatus, setDraftStatus] = useState<string>("");
  const [draftProvider, setDraftProvider] = useState<string>("");
  const [appliedStatus, setAppliedStatus] = useState<string>("");
  const [appliedProvider, setAppliedProvider] = useState<string>("");
  const [offset, setOffset] = useState<number>(0);
  const [retryingId, setRetryingId] = useState<string | null>(null);
  const [confirmDiscardId, setConfirmDiscardId] = useState<string | null>(null);
  const [discardingId, setDiscardingId] = useState<string | null>(null);

  // Digest config state
  const [savedDigest, setSavedDigest] = useState<DigestConfig | null>(null);
  const [digestEnabled, setDigestEnabled] = useState<boolean>(false);
  const [digestFrequency, setDigestFrequency] = useState<DigestFrequency>("daily");
  const [digestChannels, setDigestChannels] = useState<DigestChannel[]>([
    "in_app",
    "email",
    "slack",
  ]);
  const [sendWindowHours, setSendWindowHours] = useState<number>(24);
  const [lastSendResult, setLastSendResult] = useState<DigestSendResult | null>(null);
  const [savingDigest, setSavingDigest] = useState<boolean>(false);
  const [sendingDigest, setSendingDigest] = useState<boolean>(false);

  // Shared UI state
  const [loading, setLoading] = useState<boolean>(true);
  const [forbidden, setForbidden] = useState<boolean>(false);
  const [error, setError] = useState<string>("");
  const [notice, setNotice] = useState<string>("");

  const syncDigestForm = (cfg: DigestConfig) => {
    setSavedDigest(cfg);
    setDigestEnabled(cfg.enabled);
    setDigestFrequency(cfg.frequency);
    setDigestChannels(cfg.channels);
  };

  const loadAll = useCallback(
    async (
      nextStatus: string,
      nextProvider: string,
      nextOffset: number,
      preserveNotice = false,
    ) => {
      setLoading(true);
      setError("");
      if (!preserveNotice) {
        setNotice("");
      }
      setForbidden(false);
      try {
        const [dlqResp, digestResp] = await Promise.all([
          api.listDlqDeliveries({
            status: nextStatus || undefined,
            provider: nextProvider.trim() || undefined,
            offset: nextOffset,
            limit: DLQ_LIMIT,
          }),
          api.getDigestConfig(),
        ]);
        setDlqPage(dlqResp);
        syncDigestForm(digestResp);
      } catch (e: unknown) {
        if (e instanceof ApiError && e.status === 403) {
          setForbidden(true);
          setDlqPage(null);
          setSavedDigest(null);
        } else {
          setError(
            e instanceof Error ? e.message : "Error cargando consola de webhooks y digests",
          );
        }
      } finally {
        setLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    setDraftStatus("");
    setDraftProvider("");
    setAppliedStatus("");
    setAppliedProvider("");
    setOffset(0);
    setConfirmDiscardId(null);
    setLastSendResult(null);
    setDlqPage(null);
    setSavedDigest(null);
    setError("");
    setNotice("");
    void loadAll("", "", 0, false);
  }, [currentOrganization?.id, loadAll]);

  const handleApplyDlqFilters = (e: React.FormEvent) => {
    e.preventDefault();
    setAppliedStatus(draftStatus);
    setAppliedProvider(draftProvider);
    setOffset(0);
    setConfirmDiscardId(null);
    void loadAll(draftStatus, draftProvider, 0, false);
  };

  const handleResetDlqFilters = () => {
    setDraftStatus("");
    setDraftProvider("");
    setAppliedStatus("");
    setAppliedProvider("");
    setOffset(0);
    setConfirmDiscardId(null);
    void loadAll("", "", 0, false);
  };

  const handleRetry = async (delivery: WebhookDeliveryItem) => {
    setRetryingId(delivery.id);
    setError("");
    setNotice("");
    try {
      const result = await api.retryDlqDelivery(delivery.id);
      setNotice(
        `Reintento ejecutado para ${delivery.provider}/${delivery.event_type}: estado actual "${DLQ_STATUS_LABELS[result.status] ?? result.status}".`,
      );
      await loadAll(appliedStatus, appliedProvider, offset, true);
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
      } else {
        setError(e instanceof Error ? e.message : "Error reintentando webhook");
      }
    } finally {
      setRetryingId(null);
    }
  };

  const handleDiscardConfirm = async (delivery: WebhookDeliveryItem) => {
    setDiscardingId(delivery.id);
    setError("");
    setNotice("");
    try {
      await api.discardDlqDelivery(delivery.id);
      setConfirmDiscardId(null);
      setNotice(
        `Entrega ${delivery.provider}/${delivery.event_type} descartada de la cola DLQ.`,
      );
      const currentCount = dlqPage?.items.length ?? 0;
      const nextOffset =
        currentCount <= 1 && offset > 0 ? Math.max(0, offset - DLQ_LIMIT) : offset;
      if (nextOffset !== offset) {
        setOffset(nextOffset);
      }
      await loadAll(appliedStatus, appliedProvider, nextOffset, true);
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
      } else {
        setError(e instanceof Error ? e.message : "Error descartando webhook");
      }
    } finally {
      setDiscardingId(null);
    }
  };

  const toggleDigestChannel = (channel: DigestChannel) => {
    setDigestChannels((prev) =>
      prev.includes(channel) ? prev.filter((item) => item !== channel) : [...prev, channel],
    );
  };

  const handleSaveDigestConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setNotice("");
    if (digestEnabled && digestChannels.length === 0) {
      setError("Selecciona al menos un canal cuando el digest automático está habilitado.");
      return;
    }
    setSavingDigest(true);
    try {
      const updated = await api.updateDigestConfig({
        enabled: digestEnabled,
        frequency: digestFrequency,
        channels: digestChannels,
      });
      syncDigestForm(updated);
      setNotice("Configuración de digest programado guardada y auditada.");
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
      } else {
        setError(e instanceof Error ? e.message : "Error guardando configuración de digest");
      }
    } finally {
      setSavingDigest(false);
    }
  };

  const handleSendDigestNow = async () => {
    setSendingDigest(true);
    setError("");
    setNotice("");
    try {
      const channelsArg = digestChannels.length > 0 ? digestChannels : undefined;
      const res = await api.sendOrgDigest({
        window_hours: sendWindowHours,
        channels: channelsArg,
      });
      setLastSendResult(res);
      setNotice(
        `Digest enviado a ${res.recipients} destinatario(s) para la ventana de ${res.digest.window_hours}h.`,
      );
      const refreshed = await api.getDigestConfig();
      setSavedDigest(refreshed);
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
      } else {
        setError(e instanceof Error ? e.message : "Error enviando digest manual");
      }
    } finally {
      setSendingDigest(false);
    }
  };

  if (forbidden) {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Webhooks DLQ y digests</h1>
          <p className="text-sm text-zinc-400">
            Reintentos de webhooks entrantes fallidos y reportes operativos programados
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
                Solo propietarios y administradores pueden gestionar la cola de webhooks DLQ o
                configurar los digests operativos de la organización.
              </p>
            </div>
          </div>
        </Card>
      </div>
    );
  }

  const deliveries = dlqPage?.items ?? [];
  const totalDlq = dlqPage?.total ?? 0;
  const missingEnabledChannel = digestEnabled && digestChannels.length === 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-zinc-100 flex items-center gap-2">
            <Webhook className="h-5 w-5 text-accent" />
            Webhooks DLQ y digests
          </h1>
          <p className="text-sm text-zinc-400">
            Reprocesamiento manual de webhooks fallidos y programación de resúmenes operativos
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadAll(appliedStatus, appliedProvider, offset, false)}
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
          className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm text-emerald-200"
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

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        <div className="lg:col-span-7 space-y-4">
          <Card className="p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-zinc-100">
                  Cola de webhooks fallidos (DLQ)
                </h2>
                <p className="text-xs text-zinc-500">
                  Reintenta eventos en backoff o descarta entregas obsoletas con auditoría.
                </p>
              </div>
              <span className="text-xs font-mono tabular-nums text-zinc-400">
                {totalDlq} entrega(s)
              </span>
            </div>

            <form
              onSubmit={handleApplyDlqFilters}
              className="grid grid-cols-1 sm:grid-cols-12 gap-3 items-end"
            >
              <div className="sm:col-span-4">
                <label htmlFor="dlq-status" className="label">
                  Estado
                </label>
                <select
                  id="dlq-status"
                  value={draftStatus}
                  onChange={(e) => setDraftStatus(e.target.value)}
                  className="input text-xs"
                >
                  <option value="">Todos</option>
                  <option value="pending">Pendiente</option>
                  <option value="retrying">Reintentando</option>
                  <option value="dead_letter">Dead-letter</option>
                  <option value="succeeded">Exitoso</option>
                </select>
              </div>

              <div className="sm:col-span-4">
                <label htmlFor="dlq-provider" className="label">
                  Proveedor
                </label>
                <select
                  id="dlq-provider"
                  value={draftProvider}
                  onChange={(e) => setDraftProvider(e.target.value)}
                  className="input text-xs"
                >
                  <option value="">Todos</option>
                  <option value="github">GitHub</option>
                  <option value="slack">Slack</option>
                  <option value="linear">Linear</option>
                  <option value="stripe">Stripe</option>
                  <option value="workflow">Workflow</option>
                </select>
              </div>

              <div className="sm:col-span-4 flex items-center gap-2">
                <button
                  type="submit"
                  className="flex-1 rounded-lg bg-accent px-3 py-2 text-xs font-semibold text-white hover:bg-accent-hover whitespace-nowrap"
                >
                  Filtrar
                </button>
                <button
                  type="button"
                  onClick={handleResetDlqFilters}
                  className="rounded-lg border border-line bg-surface px-2.5 py-2 text-xs text-zinc-300 hover:bg-surface-overlay"
                  title="Limpiar filtros"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                </button>
              </div>
            </form>

            {loading && !dlqPage ? (
              <p className="py-8 text-center text-sm text-zinc-500">
                Cargando entregas de webhooks…
              </p>
            ) : deliveries.length === 0 ? (
              <p className="py-8 text-center text-sm text-zinc-500">
                No hay entregas en la cola DLQ con los filtros actuales.
              </p>
            ) : (
              <div className="divide-y divide-line border-t border-line">
                {deliveries.map((item) => {
                  const isRetrying = retryingId === item.id;
                  const isConfirming = confirmDiscardId === item.id;
                  const isDiscarding = discardingId === item.id;
                  return (
                    <div key={item.id} className="py-4 space-y-2.5">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="space-y-1 min-w-0">
                          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
                            <span className="font-mono font-semibold text-zinc-100 uppercase">
                              {item.provider}
                            </span>
                            <span className="text-zinc-600" aria-hidden="true">
                              ·
                            </span>
                            <span className="font-mono text-accent-cyan">{item.event_type}</span>
                            <span className="text-zinc-600" aria-hidden="true">
                              ·
                            </span>
                            <span className={statusTone(item.status)}>
                              {DLQ_STATUS_LABELS[item.status] ?? item.status}
                            </span>
                          </div>
                          <p className="text-[11px] font-mono text-zinc-500 truncate">
                            {item.endpoint_path}
                          </p>
                        </div>

                        <div className="sm:text-right text-[11px] font-mono tabular-nums text-zinc-400 shrink-0">
                          <p>
                            Intentos: {item.attempts}/{item.max_attempts}
                          </p>
                          <p className="text-zinc-500">
                            {item.next_retry_at
                              ? `Próx: ${formatDateTime(item.next_retry_at)}`
                              : item.processed_at
                                ? `OK: ${formatDateTime(item.processed_at)}`
                                : formatDateTime(item.created_at)}
                          </p>
                        </div>
                      </div>

                      {item.last_error && (
                        <div className="flex items-start gap-2 rounded-lg border border-red-500/20 bg-red-500/5 px-3 py-2 text-xs text-red-300">
                          <AlertTriangle className="h-3.5 w-3.5 text-red-400 shrink-0 mt-0.5" />
                          <span className="break-words">{item.last_error}</span>
                        </div>
                      )}

                      <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                        <span className="text-[11px] font-mono text-zinc-500">
                          ID: {item.id.slice(0, 8)}… · {formatDateTime(item.created_at)}
                        </span>

                        {isConfirming ? (
                          <div className="flex items-center gap-2">
                            <span className="text-xs text-amber-300">¿Confirmar descarte?</span>
                            <button
                              type="button"
                              onClick={() => void handleDiscardConfirm(item)}
                              disabled={isDiscarding}
                              className="rounded-lg bg-red-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-red-500 disabled:opacity-50"
                            >
                              {isDiscarding ? "Descartando…" : "Confirmar"}
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmDiscardId(null)}
                              disabled={isDiscarding}
                              className="rounded-lg border border-line bg-surface px-2.5 py-1 text-xs text-zinc-300 hover:bg-surface-overlay"
                            >
                              Cancelar
                            </button>
                          </div>
                        ) : (
                          <div className="flex items-center gap-2">
                            <button
                              type="button"
                              onClick={() => void handleRetry(item)}
                              disabled={isRetrying || isDiscarding}
                              className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs font-medium text-zinc-200 hover:bg-surface-overlay disabled:opacity-50"
                            >
                              <RefreshCw
                                className={`h-3.5 w-3.5 ${isRetrying ? "animate-spin" : ""}`}
                              />
                              {isRetrying ? "Reintentando…" : "Reintentar"}
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmDiscardId(item.id)}
                              disabled={isRetrying || isDiscarding}
                              className="inline-flex items-center gap-1.5 rounded-lg border border-red-500/30 bg-red-500/10 px-2.5 py-1.5 text-xs font-medium text-red-300 hover:bg-red-500/20 disabled:opacity-50"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                              Descartar
                            </button>
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {totalDlq > DLQ_LIMIT && (
              <div className="flex items-center justify-between border-t border-line pt-3 text-xs text-zinc-400">
                <span className="tabular-nums">
                  Mostrando {offset + 1}–{Math.min(offset + deliveries.length, totalDlq)} de{" "}
                  {totalDlq}
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      const prev = Math.max(0, offset - DLQ_LIMIT);
                      setOffset(prev);
                      void loadAll(appliedStatus, appliedProvider, prev, true);
                    }}
                    disabled={offset <= 0 || loading}
                    className="inline-flex items-center gap-1 rounded-lg border border-line bg-surface px-2.5 py-1 text-xs text-zinc-200 hover:bg-surface-overlay disabled:opacity-40"
                  >
                    <ChevronLeft className="h-3.5 w-3.5" />
                    Anterior
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const next = offset + DLQ_LIMIT;
                      setOffset(next);
                      void loadAll(appliedStatus, appliedProvider, next, true);
                    }}
                    disabled={offset + deliveries.length >= totalDlq || loading}
                    className="inline-flex items-center gap-1 rounded-lg border border-line bg-surface px-2.5 py-1 text-xs text-zinc-200 hover:bg-surface-overlay disabled:opacity-40"
                  >
                    Siguiente
                    <ChevronRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            )}
          </Card>
        </div>

        <Card className="lg:col-span-5 p-5 space-y-5">
          <div>
            <h2 className="text-sm font-semibold text-zinc-100 flex items-center gap-2">
              <Mail className="h-4 w-4 text-accent" />
              Digests programados
            </h2>
            <p className="text-xs text-zinc-500 mt-1">
              Resúmenes automáticos de tareas, corridas IA, aprobaciones y alertas DLQ para
              administradores.
            </p>
          </div>

          <form onSubmit={handleSaveDigestConfig} className="space-y-4">
            <label className="flex items-start gap-3 rounded-lg border border-line bg-surface p-3 cursor-pointer">
              <input
                type="checkbox"
                checked={digestEnabled}
                onChange={(e) => setDigestEnabled(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded border-line bg-surface-raised text-accent focus:ring-accent-cyan"
              />
              <div>
                <span className="block text-sm font-medium text-zinc-100">
                  Habilitar digest automático programado
                </span>
                <span className="block text-xs text-zinc-500">
                  El worker ARQ evalúa esta organización según la frecuencia configurada.
                </span>
              </div>
            </label>

            <div>
              <label htmlFor="digest-frequency" className="label">
                Frecuencia de programación
              </label>
              <select
                id="digest-frequency"
                value={digestFrequency}
                onChange={(e) => setDigestFrequency(e.target.value as DigestFrequency)}
                className="input text-sm"
              >
                <option value="daily">Diario (cada 24 horas)</option>
                <option value="weekly">Semanal (cada 7 días)</option>
              </select>
            </div>

            <div className="space-y-2">
              <span className="label">Canales de entrega</span>
              <div className="space-y-2">
                {DIGEST_CHANNEL_OPTIONS.map((ch) => {
                  const active = digestChannels.includes(ch.id);
                  return (
                    <label
                      key={ch.id}
                      className="flex items-start gap-2.5 rounded-lg border border-line bg-surface px-3 py-2 cursor-pointer hover:bg-surface-overlay/50"
                    >
                      <input
                        type="checkbox"
                        checked={active}
                        onChange={() => toggleDigestChannel(ch.id)}
                        className="mt-0.5 h-4 w-4 rounded border-line bg-surface-raised text-accent focus:ring-accent-cyan"
                      />
                      <span className="text-xs">
                        <span className="block font-medium text-zinc-200">{ch.label}</span>
                        <span className="block text-zinc-500">{ch.hint}</span>
                      </span>
                    </label>
                  );
                })}
              </div>
              {missingEnabledChannel && (
                <p className="text-xs text-amber-400">
                  Debes marcar al menos un canal para activar el envío automático.
                </p>
              )}
            </div>

            <div className="flex items-center gap-2 text-xs text-zinc-400">
              <Clock className="h-3.5 w-3.5 text-zinc-500 shrink-0" />
              <span>
                Último envío registrado:{" "}
                <strong className="font-mono text-zinc-200">
                  {savedDigest?.last_sent_at
                    ? formatDateTime(savedDigest.last_sent_at)
                    : "Nunca enviado"}
                </strong>
              </span>
            </div>

            <div className="flex items-center gap-2.5 pt-1">
              <button
                type="submit"
                disabled={savingDigest || missingEnabledChannel}
                className="flex-1 flex items-center justify-center gap-2 rounded-lg bg-accent px-4 py-2 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50 whitespace-nowrap"
              >
                <Save className="h-3.5 w-3.5" />
                {savingDigest ? "Guardando…" : "Guardar configuración"}
              </button>
              <button
                type="button"
                onClick={() => savedDigest && syncDigestForm(savedDigest)}
                disabled={savingDigest || !savedDigest}
                className="rounded-lg border border-line bg-surface px-3 py-2 text-xs text-zinc-300 hover:bg-surface-overlay disabled:opacity-50"
              >
                Restablecer
              </button>
            </div>
          </form>

          <div className="border-t border-line pt-4 space-y-3">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
              Envío manual inmediato
            </h3>
            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="Ventana del digest manual"
                value={sendWindowHours}
                onChange={(e) => setSendWindowHours(Number(e.target.value))}
                className="rounded-lg border border-line bg-surface-raised px-3 py-2 text-xs text-zinc-200 focus:border-accent-cyan focus:outline-none"
              >
                <option value={24}>Ventana 24 horas</option>
                <option value={72}>Ventana 72 horas</option>
                <option value={168}>Ventana 7 días</option>
              </select>
              <button
                type="button"
                onClick={() => void handleSendDigestNow()}
                disabled={sendingDigest}
                className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg border border-line bg-surface-overlay px-3.5 py-2 text-xs font-semibold text-zinc-100 hover:bg-surface-raised disabled:opacity-50 whitespace-nowrap"
              >
                <Send className="h-3.5 w-3.5 text-accent-cyan" />
                {sendingDigest ? "Enviando…" : "Enviar digest ahora"}
              </button>
            </div>

            {lastSendResult && (
              <div className="rounded-lg border border-line bg-surface p-3 space-y-1.5 text-xs">
                <p className="font-medium text-zinc-200">
                  Resumen enviado ({lastSendResult.recipients} administrador(es))
                </p>
                <p className="text-zinc-400 leading-relaxed">{lastSendResult.digest.summary}</p>
              </div>
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}
