"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { useAuth } from "@/contexts/AuthContext";
import { Mail, ShieldCheck, Lock, ArrowRight } from "lucide-react";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [localError, setLocalError] = useState("");
  const { login, error: authError, setError: setAuthError } = useAuth();
  const router = useRouter();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setLocalError("");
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

  const displayError = localError || authError;

  return (
    <main className="flex min-h-screen items-center justify-center bg-surface px-4">
      <div className="w-full max-w-md space-y-6">
        <div className="flex flex-col items-center">
          <ShieldCheck className="h-12 w-12 text-accent mb-2" />
          <h1 className="text-2xl font-bold text-zinc-100">SistemAutomata</h1>
          <p className="text-zinc-400 text-sm">Acceso al centro operativo</p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {displayError && (
            <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200">
              {displayError}
            </div>
          )}
          <div className="space-y-2">
            <label className="label">Correo electrónico</label>
            <div className="relative">
              <Mail className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500 h-4 w-4" />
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
          <div className="space-y-2">
            <label className="label">Contraseña</label>
            <div className="relative">
              <Lock className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500 h-4 w-4" />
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
            className="w-full flex items-center justify-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-white hover:bg-accent-hover disabled:opacity-60"
          >
            {loading ? "Entrando..." : "Iniciar sesión"}
            <ArrowRight className="h-4 w-4" />
          </button>
        </form>

        <p className="text-center text-sm text-zinc-400">
          ¿Primera vez?{" "}
          <Link
            href="/register"
            className="text-accent hover:text-accent-hover underline underline-offset-4"
          >
            Crear organización
          </Link>
        </p>
      </div>
    </main>
  );
}
