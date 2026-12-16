"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import { useAuth } from "@/contexts/AuthContext";
import { usePushNotifications } from "@/hooks/usePushNotifications";
import type {
  MobilePushDevice,
  MobilePushPlatform,
  NotificationChannelKey,
  NotificationPreferences,
  UserRead,
} from "@/lib/types";
import {
  BellRing,
  Clock,
  Plus,
  RefreshCw,
  Save,
  Send,
  Smartphone,
  Trash2,
} from "lucide-react";

const CHANNEL_OPTIONS: { key: NotificationChannelKey; label: string; description: string }[] = [
  {
    key: "in_app",
    label: "Bandeja In-App",
    description: "Siempre registrada en tu bandeja interna (SSE).",
  },
  {
    key: "push",
    label: "Push (Web y Móvil)",
    description: "Alertas a navegadores PWA y dispositivos Expo / FCM / APNs.",
  },
  {
    key: "email",
    label: "Correo electrónico (Gmail)",
    description: "Envíos automáticos a tu dirección corporativa.",
  },
  {
    key: "slack",
    label: "Slack",
    description: "Mensajes directos o al canal operativo configurado.",
  },
];

const COMMON_TIMEZONES = [
  "UTC",
  "America/Mexico_City",
  "America/Bogota",
  "America/Lima",
  "America/Santiago",
  "America/Argentina/Buenos_Aires",
  "America/New_York",
  "America/Los_Angeles",
  "Europe/Madrid",
  "Europe/London",
];

const DEFAULT_PREFS: NotificationPreferences = {
  channels_enabled: { in_app: true, email: true, slack: true, push: true },
  quiet_hours_enabled: false,
  quiet_start: "22:00",
  quiet_end: "08:00",
  timezone: "UTC",
  bypass_critical_hitl: true,
  updated_at: null,
};

