"use client";

import { useState, useEffect, useCallback } from "react";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import type { UserRead } from "@/lib/types";
import { usePushNotifications } from "@/hooks/usePushNotifications";
import { Save, RefreshCw, BellRing, Send } from "lucide-react";

export default function SettingsProfilePage() {
  const push = usePushNotifications();
  const [user, setUser] = useState<UserRead | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [savedMessage, setSavedMessage] = useState("");
  const [form, setForm] = useState({ full_name: "" });
  const [testChannels, setTestChannels] = useState<string[]>(["in_app", "push"]);
  const [testLoading, setTestLoading] = useState(false);
  const [testResult, setTestResult] = useState<{ channel: string; ok: boolean; detail: string | null }[] | null>(null);
  const [testError, setTestError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const u = await api.me();
      setUser(u);
      setForm({ full_name: u.full_name });
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cargando perfil");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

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

  const toggleChannel = (channel: string) => {
    setTestResult(null);
    setTestError("");
    setTestChannels((prev) =>
      prev.includes(channel) ? prev.filter((c) => c !== channel) : [...prev, channel],
    );
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Perfil</h1>
          <p className="text-zinc-400 text-sm">Tus datos de usuario y preferencias</p>
        </div>
        <button
          onClick={load}
          className="flex items-center gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-sm hover:bg-surface-overlay"
        >
          <RefreshCw className="h-4 w-4" /> Actualizar
        </button>
      </div>

      {(error || push.error) && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200">
          {error || push.error}
        </div>
      )}
      {savedMessage && (
        <div className="rounded-lg border border-green-500/30 bg-green-500/10 p-3 text-sm text-green-300">
          {savedMessage}
        </div>
      )}

      {!loading && user && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 max-w-3xl">
          <Card className="p-6">
            <div className="flex items-center gap-4 mb-6">
              <div className="w-16 h-16 rounded-full bg-zinc-800 flex items-center justify-center text-2xl font-bold">
                {user.full_name?.charAt(0)?.toUpperCase() || "?"}
              </div>
              <div>
                <p className="font-semibold text-zinc-100">{user.full_name}</p>
                <p className="text-sm text-zinc-400">{user.email}</p>
              </div>
            </div>

            <div className="space-y-4">
              <div>
                <p className="text-xs font-medium text-zinc-400 uppercase tracking-wider">
                  Estado de cuenta
                </p>
                <div className="flex items-center gap-2 mt-1">
                  <span className="w-2 h-2 rounded-full bg-green-500" />
                  <span className="text-sm text-green-400">Activa</span>
                </div>
              </div>

              <div>
                <p className="text-xs font-medium text-zinc-400 uppercase tracking-wider">
                  Miembro desde
                </p>
                <p className="text-sm text-zinc-300 mt-1">
                  {new Date(user.created_at).toLocaleDateString("es-ES")}
                </p>
              </div>

              <form onSubmit={handleSave} className="space-y-4 mt-6">
                <div className="space-y-2">
                  <label className="label">Nombre completo</label>
                  <input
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
                    className="text-xs text-zinc-400 hover:text-zinc-200 py-1"
                  >
                    {editing ? "Cancelar" : "Editar"}
                  </button>
                </div>
              </form>
            </div>
          </Card>

          <Card className="p-6 space-y-4">
            <h2 className="text-sm font-semibold text-zinc-200 flex items-center gap-2">
              <BellRing className="h-4 w-4 text-accent" /> Notificaciones Push (PWA)
            </h2>
            <p className="text-sm text-zinc-400">
              Recibe alertas en tiempo real en tu teléfono o navegador para aprobaciones HITL y
              eventos críticos.
            </p>
            {push.supported ? (
              <button
                onClick={push.enabled ? push.unsubscribe : push.register}
                className="flex items-center gap-2 rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white hover:bg-accent-hover"
              >
                <BellRing className="h-4 w-4" />
                {push.enabled ? "Desactivar notificaciones Push" : "Activar notificaciones Push"}
              </button>
            ) : (
              <p className="text-xs text-zinc-500">
                Tu navegador actual no soporta Web Push.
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
                    onClick={() => toggleChannel(ch)}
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
                <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200">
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
                <div className="mt-3 space-y-1">
                  <p className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                    Resultado por canal
                  </p>
                  {testResult.map((r) => (
                    <div
                      key={r.channel}
                      className="flex items-center justify-between p-2 rounded-lg border border-line/50 bg-zinc-900/30 text-xs"
                    >
                      <span className="text-zinc-300 capitalize">{r.channel}</span>
                      <span
                        className={
                          r.ok
                            ? "text-xs font-medium px-1.5 py-0.5 rounded-full bg-green-900/30 text-green-400"
                            : "text-xs font-medium px-1.5 py-0.5 rounded-full bg-red-900/30 text-red-400"
                        }
                      >
                        {r.ok ? "OK" : "Falló"}
                      </span>
                      {r.detail && (
                        <span className="text-zinc-500 truncate max-w-xs ml-2">
                          {r.detail}
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
