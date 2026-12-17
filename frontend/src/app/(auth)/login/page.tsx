"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import Image from "next/image";
import { api } from "@/lib/api-client";
import { useAuth } from "@/contexts/AuthContext";
import { Eye, EyeOff } from "lucide-react";

const REMEMBERED_EMAIL_KEY = "sa_remembered_email";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(false);
  const [orgSlug, setOrgSlug] = useState("");
  const [mode, setMode] = useState<"credentials" | "sso" | "forgot">("credentials");
  const [loading, setLoading] = useState(false);
  const [ssoLoading, setSsoLoading] = useState(false);
  const [imgFailed, setImgFailed] = useState(false);
  const [localError, setLocalError] = useState("");
  const [ssoNotice, setSsoNotice] = useState("");
  const { login, error: authError, setError: setAuthError } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      const savedEmail = window.localStorage.getItem(REMEMBERED_EMAIL_KEY);
      if (savedEmail) {
        setEmail(savedEmail);
        setRememberMe(true);
      }
    } catch {
      // Ignore storage access restrictions
    }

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
      if (typeof window !== "undefined") {
        try {
          if (rememberMe && email.trim()) {
            window.localStorage.setItem(REMEMBERED_EMAIL_KEY, email.trim());
          } else {
            window.localStorage.removeItem(REMEMBERED_EMAIL_KEY);
          }
        } catch {
          // Ignore storage access restrictions
        }
      }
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

  const pillInputClass =
    "w-full rounded-full border border-white/45 bg-black/20 px-5 py-2.5 text-sm text-white " +
    "placeholder:text-white/80 transition-colors duration-150 " +
    "focus:border-white focus:bg-black/30 focus:outline-none focus:ring-2 focus:ring-white/25";

  return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden bg-slate-950 px-4 py-10">
      {/* Cosmos horizon fallback gradient + generated cityscape backdrop */}
      <div
        className="pointer-events-none fixed inset-0 bg-gradient-to-br from-[#0d222c] via-[#2b4248] to-[#c77f4d]"
        aria-hidden="true"
      />
      {!imgFailed && (
        <Image
          src="/images/login-cosmos-backdrop.jpg"
          alt=""
          aria-hidden="true"
          fill
          priority
          unoptimized
          sizes="100vw"
          onError={() => setImgFailed(true)}
          className="pointer-events-none fixed inset-0 object-cover object-center"
        />
      )}
      <div
        className="pointer-events-none fixed inset-0 bg-gradient-to-b from-slate-950/30 via-slate-950/15 to-slate-950/45"
        aria-hidden="true"
      />

      <div className="relative z-10 w-full max-w-[380px] animate-slide-up">
        <div className="rounded-xl border border-white/40 bg-slate-950/25 px-7 py-8 sm:px-8 sm:py-9 shadow-overlay backdrop-blur-md space-y-5">
          <div className="text-center space-y-1">
            <h1 className="font-serif text-3xl font-bold tracking-normal text-white">
              {mode === "sso"
                ? "Acceso SSO"
                : mode === "forgot"
                  ? "Recuperar acceso"
                  : "Iniciar sesión"}
            </h1>
            <p className="text-xs text-white/80">SistemAutomata</p>
          </div>

          {ssoNotice && (
            <div
              role="status"
              className="rounded-xl border border-emerald-300/40 bg-emerald-950/55 px-3.5 py-2.5 text-xs text-emerald-100"
            >
              {ssoNotice}
            </div>
          )}

          {displayError && (
            <div
              role="alert"
              className="rounded-xl border border-red-300/45 bg-red-950/60 px-3.5 py-2.5 text-xs text-red-100"
            >
              {displayError}
            </div>
          )}

          {mode === "credentials" && (
            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label htmlFor="login-email" className="sr-only">
                  Correo electrónico
                </label>
                <input
                  id="login-email"
                  type="email"
                  autoComplete="email"
                  className={pillInputClass}
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="Correo electrónico"
                  required
                />
              </div>

              <div className="relative">
                <label htmlFor="login-password" className="sr-only">
                  Contraseña
                </label>
                <input
                  id="login-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  className={`${pillInputClass} pr-11`}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Contraseña"
                  required
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? "Ocultar contraseña" : "Mostrar contraseña"}
                  className="absolute right-3.5 top-1/2 -translate-y-1/2 rounded-full p-1 text-white/80 transition-colors hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white/60"
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>

              <div className="flex items-center justify-between gap-2 px-1 text-xs text-white/90">
                <label className="inline-flex items-center gap-2 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={rememberMe}
                    onChange={(e) => setRememberMe(e.target.checked)}
                    className="h-3.5 w-3.5 rounded-sm border border-white/60 bg-white/10 accent-white cursor-pointer"
                  />
                  <span>Recordarme</span>
                </label>
                <button
                  type="button"
                  onClick={() => {
                    setMode("forgot");
                    setLocalError("");
                  }}
                  className="text-white/90 hover:text-white hover:underline underline-offset-4 whitespace-nowrap"
                >
                  ¿Olvidaste tu contraseña?
                </button>
              </div>

              <button
                type="submit"
                disabled={loading}
                className="w-full rounded-full bg-white px-5 py-2.5 text-sm font-semibold text-slate-900 shadow-sm transition-colors duration-150 hover:bg-white/90 disabled:opacity-60 whitespace-nowrap"
              >
                {loading ? "Entrando…" : "Entrar"}
              </button>
            </form>
          )}

          {mode === "sso" && (
            <form onSubmit={handleSsoStart} className="space-y-4">
              <div>
                <label htmlFor="login-org-slug" className="sr-only">
                  Slug de la organización
                </label>
                <input
                  id="login-org-slug"
                  type="text"
                  className={`${pillInputClass} font-mono text-xs`}
                  value={orgSlug}
                  onChange={(e) => setOrgSlug(e.target.value)}
                  placeholder="Slug de la organización (ej. mi-empresa)"
                  required
                />
                <p className="mt-2 px-2 text-xs text-white/80">
                  Te redirigiremos al proveedor OIDC corporativo configurado por tu administrador.
                </p>
              </div>
              <button
                type="submit"
                disabled={ssoLoading}
                className="w-full rounded-full bg-white px-5 py-2.5 text-sm font-semibold text-slate-900 shadow-sm transition-colors duration-150 hover:bg-white/90 disabled:opacity-60 whitespace-nowrap"
              >
                {ssoLoading ? "Conectando con IdP…" : "Continuar con SSO (OIDC)"}
              </button>
            </form>
          )}

          {mode === "forgot" && (
            <div className="space-y-4 text-xs text-white/90">
              <div className="rounded-xl border border-white/30 bg-black/25 p-4 space-y-2 leading-relaxed">
                <p className="font-semibold text-white">
                  Restablecimiento gestionado por organización
                </p>
                <p className="text-white/80">
                  Por aislamiento multi-tenant, solicita al administrador de tu organización un
                  restablecimiento de acceso o ingresa directamente mediante tu proveedor SSO
                  corporativo.
                </p>
              </div>
              <div className="flex flex-col gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setMode("sso");
                    setLocalError("");
                  }}
                  className="w-full rounded-full bg-white px-5 py-2.5 text-sm font-semibold text-slate-900 shadow-sm transition-colors hover:bg-white/90 whitespace-nowrap"
                >
                  Usar SSO Enterprise
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setMode("credentials");
                    setLocalError("");
                  }}
                  className="w-full rounded-full border border-white/40 bg-black/20 px-5 py-2 text-xs font-medium text-white hover:bg-black/30 whitespace-nowrap"
                >
                  Volver a correo y contraseña
                </button>
              </div>
            </div>
          )}

          <div className="space-y-2.5 pt-1 text-center text-xs text-white/90">
            <p>
              ¿No tienes cuenta?{" "}
              <Link
                href="/register"
                className="font-semibold text-white hover:underline underline-offset-4"
              >
                Regístrate aquí
              </Link>
            </p>

            {mode !== "forgot" && (
              <div className="pt-1 border-t border-white/20">
                <button
                  type="button"
                  onClick={() => {
                    setMode((prev) => (prev === "sso" ? "credentials" : "sso"));
                    setLocalError("");
                  }}
                  className="text-xs font-medium text-white/85 hover:text-white hover:underline underline-offset-4 whitespace-nowrap"
                >
                  {mode === "sso"
                    ? "Volver a correo y contraseña"
                    : "Acceder con SSO Enterprise"}
                </button>
              </div>
            )}
          </div>
        </div>
      </div>
    </main>
  );
}