export default function SettingsProfilePage() {
  const { currentOrganization } = useAuth();
  const push = usePushNotifications();
  const [user, setUser] = useState<UserRead | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [savedMessage, setSavedMessage] = useState("");
  const [form, setForm] = useState({ full_name: "" });

  const [testChannels, setTestChannels] = useState<string[]>(["in_app", "push"]);
  const [testLoading, setTestLoading] = useState(false);
  const [testResult, setTestResult] = useState<
    { channel: string; ok: boolean; detail: string | null }[] | null
  >(null);
  const [testError, setTestError] = useState("");

  // Notification preferences & quiet hours (Fase 3E)
  const [prefs, setPrefs] = useState<NotificationPreferences>(DEFAULT_PREFS);
  const [prefsLoading, setPrefsLoading] = useState(true);
  const [prefsSaving, setPrefsSaving] = useState(false);
  const [prefsError, setPrefsError] = useState("");
  const [prefsNotice, setPrefsNotice] = useState("");

  // Mobile Push Devices (Fase 3E)
  const [devices, setDevices] = useState<MobilePushDevice[]>([]);
  const [devicesLoading, setDevicesLoading] = useState(true);
  const [deviceSubmitting, setDeviceSubmitting] = useState(false);
  const [deviceError, setDeviceError] = useState("");
  const [deviceNotice, setDeviceNotice] = useState("");
  const [confirmRevokeId, setConfirmRevokeId] = useState<string | null>(null);
  const [deletingDeviceId, setDeletingDeviceId] = useState<string | null>(null);
  const [deviceForm, setDeviceForm] = useState<{
    platform: MobilePushPlatform;
    token: string;
    device_name: string;
    app_version: string;
  }>({
    platform: "expo",
    token: "",
    device_name: "",
    app_version: "",
  });

  const timezoneOptions = useMemo(() => {
    const zones = new Set(COMMON_TIMEZONES);
    try {
      const localTz = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if (localTz) zones.add(localTz);
    } catch {
      // Ignore environments without Intl timezone lookup
    }
    if (prefs.timezone) zones.add(prefs.timezone);
    return [...zones];
  }, [prefs.timezone]);

  const load = useCallback(async () => {
    setLoading(true);
    setPrefsLoading(true);
    setDevicesLoading(true);
    setError("");
    setPrefsError("");
    setDeviceError("");

    try {
      const [userRes, prefsRes, devicesRes] = await Promise.all([
        api.me(),
        api.getNotificationPreferences(),
        api.listMobilePushDevices(),
      ]);
      setUser(userRes);
      setForm({ full_name: userRes.full_name });
      setPrefs(prefsRes);
      setDevices(devicesRes);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cargando perfil y preferencias");
    } finally {
      setLoading(false);
      setPrefsLoading(false);
      setDevicesLoading(false);
    }
  }, []);

  useEffect(() => {
    setPrefs(DEFAULT_PREFS);
    setDevices([]);
    setSavedMessage("");
    setEditing(false);
    setTestResult(null);
    setTestError("");
    setPrefsNotice("");
    setPrefsError("");
    setDeviceNotice("");
    setDeviceError("");
    setConfirmRevokeId(null);
    setDeviceForm({ platform: "expo", token: "", device_name: "", app_version: "" });
    void load();
  }, [currentOrganization?.id, load]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setSavedMessage("");
    try {
      const updated = await api.updateMe({ full_name: form.full_name.trim() });
      setUser(updated);
      setForm({ full_name: updated.full_name });
      setEditing(false);
      setSavedMessage("Perfil actualizado correctamente.");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error guardando perfil");
    }
  };

  const handleSendTestNotification = async () => {
    setTestError("");
    setTestResult(null);
    setTestLoading(true);
    try {
      const res = await api.sendTestNotification([...testChannels]);
      setTestResult(res.dispatched);
    } catch (e: unknown) {
      setTestError(e instanceof Error ? e.message : "Error enviando notificación de prueba");
    } finally {
      setTestLoading(false);
    }
  };

  const toggleTestChannel = (channel: string) => {
    setTestResult(null);
    setTestError("");
    setTestChannels((prev) =>
      prev.includes(channel) ? prev.filter((c) => c !== channel) : [...prev, channel],
    );
  };

  const handleSavePreferences = async (e: React.FormEvent) => {
    e.preventDefault();
    setPrefsError("");
    setPrefsNotice("");
    const hhmmRe = /^(?:[01]\d|2[0-3]):[0-5]\d$/;
    const quietStart = prefs.quiet_start.trim() || (!prefs.quiet_hours_enabled ? "22:00" : "");
    const quietEnd = prefs.quiet_end.trim() || (!prefs.quiet_hours_enabled ? "08:00" : "");
    if (!hhmmRe.test(quietStart) || !hhmmRe.test(quietEnd)) {
      setPrefsError("Ingresa horas válidas en formato HH:MM (00:00 a 23:59) para el horario silencioso.");
      return;
    }
    setPrefsSaving(true);
    try {
      const updated = await api.updateNotificationPreferences({
        channels_enabled: prefs.channels_enabled,
        quiet_hours_enabled: prefs.quiet_hours_enabled,
        quiet_start: quietStart,
        quiet_end: quietEnd,
        timezone: prefs.timezone,
        bypass_critical_hitl: prefs.bypass_critical_hitl,
      });
      setPrefs(updated);
      setPrefsNotice("Preferencias de horarios silenciosos y canales guardadas.");
    } catch (e: unknown) {
      setPrefsError(e instanceof Error ? e.message : "No se pudieron guardar las preferencias");
    } finally {
      setPrefsSaving(false);
    }
  };

  const handleRegisterDevice = async (e: React.FormEvent) => {
    e.preventDefault();
    setDeviceError("");
    setDeviceNotice("");
    const trimmedToken = deviceForm.token.trim();
    if (trimmedToken.length < 8 || /\s/.test(trimmedToken)) {
      setDeviceError("El token debe tener al menos 8 caracteres sin espacios.");
      return;
    }
    setDeviceSubmitting(true);
    try {
      const created = await api.registerMobilePushDevice({
        platform: deviceForm.platform,
        token: trimmedToken,
        device_name: deviceForm.device_name.trim() || undefined,
        app_version: deviceForm.app_version.trim() || undefined,
      });
      setDevices((prev) => [created, ...prev.filter((d) => d.id !== created.id)]);
      setDeviceForm((prev) => ({ ...prev, token: "", device_name: "", app_version: "" }));
      setDeviceNotice(`Dispositivo ${created.platform.toUpperCase()} registrado correctamente.`);
    } catch (e: unknown) {
      setDeviceError(e instanceof Error ? e.message : "No se pudo registrar el dispositivo");
    } finally {
      setDeviceSubmitting(false);
    }
  };

  const handleDeleteDevice = async (deviceId: string) => {
    setDeviceError("");
    setDeviceNotice("");
    setDeletingDeviceId(deviceId);
    try {
      await api.deleteMobilePushDevice(deviceId);
      setDevices((prev) => prev.filter((d) => d.id !== deviceId));
      setConfirmRevokeId(null);
      setDeviceNotice("Dispositivo revocado correctamente.");
    } catch (e: unknown) {
      setDeviceError(e instanceof Error ? e.message : "No se pudo revocar el dispositivo");
    } finally {
      setDeletingDeviceId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Perfil y preferencias</h1>
          <p className="text-zinc-400 text-sm">
            Tus datos de usuario, horarios silenciosos y dispositivos móviles Push
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading}
          className="flex items-center gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-sm text-zinc-200 hover:bg-surface-overlay disabled:opacity-50"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} /> Actualizar
        </button>
      </div>

      {(error || push.error) && (
        <div
          role="alert"
          className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200"
        >
          {error || push.error}
        </div>
      )}
      {savedMessage && (
        <div
          role="status"
          className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm text-emerald-200"
        >
          {savedMessage}
        </div>
      )}

      {!loading && user && (
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-6 max-w-6xl">
          <Card className="p-6">
            <div className="flex items-center gap-4 mb-6">
              <div className="w-14 h-14 rounded-full bg-surface-overlay border border-line flex items-center justify-center text-xl font-bold text-zinc-100">
                {user.full_name?.charAt(0)?.toUpperCase() || "?"}
              </div>
              <div className="min-w-0">
                <p className="font-semibold text-zinc-100 truncate">{user.full_name}</p>
                <p className="text-sm text-zinc-400 truncate">{user.email}</p>
              </div>
            </div>

            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <p className="text-xs font-medium text-zinc-400 uppercase tracking-wider">
                    Estado de cuenta
                  </p>
                  <p className="text-sm text-emerald-400 mt-1 font-medium">Activa</p>
                </div>

                <div>
                  <p className="text-xs font-medium text-zinc-400 uppercase tracking-wider">
                    Miembro desde
                  </p>
                  <p className="text-sm text-zinc-300 mt-1 tabular-nums">
                    {new Date(user.created_at).toLocaleDateString("es-ES")}
                  </p>
                </div>
              </div>

              <form onSubmit={handleSave} className="space-y-4 pt-2">
                <div>
                  <label htmlFor="profile-full-name" className="label">
                    Nombre completo
                  </label>
                  <input
                    id="profile-full-name"
                    className="input disabled:opacity-60"
                    value={form.full_name}
                    onChange={(e) => setForm({ ...form, full_name: e.target.value })}
                    disabled={!editing}
                  />
                </div>
                <div className="flex items-center gap-3">
                  <button
                    type="submit"
                    disabled={!editing}
                    className="flex items-center justify-center gap-2 rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    <Save className="h-4 w-4" /> Guardar
                  </button>
                  <button
                    type="button"
                    onClick={() => setEditing(!editing)}
                    className="text-xs text-zinc-400 hover:text-zinc-200 py-1 px-2"
                  >
                    {editing ? "Cancelar" : "Editar"}
                  </button>
                </div>
              </form>
            </div>
          </Card>

          <Card className="p-6 space-y-4">
            <h2 className="text-sm font-semibold text-zinc-100 flex items-center gap-2">
              <BellRing className="h-4 w-4 text-accent" /> Notificaciones Push (PWA)
            </h2>
            <p className="text-sm text-zinc-400">
              Recibe alertas en tiempo real en tu navegador para aprobaciones HITL y eventos
              críticos.
            </p>
            {push.supported ? (
              <button
                type="button"
                onClick={push.enabled ? push.unsubscribe : push.register}
                className="flex items-center gap-2 rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white hover:bg-accent-hover"
              >
                <BellRing className="h-4 w-4" />
                {push.enabled ? "Desactivar notificaciones Push" : "Activar notificaciones Push"}
              </button>
            ) : (
              <p className="text-xs text-zinc-400">
                Tu navegador actual no soporta Web Push VAPID.
              </p>
            )}

            <div className="pt-4 border-t border-line/60 space-y-3">
              <p className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                Enviar notificación de prueba
              </p>
              <div className="flex flex-wrap gap-2">
                {["in_app", "push", "email", "slack"].map((ch) => (
                  <button
                    key={ch}
                    type="button"
                    onClick={() => toggleTestChannel(ch)}
                    className={
                      testChannels.includes(ch)
                        ? "px-3 py-1.5 rounded-lg text-xs border transition-colors bg-accent text-white border-accent"
                        : "px-3 py-1.5 rounded-lg text-xs border transition-colors border-line bg-surface text-zinc-300 hover:text-zinc-200 hover:border-zinc-700"
                    }
                  >
                    {ch}
                  </button>
                ))}
              </div>
              {testError && (
                <div
                  role="alert"
                  className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200"
                >
                  {testError}
                </div>
              )}
              <button
                type="button"
                onClick={handleSendTestNotification}
                disabled={testLoading || testChannels.length === 0}
                className="flex items-center justify-center gap-2 w-full rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <Send className="h-4 w-4" />
                {testLoading ? "Enviando…" : "Enviar notificación de prueba"}
              </button>
              {testResult && (
                <div className="mt-3 space-y-1.5">
                  <p className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                    Resultado por canal
                  </p>
                  {testResult.map((r) => (
                    <div
                      key={r.channel}
                      className="flex items-center justify-between p-2 rounded-lg border border-line/50 bg-surface text-xs"
                    >
                      <span className="text-zinc-200 font-mono">{r.channel}</span>
                      <div className="flex items-center gap-2 min-w-0">
                        {r.detail && (
                          <span className="text-zinc-400 truncate max-w-[180px]">{r.detail}</span>
                        )}
                        <span
                          className={
                            r.ok ? "font-medium text-emerald-400" : "font-medium text-red-400"
                          }
                        >
                          {r.ok ? "OK" : "Omitido"}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </Card>

          {/* Card 3: Horarios silenciosos y canales */}
          <Card className="p-6 space-y-4">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-zinc-100 flex items-center gap-2">
                  <Clock className="h-4 w-4 text-accent-cyan" />
                  Horarios silenciosos y canales
                </h2>
                <p className="text-xs text-zinc-400 mt-1">
                  Controla qué canales recibes en{" "}
                  <span className="text-zinc-200 font-medium">
                    {currentOrganization?.name ?? "tu organización"}
                  </span>{" "}
                  y define una ventana nocturna sin interrupciones externas.
                </p>
              </div>
            </div>

            {prefsError && (
              <div
                role="alert"
                className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-200"
              >
                {prefsError}
              </div>
            )}
            {prefsNotice && (
              <div
                role="status"
                className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-200"
              >
                {prefsNotice}
              </div>
            )}

            <form onSubmit={handleSavePreferences} className="space-y-4">
              <div className="space-y-2">
                <p className="text-xs font-medium uppercase tracking-wider text-zinc-400">
                  Canales habilitados
                </p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  {CHANNEL_OPTIONS.map((ch) => {
                    const checked = prefs.channels_enabled[ch.key];
                    const inputId = `pref-channel-${ch.key}`;
                    return (
                      <label
                        key={ch.key}
                        htmlFor={inputId}
                        className="flex items-start gap-2.5 rounded-xl border border-line bg-surface/80 p-3 cursor-pointer hover:border-zinc-700"
                      >
                        <input
                          id={inputId}
                          type="checkbox"
                          checked={checked}
                          disabled={prefsLoading || prefsSaving}
                          onChange={(e) => {
                            setPrefsNotice("");
                            setPrefs((prev) => ({
                              ...prev,
                              channels_enabled: {
                                ...prev.channels_enabled,
                                [ch.key]: e.target.checked,
                              },
                            }));
                          }}
                          className="mt-0.5 h-4 w-4 rounded border-line bg-surface-overlay text-accent focus:ring-accent-cyan"
                        />
                        <span className="space-y-0.5 min-w-0">
                          <span className="block text-xs font-medium text-zinc-200">
                            {ch.label}
                          </span>
                          <span className="block text-[11px] text-zinc-400 leading-snug">
                            {ch.description}
                          </span>
                        </span>
                      </label>
                    );
                  })}
                </div>
              </div>

              <div className="pt-3 border-t border-line/60 space-y-3">
                <label
                  htmlFor="pref-quiet-hours-enabled"
                  className="flex items-center justify-between gap-3 cursor-pointer"
                >
                  <div>
                    <span className="block text-xs font-medium text-zinc-200">
                      Activar horarios silenciosos
                    </span>
                    <span className="block text-[11px] text-zinc-400">
                      Silencia Email, Slack y Push en el rango definido; la bandeja In-App sigue
                      guardando eventos.
                    </span>
                  </div>
                  <input
                    id="pref-quiet-hours-enabled"
                    type="checkbox"
                    checked={prefs.quiet_hours_enabled}
                    disabled={prefsLoading || prefsSaving}
                    onChange={(e) => {
                      setPrefsNotice("");
                      setPrefs((prev) => ({ ...prev, quiet_hours_enabled: e.target.checked }));
                    }}
                    className="h-4 w-4 rounded border-line bg-surface-overlay text-accent focus:ring-accent-cyan"
                  />
                </label>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div>
                    <label htmlFor="pref-quiet-start" className="label">
                      Inicio silencio
                    </label>
                    <input
                      id="pref-quiet-start"
                      type="time"
                      value={prefs.quiet_start}
                      disabled={!prefs.quiet_hours_enabled || prefsLoading || prefsSaving}
                      onChange={(e) => {
                        setPrefsNotice("");
                        setPrefs((prev) => ({ ...prev, quiet_start: e.target.value }));
                      }}
                      className="input text-xs tabular-nums disabled:opacity-50"
                    />
                  </div>
                  <div>
                    <label htmlFor="pref-quiet-end" className="label">
                      Fin silencio
                    </label>
                    <input
                      id="pref-quiet-end"
                      type="time"
                      value={prefs.quiet_end}
                      disabled={!prefs.quiet_hours_enabled || prefsLoading || prefsSaving}
                      onChange={(e) => {
                        setPrefsNotice("");
                        setPrefs((prev) => ({ ...prev, quiet_end: e.target.value }));
                      }}
                      className="input text-xs tabular-nums disabled:opacity-50"
                    />
                  </div>
                  <div>
                    <label htmlFor="pref-timezone" className="label">
                      Zona horaria IANA
                    </label>
                    <select
                      id="pref-timezone"
                      value={prefs.timezone}
                      disabled={prefsLoading || prefsSaving}
                      onChange={(e) => {
                        setPrefsNotice("");
                        setPrefs((prev) => ({ ...prev, timezone: e.target.value }));
                      }}
                      className="input text-xs"
                    >
                      {timezoneOptions.map((tz) => (
                        <option key={tz} value={tz}>
                          {tz}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <label
                  htmlFor="pref-bypass-hitl"
                  className="flex items-start gap-2.5 rounded-xl border border-line/80 bg-surface/60 p-3 cursor-pointer"
                >
                  <input
                    id="pref-bypass-hitl"
                    type="checkbox"
                    checked={prefs.bypass_critical_hitl}
                    disabled={prefsLoading || prefsSaving}
                    onChange={(e) => {
                      setPrefsNotice("");
                      setPrefs((prev) => ({ ...prev, bypass_critical_hitl: e.target.checked }));
                    }}
                    className="mt-0.5 h-4 w-4 rounded border-line bg-surface-overlay text-accent focus:ring-accent-cyan"
                  />
                  <span>
                    <span className="block text-xs font-medium text-zinc-200">
                      Permitir aprobaciones críticas HITL durante horario silencioso
                    </span>
                    <span className="block text-[11px] text-zinc-400">
                      Las solicitudes de aprobación (<code className="font-mono">approval</code>)
                      notifican de inmediato incluso dentro de la ventana silenciosa.
                    </span>
                  </span>
                </label>
              </div>

              <div className="flex justify-end pt-1">
                <button
                  type="submit"
                  disabled={prefsLoading || prefsSaving}
                  className="flex items-center gap-2 rounded-lg bg-accent px-3.5 py-2 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
                >
                  <Save className="h-3.5 w-3.5" />
                  {prefsSaving ? "Guardando…" : "Guardar preferencias"}
                </button>
              </div>
            </form>
          </Card>

          {/* Card 4: Dispositivos móviles Push */}
          <Card className="p-6 space-y-4">
            <div>
              <h2 className="text-sm font-semibold text-zinc-100 flex items-center gap-2">
                <Smartphone className="h-4 w-4 text-accent-cyan" />
                Dispositivos móviles Push
              </h2>
              <p className="text-xs text-zinc-400 mt-1">
                Registra tokens Expo, FCM o APNs para recibir notificaciones móviles nativas sin
                exponer el token completo en pantalla.
              </p>
            </div>

            {deviceError && (
              <div
                role="alert"
                className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-200"
              >
                {deviceError}
              </div>
            )}
            {deviceNotice && (
              <div
                role="status"
                className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-200"
              >
                {deviceNotice}
              </div>
            )}

            <form onSubmit={handleRegisterDevice} className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label htmlFor="device-platform" className="label">
                    Plataforma
                  </label>
                  <select
                    id="device-platform"
                    value={deviceForm.platform}
                    onChange={(e) =>
                      setDeviceForm((prev) => ({
                        ...prev,
                        platform: e.target.value as MobilePushPlatform,
                      }))
                    }
                    className="input text-xs"
                  >
                    <option value="expo">Expo Push (expo)</option>
                    <option value="fcm">Firebase FCM (fcm)</option>
                    <option value="apns">Apple APNs (apns)</option>
                  </select>
                </div>
                <div className="sm:col-span-2">
                  <label htmlFor="device-token" className="label">
                    Token del dispositivo
                  </label>
                  <input
                    id="device-token"
                    type="text"
                    required
                    value={deviceForm.token}
                    onChange={(e) =>
                      setDeviceForm((prev) => ({ ...prev, token: e.target.value }))
                    }
                    placeholder="ExponentPushToken[xxxxxxxxxxxxxxxx]"
                    className="input font-mono text-xs"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="device-name" className="label">
                    Nombre (opcional)
                  </label>
                  <input
                    id="device-name"
                    type="text"
                    maxLength={120}
                    value={deviceForm.device_name}
                    onChange={(e) =>
                      setDeviceForm((prev) => ({ ...prev, device_name: e.target.value }))
                    }
                    placeholder="ej. Pixel 9 — Guardia Ops"
                    className="input text-xs"
                  />
                </div>
                <div>
                  <label htmlFor="device-app-version" className="label">
                    Versión de app (opcional)
                  </label>
                  <input
                    id="device-app-version"
                    type="text"
                    maxLength={40}
                    value={deviceForm.app_version}
                    onChange={(e) =>
                      setDeviceForm((prev) => ({ ...prev, app_version: e.target.value }))
                    }
                    placeholder="ej. 1.5.0"
                    className="input font-mono text-xs"
                  />
                </div>
              </div>

              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={deviceSubmitting}
                  className="flex items-center gap-1.5 rounded-lg bg-accent px-3.5 py-2 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
                >
                  <Plus className="h-3.5 w-3.5" />
                  {deviceSubmitting ? "Registrando…" : "Registrar dispositivo"}
                </button>
              </div>
            </form>

            <div className="pt-3 border-t border-line/60 space-y-2.5">
              <p className="text-xs font-medium uppercase tracking-wider text-zinc-400">
                Dispositivos registrados ({devices.length})
              </p>

              {devicesLoading ? (
                <p className="text-xs text-zinc-500">Cargando dispositivos…</p>
              ) : devices.length === 0 ? (
                <p className="text-xs text-zinc-500">
                  No tienes dispositivos móviles Push registrados en esta organización.
                </p>
              ) : (
                <ul className="space-y-2">
                  {devices.map((device) => (
                    <li
                      key={device.id}
                      className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-surface/80 p-3"
                    >
                      <div className="min-w-0 space-y-0.5">
                        <div className="flex items-center gap-2">
                          <span className="text-xs font-medium text-zinc-100 truncate">
                            {device.device_name || `Dispositivo ${device.platform.toUpperCase()}`}
                          </span>
                          <span className="rounded border border-line bg-surface-overlay px-1.5 py-0.5 text-[10px] font-mono uppercase text-accent-cyan">
                            {device.platform}
                          </span>
                          <span
                            className={
                              device.is_active
                                ? "text-[11px] font-medium text-emerald-400"
                                : "text-[11px] font-medium text-zinc-500"
                            }
                          >
                            {device.is_active ? "Activo" : "Inactivo"}
                          </span>
                        </div>
                        <p className="text-[11px] font-mono text-zinc-400 truncate">
                          {device.token_masked}
                          {device.app_version ? ` · v${device.app_version}` : ""}
                        </p>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        {confirmRevokeId === device.id ? (
                          <>
                            <button
                              type="button"
                              onClick={() => void handleDeleteDevice(device.id)}
                              disabled={deletingDeviceId === device.id}
                              className="rounded-md bg-red-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-red-500 disabled:opacity-50"
                            >
                              {deletingDeviceId === device.id ? "Revocando…" : "Confirmar"}
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmRevokeId(null)}
                              className="rounded-md border border-line px-2 py-1 text-[11px] text-zinc-300 hover:bg-surface-overlay"
                            >
                              Cancelar
                            </button>
                          </>
                        ) : (
                          <button
                            type="button"
                            onClick={() => setConfirmRevokeId(device.id)}
                            className="inline-flex items-center gap-1 rounded-md border border-line bg-surface px-2.5 py-1 text-[11px] text-zinc-300 hover:border-red-500/50 hover:text-red-300"
                          >
                            <Trash2 className="h-3 w-3" /> Revocar
                          </button>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
