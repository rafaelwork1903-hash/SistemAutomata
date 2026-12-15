"use client";

import { useState, useEffect, useCallback, Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import type { Integration, OAuthProvider, Provider } from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import { Link as LLink, Trash2, Play, RefreshCw, AlertCircle, CheckCircle, ExternalLink } from "lucide-react";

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

const REFRESHABLE_PROVIDERS = new Set<string>(["gmail", "linear", "slack"]);

function OAuthStatusBanner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [dismissed, setDismissed] = useState(false);
  const status = searchParams.get("oauth_status");
  const provider = searchParams.get("provider");
  const reason = searchParams.get("reason");

  if (!status || dismissed) return null;

  const handleClose = () => {
    setDismissed(true);
    router.replace("/settings/integrations");
  };

  if (status === "error") {
    return (
      <div className="flex items-center gap-3 rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200">
        <AlertCircle className="h-5 w-5 flex-shrink-0" />
        <span>
          Error en la conexión OAuth2 con {provider?.toUpperCase() || "proveedor"}:
          {reason === "state_invalid" ? " Estado inválido o expirado (replay)" : ` ${reason || "Desconocido"}`}
        </span>
        <button
          type="button"
          onClick={handleClose}
          aria-label="Cerrar aviso"
          className="ml-auto text-red-400 hover:text-red-200"
        >
          ×
        </button>
      </div>
    );
  }

  if (status === "connected") {
    return (
      <div className="flex items-center gap-3 rounded-lg border border-green-500/30 bg-green-500/10 p-3 text-sm text-green-200">
        <CheckCircle className="h-5 w-5 flex-shrink-0" />
        <span>Integración OAuth2 con {provider?.toUpperCase() || "proveedor"} conectada correctamente</span>
        <button
          type="button"
          onClick={handleClose}
          aria-label="Cerrar aviso"
          className="ml-auto text-green-400 hover:text-green-200"
        >
          ×
        </button>
      </div>
    );
  }

  return null;
}

export default function SettingsIntegrationsPage() {
  const { currentOrganization } = useAuth();
  const [integrations, setIntegrations] = useState<Integration[]>([]);
  const [oauthProviders, setOauthProviders] = useState<OAuthProvider[]>([]);
  const [loading, setLoading] = useState(true);
  const [oauthLoading, setOauthLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [openForm, setOpenForm] = useState(false);
  const [form, setForm] = useState({ provider: "linear", name: "", config: "", secret: "" });
  const [testing, setTesting] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [intData, oauthData] = await Promise.all([
        api.listIntegrations(),
        api.listOAuthProviders().catch(() => [] as OAuthProvider[]),
      ]);
      setIntegrations(intData || []);
      setOauthProviders(oauthData || []);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cargando integraciones");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, currentOrganization?.id]);

  const handleOAuthAuthorize = async (provider: Provider, name?: string) => {
    setOauthLoading(true);
    setError("");
    setNotice("");
    try {
      const res = await api.getOAuthAuthorizeUrl(provider, name);
      // Redirigir al authorize_url del proveedor (navegación externa a otro origen)
      window.location.href = res.authorize_url;
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error iniciando OAuth2");
    } finally {
      setOauthLoading(false);
    }
  };

  const handleRefresh = async (provider: Provider, integrationId: string) => {
    setRefreshing(integrationId);
    setError("");
    setNotice("");
    try {
      await api.refreshOAuthIntegration(provider, integrationId);
      setNotice(`Token OAuth2 de ${PROVIDER_LABEL[provider] || provider} renovado correctamente.`);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error refrescando token");
    } finally {
      setRefreshing(null);
    }
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setNotice("");
    let config: Record<string, unknown> = {};
    try {
      if (form.config.trim()) {
        const parsed: unknown = JSON.parse(form.config);
        if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
          setError("Config JSON debe ser un objeto (ej. {\"team\": \"OPS\"})");
          return;
        }
        config = parsed as Record<string, unknown>;
      }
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

  const canRefreshProvider = (provider: Provider): boolean => {
    const match = oauthProviders.find((p) => p.provider === provider);
    return match ? match.supports_refresh : REFRESHABLE_PROVIDERS.has(provider);
  };

  return (
    <div className="space-y-6">
      <Suspense fallback={<div className="h-8 animate-pulse bg-zinc-800 rounded" />}>
        <OAuthStatusBanner />
      </Suspense>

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

      {notice && (
        <div className="rounded-lg border border-green-500/30 bg-green-500/10 p-3 text-sm text-green-200">
          {notice}
        </div>
      )}

      {/* Conexión rápida OAuth2 (solo visible para administradores) */}
      {oauthProviders.length > 0 && (
        <Card className="p-4">
          <h2 className="text-sm font-semibold text-zinc-200 mb-3">Conexión rápida OAuth2</h2>
          <p className="text-xs text-zinc-500 mb-3">
            Conecta servicios con un solo clic usando OAuth2. Los tokens se almacenan cifrados en la bóveda.
          </p>
          <div className="flex flex-wrap gap-3">
            {oauthProviders.map((op) => (
              <button
                key={op.provider}
                type="button"
                disabled={!op.configured || oauthLoading}
                onClick={() => handleOAuthAuthorize(op.provider)}
                className={`flex items-center gap-2 px-3 py-2 rounded-lg border text-sm font-medium transition-colors ${
                  op.configured
                    ? "bg-surface-overlay border-line hover:bg-surface-hover text-zinc-100"
                    : "bg-zinc-800/50 border-zinc-700 text-zinc-500 cursor-not-allowed"
                }`}
              >
                <ExternalLink className="h-3.5 w-3.5" />
                <span>{PROVIDER_LABEL[op.provider] || op.provider}</span>
                {!op.configured && (
                  <span className="ml-auto text-xs text-zinc-500">No configurado en servidor</span>
                )}
                {op.supports_refresh && (
                  <span className="ml-2 text-[10px] px-1.5 py-0.5 rounded bg-blue-900/30 text-blue-400">Refresh</span>
                )}
              </button>
            ))}
          </div>
        </Card>
      )}

      {/* Tabla de integraciones existentes */}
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
                    {i.config?.auth_mode === "oauth2" && (
                      <span className="inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded bg-blue-900/30 text-blue-400 mt-1">
                        OAuth2
                      </span>
                    )}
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
                      {i.config?.auth_mode === "oauth2" && canRefreshProvider(i.provider) && (
                        <button
                          disabled={refreshing === i.id}
                          onClick={() => handleRefresh(i.provider, i.id)}
                          className="inline-flex items-center gap-1 text-xs text-green-400 hover:underline disabled:opacity-50"
                        >
                          {refreshing === i.id ? (
                            <>
                              <RefreshCw className="h-3 w-3 animate-spin" /> Renovando…
                            </>
                          ) : (
                            <>
                              <RefreshCw className="h-3 w-3" /> Renovar token
                            </>
                          )}
                        </button>
                      )}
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
          <h2 className="text-sm font-semibold text-zinc-200 mb-3">Conectar servicio (manual)</h2>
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