"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { api } from "@/lib/api-client";
import { useAuth } from "@/contexts/AuthContext";
import { ArrowRight, KeyRound, Lock, Mail } from "lucide-react";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [orgSlug, setOrgSlug] = useState("");
  const [showSso, setShowSso] = useState(false);
  const [loading, setLoading] = useState(false);
  const [ssoLoading, setSsoLoading] = useState(false);
  const [localError, setLocalError] = useState("");
  const [ssoNotice, setSsoNotice] = useState("");
  const { login, error: authError, setError: setAuthError } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (typeof window === "undefined") return;
    const hash = window.location.hash.replace(/^#/, "");
    if (!hash) return;
    const params = new URLSearchParams(hash);
    if (params.get("sso_status") === "ok") {
      const slug = params.get("org") || "";
      setSsoNotice(
        slug
          ? `Autenticación SSO completada para la organización «${slug}».`
          : "Autenticación SSO completada.",
      );
      window.history.replaceState(null, "", window.location.pathname);
    }
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setLocalError("");
    setSsoNotice("");
    setAuthError(null);
    try {
      await login(email, password);
      router.push("/dashboard");
    } catch (e: unknown) {
      if (e instanceof Error && e.message) {
        setLocalError(e.message);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleSsoStart = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = orgSlug.trim().toLowerCase();
    if (!cleaned) {
      setLocalError("Introduce el identificador (slug) de tu organización.");
      return;
    }
    setSsoLoading(true);
    setLocalError("");
    setSsoNotice("");
    setAuthError(null);
    try {
      const res = await api.getSSOAuthorizeUrl(cleaned);
      if (res.authorize_url && res.authorize_url.startsWith("https://")) {
        window.location.assign(res.authorize_url);
      } else {
        setLocalError("El servidor devolvió una URL de autorización SSO inválida.");
      }
    } catch (err: unknown) {
      setLocalError(
        err instanceof Error ? err.message : "No se pudo iniciar el acceso SSO.",
      );
    } finally {
      setSsoLoading(false);
    }
  };

  const displayError = localError || authError;

  return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden bg-surface px-4 py-10 auth-grid">
      <div
        className="pointer-events-none absolute inset-x-0 top-0 h-80 bg-gradient-to-b from-accent/15 via-accent-cyan/5 to-transparent"
        aria-hidden="true"
      />
      <div className="relative z-10 w-full max-w-md animate-slide-up">
        <div className="rounded-2xl border border-line/90 bg-surface-raised/90 p-7 sm:p-8 shadow-overlay backdrop-blur-xl space-y-6">
          <div className="flex flex-col items-center text-center space-y-2">
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-accent to-sky-500 text-white shadow-glow">
              <span className="font-display text-base font-bold tracking-tight">SA</span>
            </div>
            <h1 className="font-display text-2xl font-bold tracking-tight text-slate-100">
              SistemAutomata
            </h1>
            <p className="text-sm text-slate-400">Acceso al centro operativo de agentes</p>
          </div>

          {ssoNotice && (
            <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm text-emerald-200">
              {ssoNotice}
            </div>
          )}

          {displayError && (
            <div className="rounded-xl border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200">
              {displayError}
            </div>
          )}

          {!showSso ? (
            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label className="label">Correo electrónico</label>
                <div className="relative">
                  <Mail className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-500 h-4 w-4" />
                  <input
                    type="email"
                    className="input pl-10"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="nombre@empresa.com"
                    required
                  />
                </div>
              </div>
              <div>
                <label className="label">Contraseña</label>
                <div className="relative">
                  <Lock className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-500 h-4 w-4" />
                  <input
                    type="password"
                    className="input pl-10"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
                  />
                </div>
              </div>
              <button
                type="submit"
                disabled={loading}
                className="w-full flex items-center justify-center gap-2 rounded-xl bg-accent px-4 py-2.5 text-sm font-semibold text-white shadow-glow transition-colors hover:bg-accent-hover disabled:opacity-60 whitespace-nowrap"
              >
                {loading ? "Entrando…" : "Iniciar sesión"}
                <ArrowRight className="h-4 w-4 shrink-0" />
              </button>
            </form>
          ) : (
            <form onSubmit={handleSsoStart} className="space-y-4">
              <div>
                <label className="label">Slug de la organización</label>
                <div className="relative">
                  <KeyRound className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-500 h-4 w-4" />
                  <input
                    type="text"
                    className="input pl-10 font-mono text-xs"
                    value={orgSlug}
                    onChange={(e) => setOrgSlug(e.target.value)}
                    placeholder="mi-empresa"
                    required
                  />
                </div>
                <p className="mt-1.5 text-xs text-slate-500">
                  Te redirigiremos al proveedor OIDC corporativo configurado por tu administrador.
                </p>
              </div>
              <button
                type="submit"
                disabled={ssoLoading}
                className="w-full flex items-center justify-center gap-2 rounded-xl bg-accent px-4 py-2.5 text-sm font-semibold text-white shadow-glow transition-colors hover:bg-accent-hover disabled:opacity-60 whitespace-nowrap"
              >
                {ssoLoading ? "Conectando con IdP…" : "Continuar con SSO (OIDC)"}
                <ArrowRight className="h-4 w-4 shrink-0" />
              </button>
            </form>
          )}

          <div className="pt-1 border-t border-line/70 flex flex-col gap-3">
            <button
              type="button"
              onClick={() => {
                setShowSso((prev) => !prev);
                setLocalError("");
              }}
              className="w-full flex items-center justify-center gap-2 rounded-xl border border-line bg-surface-overlay/60 px-4 py-2 text-xs font-medium text-slate-200 transition-colors hover:border-accent-cyan/40 hover:bg-surface-overlay whitespace-nowrap"
            >
              <KeyRound className="h-3.5 w-3.5 text-accent-cyan shrink-0" />
              {showSso ? "Volver a correo y contraseña" : "Iniciar sesión con SSO Enterprise"}
            </button>

            <p className="text-center text-sm text-slate-400">
              ¿Primera vez?{" "}
              <Link
                href="/register"
                className="font-medium text-accent-cyan hover:text-sky-300 underline underline-offset-4"
              >
                Crear organización
              </Link>
            </p>
          </div>
        </div>
      </div>
    </main>
  );
}
