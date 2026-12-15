"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import type {
  SSOConfig,
  SSOConfigUpdatePayload,
  SSODefaultRole,
  SSOProtocol,
} from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import {
  Check,
  Copy,
  KeyRound,
  Lock,
  RefreshCw,
  Save,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";

interface SSOFormState {
  enabled: boolean;
  protocol: SSOProtocol;
  provider_name: string;
  issuer_url: string;
  client_id: string;
  client_secret: string;
  clear_client_secret: boolean;
  allowed_domains_text: string;
  default_role: SSODefaultRole;
  auto_provision: boolean;
}

function formFromConfig(cfg: SSOConfig): SSOFormState {
  return {
    enabled: cfg.enabled,
    protocol: cfg.protocol,
    provider_name: cfg.provider_name,
    issuer_url: cfg.issuer_url,
    client_id: cfg.client_id,
    client_secret: "",
    clear_client_secret: false,
    allowed_domains_text: (cfg.allowed_domains || []).join(", "),
    default_role: cfg.default_role,
    auto_provision: cfg.auto_provision,
  };
}

export default function SettingsSSOPage() {
  const { currentOrganization } = useAuth();
  const [config, setConfig] = useState<SSOConfig | null>(null);
  const [form, setForm] = useState<SSOFormState>({
    enabled: false,
    protocol: "oidc",
    provider_name: "",
    issuer_url: "",
    client_id: "",
    client_secret: "",
    clear_client_secret: false,
    allowed_domains_text: "",
    default_role: "MEMBER",
    auto_provision: false,
  });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [forbidden, setForbidden] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadConfig = useCallback(async (preserveNotice = false) => {
    setLoading(true);
    setError("");
    if (!preserveNotice) {
      setNotice("");
    }
    setForbidden(false);
    try {
      const data = await api.getSSOConfig();
      setConfig(data);
      setForm(formFromConfig(data));
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
        setConfig(null);
      } else {
        setError(e instanceof Error ? e.message : "Error cargando configuración SSO");
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadConfig(false);
  }, [loadConfig, currentOrganization?.id]);

  const handleCopyCallback = async () => {
    if (!config?.callback_url) return;
    try {
      await navigator.clipboard.writeText(config.callback_url);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setError("No se pudo copiar la URL al portapapeles.");
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");

    const domains = form.allowed_domains_text
      .split(/[,\n\s]+/)
      .map((d) => d.trim().toLowerCase().replace(/^@/, ""))
      .filter(Boolean);

    const payload: SSOConfigUpdatePayload = {
      enabled: form.enabled,
      protocol: form.protocol,
      provider_name: form.provider_name.trim(),
      issuer_url: form.issuer_url.trim(),
      client_id: form.client_id.trim(),
      allowed_domains: domains,
      default_role: form.default_role,
      auto_provision: form.auto_provision,
      clear_client_secret: form.clear_client_secret,
    };
    if (form.client_secret.trim()) {
      payload.client_secret = form.client_secret.trim();
    }

    try {
      const updated = await api.updateSSOConfig(payload);
      setConfig(updated);
      setForm(formFromConfig(updated));
      setNotice("Configuración SSO Enterprise guardada y auditada correctamente.");
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : "Error guardando configuración SSO",
      );
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center text-slate-400 text-sm">
        Cargando configuración SSO Enterprise…
      </div>
    );
  }

  if (forbidden) {
    return (
      <Card className="p-8 max-w-xl mx-auto text-center space-y-3">
        <ShieldAlert className="h-10 w-10 text-amber-400 mx-auto" />
        <h1 className="font-display text-lg font-semibold text-slate-100">
          Acceso restringido a administradores
        </h1>
        <p className="text-sm text-slate-400">
          Solo los usuarios con rol <strong className="text-slate-200">ADMIN</strong> u{" "}
          <strong className="text-slate-200">OWNER</strong> pueden configurar el proveedor
          de identidad SSO / OIDC de la organización.
        </p>
      </Card>
    );
  }

  if (!config) {
    return (
      <Card className="p-6 space-y-3">
        <p className="text-sm text-rose-300">{error || "No se pudo cargar SSO."}</p>
        <button
          type="button"
          onClick={() => void loadConfig(false)}
          className="inline-flex items-center gap-2 rounded-xl border border-line bg-surface-overlay px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-surface-raised whitespace-nowrap"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Reintentar
        </button>
      </Card>
    );
  }

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-[11px] font-mono uppercase tracking-[0.14em] text-accent-cyan">
            Identidad &amp; Gobierno
          </p>
          <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-tight text-slate-100 mt-0.5">
            SSO Enterprise (OIDC / SAML)
          </h1>
          <p className="text-sm text-slate-400 mt-1">
            Conecta Okta, Auth0, Google Workspace o Microsoft Entra ID con secretos cifrados en Vault AES-256-GCM.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadConfig(false)}
          className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-surface-raised px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-surface-overlay whitespace-nowrap shrink-0 self-start sm:self-auto"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Recargar
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5 text-sm text-rose-200">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3.5 text-sm text-emerald-200">
          {notice}
        </div>
      )}

      {/* Callback URL & Security Posture */}
      <Card className="p-5 space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <ShieldCheck className="h-5 w-5 text-accent-cyan shrink-0" />
            <div>
              <h2 className="font-display text-sm font-semibold text-slate-100">
                Callback URL (Redirect URI) para tu proveedor IdP
              </h2>
              <p className="text-xs text-slate-400">
                Registra esta URL exacta en la aplicación OIDC de tu proveedor de identidad.
              </p>
            </div>
          </div>
          <span className="font-mono text-xs text-slate-400">
            org_slug: <strong className="text-slate-200">{config.org_slug}</strong>
          </span>
        </div>

        <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
          <input
            type="text"
            readOnly
            value={config.callback_url}
            aria-label="OIDC Callback URL"
            className="input font-mono text-xs text-accent-cyan bg-surface/80"
          />
          <button
            type="button"
            onClick={() => void handleCopyCallback()}
            className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-line bg-surface-overlay px-4 py-2.5 text-xs font-medium text-slate-200 hover:border-accent-cyan/40 hover:text-white transition-colors whitespace-nowrap shrink-0"
          >
            {copied ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-400" />
                Copiada
              </>
            ) : (
              <>
                <Copy className="h-3.5 w-3.5" />
                Copiar URL
              </>
            )}
          </button>
        </div>
      </Card>

      {/* Configuration Form */}
      <Card className="p-6">
        <form onSubmit={handleSubmit} className="space-y-6">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 pb-5 border-b border-line/70">
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-sky-500/25 bg-sky-500/10">
                <KeyRound className="h-5 w-5 text-accent-cyan" />
              </div>
              <div>
                <h2 className="font-display text-base font-semibold text-slate-100">
                  Estado de SSO Enterprise
                </h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  Activa la autenticación delegada para los miembros de esta organización.
                </p>
              </div>
            </div>

            <label className="inline-flex items-center gap-3 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={form.enabled}
                onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
                className="h-4 w-4 rounded border-line bg-surface-overlay text-accent focus:ring-accent-cyan/40"
              />
              <span className="text-sm font-medium text-slate-200 whitespace-nowrap">
                {form.enabled ? "SSO habilitado" : "SSO deshabilitado"}
              </span>
            </label>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            <div>
              <label className="label" htmlFor="sso-protocol">
                Protocolo
              </label>
              <select
                id="sso-protocol"
                className="input"
                value={form.protocol}
                onChange={(e) =>
                  setForm({ ...form, protocol: e.target.value as SSOProtocol })
                }
              >
                <option value="oidc">OpenID Connect (OIDC)</option>
                <option value="saml">SAML 2.0 (preparación corporativa)</option>
              </select>
            </div>

            <div>
              <label className="label" htmlFor="sso-provider-name">
                Nombre del proveedor
              </label>
              <input
                id="sso-provider-name"
                type="text"
                className="input"
                value={form.provider_name}
                onChange={(e) => setForm({ ...form, provider_name: e.target.value })}
                placeholder="Ej. Okta Corporativo, Auth0, Entra ID"
              />
            </div>

            <div className="md:col-span-2">
              <label className="label" htmlFor="sso-issuer-url">
                Issuer URL (HTTPS público obligatorio)
              </label>
              <input
                id="sso-issuer-url"
                type="url"
                className="input font-mono text-xs"
                value={form.issuer_url}
                onChange={(e) => setForm({ ...form, issuer_url: e.target.value })}
                placeholder="https://login.miempresa.com/oauth2/default"
                required={form.enabled}
              />
              <p className="mt-1.5 text-xs text-slate-500">
                Protección anti-SSRF activa: solo se permiten URLs <code className="font-mono">https://</code> con dominios públicos (bloquea localhost e IPs privadas o de metadatos).
              </p>
            </div>

            <div>
              <label className="label" htmlFor="sso-client-id">
                Client ID
              </label>
              <input
                id="sso-client-id"
                type="text"
                className="input font-mono text-xs"
                value={form.client_id}
                onChange={(e) => setForm({ ...form, client_id: e.target.value })}
                placeholder="0oa1bcdef2ghijklm357"
                required={form.enabled}
              />
            </div>

            <div>
              <label className="label" htmlFor="sso-client-secret">
                Client Secret (cifrado en Vault AES-256-GCM)
              </label>
              <div className="relative">
                <Lock className="absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                <input
                  id="sso-client-secret"
                  type="password"
                  className="input pl-10 font-mono text-xs"
                  value={form.client_secret}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      client_secret: e.target.value,
                      clear_client_secret: false,
                    })
                  }
                  placeholder={
                    config.has_client_secret
                      ? `Secreto almacenado (${config.secret_masked}) — dejar vacío para mantener`
                      : "Introduce el Client Secret del IdP"
                  }
                  autoComplete="new-password"
                />
              </div>
              {config.has_client_secret && (
                <label className="mt-2 inline-flex items-center gap-2 text-xs text-slate-400 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={form.clear_client_secret}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        clear_client_secret: e.target.checked,
                        client_secret: e.target.checked ? "" : form.client_secret,
                      })
                    }
                    className="h-3.5 w-3.5 rounded border-line bg-surface-overlay text-rose-500"
                  />
                  Eliminar Client Secret actual al guardar
                </label>
              )}
            </div>

            <div className="md:col-span-2">
              <label className="label" htmlFor="sso-allowed-domains">
                Dominios de correo permitidos (separados por comas)
              </label>
              <input
                id="sso-allowed-domains"
                type="text"
                className="input font-mono text-xs"
                value={form.allowed_domains_text}
                onChange={(e) =>
                  setForm({ ...form, allowed_domains_text: e.target.value })
                }
                placeholder="acme.com, acme.es"
              />
              <p className="mt-1.5 text-xs text-slate-500">
                Si se especifica al menos un dominio, cualquier inicio de sesión SSO con un correo fuera de esta lista será rechazado con HTTP 403.
              </p>
            </div>

            <div>
              <label className="label" htmlFor="sso-default-role">
                Rol por defecto en auto-provisioning
              </label>
              <select
                id="sso-default-role"
                className="input"
                value={form.default_role}
                onChange={(e) =>
                  setForm({ ...form, default_role: e.target.value as SSODefaultRole })
                }
              >
                <option value="VIEWER">VIEWER (solo lectura)</option>
                <option value="MEMBER">MEMBER (operador estándar)</option>
              </select>
              <p className="mt-1.5 text-xs text-slate-500">
                Principio de mínimo privilegio: SSO nunca asigna ADMIN ni OWNER automáticamente.
              </p>
            </div>

            <div className="flex flex-col justify-center">
              <label className="inline-flex items-start gap-3 rounded-xl border border-line/70 bg-surface-overlay/45 p-3.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={form.auto_provision}
                  onChange={(e) =>
                    setForm({ ...form, auto_provision: e.target.checked })
                  }
                  className="mt-0.5 h-4 w-4 rounded border-line bg-surface-overlay text-accent"
                />
                <span className="text-xs leading-relaxed">
                  <strong className="block text-slate-200">
                    Auto-provisioning (Just-In-Time)
                  </strong>
                  <span className="text-slate-400">
                    Crea automáticamente el usuario y su membresía con el rol por defecto si su dominio está permitido.
                  </span>
                </span>
              </label>
            </div>
          </div>

          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 pt-4 border-t border-line/70">
            <p className="text-xs text-slate-500 font-mono">
              {config.updated_at
                ? `Última actualización: ${new Date(config.updated_at).toLocaleString("es-ES")}`
                : "Aún sin guardar en base de datos"}
            </p>
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center justify-center gap-2 rounded-xl bg-accent px-5 py-2.5 text-xs font-semibold text-white shadow-glow transition-colors hover:bg-accent-hover disabled:opacity-55 whitespace-nowrap shrink-0"
            >
              <Save className="h-4 w-4" />
              {saving ? "Guardando…" : "Guardar configuración SSO"}
            </button>
          </div>
        </form>
      </Card>
    </div>
  );
}
