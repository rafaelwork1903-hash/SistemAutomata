"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { useAuth } from "@/contexts/AuthContext";
import { ArrowRight, Building2, Lock, Mail, User } from "lucide-react";

export default function RegisterPage() {
  const [form, setForm] = useState({
    email: "",
    password: "",
    full_name: "",
    org_name: "",
  });
  const [loading, setLoading] = useState(false);
  const [localError, setLocalError] = useState("");
  const { register, error: authError, setError: setAuthError } = useAuth();
  const router = useRouter();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setLocalError("");
    setAuthError(null);
    try {
      await register(form);
      router.push("/dashboard");
    } catch (e: unknown) {
      if (e instanceof Error && e.message) {
        setLocalError(e.message);
      }
    } finally {
      setLoading(false);
    }
  };

  const displayError = localError || authError;

  return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden bg-surface px-4 py-10 auth-grid">
      <div
        className="pointer-events-none absolute inset-x-0 top-0 h-80 bg-gradient-to-b from-accent/15 via-accent-cyan/5 to-transparent"
        aria-hidden="true"
      />
      <div className="relative z-10 w-full max-w-lg animate-slide-up">
        <div className="rounded-2xl border border-line/90 bg-surface-raised/90 p-7 sm:p-8 shadow-overlay backdrop-blur-xl space-y-6">
          <div className="flex flex-col items-center text-center space-y-2">
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-accent to-sky-500 text-white shadow-glow">
              <span className="font-display text-base font-bold tracking-tight">SA</span>
            </div>
            <h1 className="font-display text-2xl font-bold tracking-tight text-slate-100">
              Crear organización
            </h1>
            <p className="text-sm text-slate-400">
              Despliega tu espacio multi-tenant con agentes IA y flujos
            </p>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            {displayError && (
              <div className="rounded-xl border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200">
                {displayError}
              </div>
            )}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="label">Nombre completo</label>
                <div className="relative">
                  <User className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-500 h-4 w-4" />
                  <input
                    type="text"
                    className="input pl-10"
                    value={form.full_name}
                    onChange={(e) => setForm({ ...form, full_name: e.target.value })}
                    placeholder="María López"
                  />
                </div>
              </div>
              <div>
                <label className="label">Correo</label>
                <div className="relative">
                  <Mail className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-500 h-4 w-4" />
                  <input
                    type="email"
                    className="input pl-10"
                    value={form.email}
                    onChange={(e) => setForm({ ...form, email: e.target.value })}
                    placeholder="maria@empresa.com"
                    required
                  />
                </div>
              </div>
            </div>
            <div>
              <label className="label">Contraseña (mínimo 8 caracteres)</label>
              <div className="relative">
                <Lock className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-500 h-4 w-4" />
                <input
                  type="password"
                  className="input pl-10"
                  value={form.password}
                  onChange={(e) => setForm({ ...form, password: e.target.value })}
                  minLength={8}
                  required
                />
              </div>
            </div>
            <div>
              <label className="label">Nombre de la organización</label>
              <div className="relative">
                <Building2 className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-500 h-4 w-4" />
                <input
                  type="text"
                  className="input pl-10"
                  value={form.org_name}
                  onChange={(e) => setForm({ ...form, org_name: e.target.value })}
                  placeholder="Mi Empresa S.A."
                  required
                />
              </div>
            </div>
            <button
              type="submit"
              disabled={loading}
              className="w-full flex items-center justify-center gap-2 rounded-xl bg-accent px-4 py-2.5 text-sm font-semibold text-white shadow-glow transition-colors hover:bg-accent-hover disabled:opacity-60 whitespace-nowrap"
            >
              {loading ? "Creando espacio…" : "Crear y entrar"}
              <ArrowRight className="h-4 w-4 shrink-0" />
            </button>
          </form>

          <p className="text-center text-sm text-slate-400">
            ¿Ya tienes cuenta?{" "}
            <Link
              href="/login"
              className="font-medium text-accent-cyan hover:text-sky-300 underline underline-offset-4"
            >
              Iniciar sesión
            </Link>
          </p>
        </div>
      </div>
    </main>
  );
}
