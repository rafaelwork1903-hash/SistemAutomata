"use client";

import { useState, useEffect, useCallback } from "react";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import type { Integration } from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import { Link as LLink, Trash2, Play } from "lucide-react";

const PROVIDER_LABEL: Record<string, string> = {
  linear: "Linear",
  github: "GitHub",
  slack: "Slack",
  gmail: "Gmail",
  odoo: "Odoo",
  http: "API HTTP",
  webpush: "Web Push",
  mcp: "MCP",
};

export default function SettingsIntegrationsPage() {
  const { currentOrganization } = useAuth();
  const [integrations, setIntegrations] = useState<Integration[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [openForm, setOpenForm] = useState(false);
  const [form, setForm] = useState({ provider: "linear", name: "", config: "", secret: "" });
  const [testing, setTesting] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await api.listIntegrations();
      setIntegrations(data || []);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cargando integraciones");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, currentOrganization?.id]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    let config: Record<string, unknown> = {};
    try {
      if (form.config.trim()) config = JSON.parse(form.config);
    } catch {
      setError("Config JSON inválida");
      return;
    }
    try {
      await api.createIntegration({
        provider: form.provider,
        name: form.name,
        config,
        secret: form.secret || undefined,
      });
      setOpenForm(false);
      setForm({ provider: "linear", name: "", config: "", secret: "" });
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error creando integración");
    }
  };

  const handleTest = async (id: string) => {
    setTesting(id);
    try {
      const res = await api.testIntegration(id);
      await load();
      alert(res.ok ? `Integración OK (${res.latency_ms ?? 0}ms)` : `Error: ${res.detail}`);
    } catch (e: unknown) {
      alert(`Error: ${e instanceof Error ? e.message : "Error desconocido"}`);
    } finally {
      setTesting(null);
    }
  };

  const handleDelete = async (id: string) => {
    if (!confirm("¿Eliminar integración?")) return;
    try {
      await api.deleteIntegration(id);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error eliminando");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Integraciones</h1>
          <p className="text-zinc-400 text-sm">Conectores y credenciales (cifradas en bóveda)</p>
        </div>
        <button
          onClick={() => setOpenForm(true)}
          className="flex items-center gap-2 rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white hover:bg-accent-hover"
        >
          <LLink className="h-4 w-4" /> Conectar servicio
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200">
          {error}
        </div>
      )}

      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse border border-line">
          <thead>
            <tr className="bg-surface border-b border-line text-xs text-zinc-400 uppercase">
              <th className="p-3">Servicio</th>
              <th className="p-3">Nombre</th>
              <th className="p-3">Estado</th>
              <th className="p-3 text-right">Acciones</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {loading ? (
              <tr>
                <td colSpan={4} className="p-4 text-center text-zinc-500">
                  Cargando…
                </td>
              </tr>
            ) : integrations.length === 0 ? (
              <tr>
                <td colSpan={4} className="p-4 text-center text-zinc-500">
                  Sin integraciones configuradas.
                </td>
              </tr>
            ) : (
              integrations.map((i) => (
                <tr key={i.id} className="hover:bg-surface-overlay transition-colors">
                  <td className="p-3">
                    <div className="font-medium text-zinc-200">
                      {PROVIDER_LABEL[i.provider] || i.provider}
                    </div>
                    <div className="text-xs text-zinc-500">
                      {String(i.config?.team ?? i.config?.host ?? "")}
                    </div>
                  </td>
                  <td className="p-3">{i.name}</td>
                  <td className="p-3">
                    <span
                      className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                        i.status === "connected"
                          ? "bg-green-900/30 text-green-400"
                          : i.status === "error"
                            ? "bg-red-900/30 text-red-400"
                            : "bg-zinc-800 text-zinc-500"
                      }`}
                    >
                      {i.status}
                    </span>
                  </td>
                  <td className="p-3 text-right">
                    <div className="inline-flex items-center gap-3">
                      <button
                        disabled={testing === i.id}
                        onClick={() => handleTest(i.id)}
                        className="inline-flex items-center gap-1 text-xs text-blue-400 hover:underline disabled:opacity-50"
                      >
                        {testing === i.id ? (
                          "Probando…"
                        ) : (
                          <>
                            <Play className="h-3 w-3" /> Probar
                          </>
                        )}
                      </button>
                      <button
                        onClick={() => handleDelete(i.id)}
                        className="inline-flex items-center gap-1 text-xs text-red-400 hover:underline"
                      >
                        <Trash2 className="h-3 w-3" /> Eliminar
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {openForm && (
        <Card className="p-5 mt-4">
          <h2 className="text-sm font-semibold text-zinc-200 mb-3">Conectar servicio</h2>
          <form onSubmit={handleCreate} className="space-y-4">
            <div className="space-y-2">
              <label className="label">Servicio</label>
              <select
                className="input"
                value={form.provider}
                onChange={(e) => setForm({ ...form, provider: e.target.value })}
              >
                {["linear", "github", "slack", "gmail", "odoo", "http", "mcp"].map((p) => (
                  <option key={p} value={p}>
                    {PROVIDER_LABEL[p]}
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-2">
              <label className="label">Nombre (referencia)</label>
              <input
                className="input"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                required
              />
            </div>
            <div className="space-y-2">
              <label className="label">Config (JSON)</label>
              <textarea
                className="input h-24 font-mono text-xs"
                value={form.config}
                onChange={(e) => setForm({ ...form, config: e.target.value })}
                placeholder='{"team": "OPS"}'
              />
            </div>
            <div className="space-y-2">
              <label className="label">Secreto (API key / token)</label>
              <input
                className="input"
                type="password"
                value={form.secret}
                onChange={(e) => setForm({ ...form, secret: e.target.value })}
                placeholder="sk-…"
              />
              <p className="text-xs text-zinc-500">Se cifra en la bóveda por organización.</p>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setOpenForm(false)}
                className="px-3 py-1.5 text-sm text-zinc-400 hover:text-zinc-200"
              >
                Cancelar
              </button>
              <button
                type="submit"
                className="px-3 py-1.5 text-sm font-semibold text-white bg-accent rounded hover:bg-accent-hover"
              >
                Conectar
              </button>
            </div>
          </form>
        </Card>
      )}
    </div>
  );
}
