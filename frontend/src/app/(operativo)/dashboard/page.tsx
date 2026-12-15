"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import {
  TASK_STATUS_LABELS,
  TASK_PRIORITY_LABELS,
  type Task,
} from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  Bot,
  CheckCircle2,
  Clock,
  CreditCard,
  FileText,
  KeyRound,
  TrendingUp,
} from "lucide-react";

interface DashboardStats {
  total: number;
  byStatus: Record<string, number>;
  byPriority: Record<string, number>;
}

const NUMBER_FORMAT = new Intl.NumberFormat("es-ES");

function statusIndicator(status: Task["status"]) {
  switch (status) {
    case "done":
      return { dot: "bg-emerald-400", text: "text-emerald-300" };
    case "in_progress":
      return { dot: "bg-accent-cyan", text: "text-sky-300" };
    case "blocked":
      return { dot: "bg-rose-400", text: "text-rose-300" };
    case "review":
      return { dot: "bg-amber-400", text: "text-amber-300" };
    default:
      return { dot: "bg-slate-500", text: "text-slate-400" };
  }
}

export default function DashboardPage() {
  const { currentOrganization } = useAuth();
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [recent, setRecent] = useState<Task[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    setLoading(true);
    setError("");
    api
      .listTasks({ limit: "50" })
      .then((data) => {
        const items = data.items || [];
        setRecent(items);
        const byStatus: Record<string, number> = {};
        const byPriority: Record<string, number> = {};
        items.forEach((t) => {
          byStatus[t.status] = (byStatus[t.status] || 0) + 1;
          byPriority[t.priority] = (byPriority[t.priority] || 0) + 1;
        });
        setStats({ total: data.total, byStatus, byPriority });
      })
      .catch((e: unknown) =>
        setError(e instanceof Error ? e.message : "Error cargando panel"),
      )
      .finally(() => setLoading(false));
  }, [currentOrganization?.id]);

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center text-slate-400 text-sm">
        Cargando panel operativo…
      </div>
    );
  }
  if (error) {
    return (
      <Card className="p-5 border-red-500/30 bg-red-500/10 text-red-200 text-sm">
        {error}
      </Card>
    );
  }

  const totalTasks = stats?.total ?? 0;
  const statRows = [
    {
      label: "Tareas totales",
      value: totalTasks,
      icon: TrendingUp,
      accent: "text-accent-cyan",
      ring: "bg-sky-500/10 border-sky-500/20",
    },
    {
      label: "Pendientes",
      value: stats?.byStatus?.todo ?? 0,
      icon: Clock,
      accent: "text-slate-300",
      ring: "bg-slate-500/10 border-slate-500/20",
    },
    {
      label: "En progreso",
      value: stats?.byStatus?.in_progress ?? 0,
      icon: AlertTriangle,
      accent: "text-amber-400",
      ring: "bg-amber-500/10 border-amber-500/20",
    },
    {
      label: "Completadas",
      value: stats?.byStatus?.done ?? 0,
      icon: CheckCircle2,
      accent: "text-emerald-400",
      ring: "bg-emerald-500/10 border-emerald-500/20",
    },
  ];

  const priorityBarColors: Record<string, string> = {
    urgent: "bg-rose-500",
    high: "bg-amber-400",
    medium: "bg-accent-cyan",
    low: "bg-slate-500",
  };

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-[11px] font-mono uppercase tracking-[0.14em] text-accent-cyan">
            {currentOrganization?.name ?? "Organización activa"}
          </p>
          <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-tight text-slate-100 mt-0.5">
            Panel operativo
          </h1>
          <p className="text-slate-400 text-sm mt-1">
            Resumen en tiempo real de tareas, ejecución de agentes y gobierno de la organización.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            href="/agents"
            className="inline-flex items-center gap-1.5 rounded-xl bg-accent px-3.5 py-2 text-xs font-semibold text-white shadow-glow transition-colors hover:bg-accent-hover whitespace-nowrap shrink-0"
          >
            <Bot className="h-3.5 w-3.5" />
            Ejecutar agente
          </Link>
          <Link
            href="/settings/observability"
            className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-surface-raised px-3.5 py-2 text-xs font-medium text-slate-200 transition-colors hover:bg-surface-overlay whitespace-nowrap shrink-0"
          >
            <Activity className="h-3.5 w-3.5 text-accent-cyan" />
            Observabilidad
          </Link>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {statRows.map((s) => (
          <Card key={s.label} className="p-5 hover:border-slate-700/90">
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-[11px] font-medium uppercase tracking-[0.08em] text-slate-400">
                  {s.label}
                </p>
                <p className="mt-2 font-display text-3xl font-bold text-slate-100 tabular-nums">
                  {NUMBER_FORMAT.format(s.value)}
                </p>
              </div>
              <div
                className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border ${s.ring}`}
              >
                <s.icon className={`h-5 w-5 ${s.accent}`} />
              </div>
            </div>
          </Card>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <Card className="p-5 lg:col-span-2">
          <div className="flex items-center justify-between gap-2 mb-4">
            <h2 className="font-display text-sm font-semibold text-slate-100 flex items-center gap-2">
              <FileText className="h-4 w-4 text-accent-cyan" />
              Tareas recientes
            </h2>
            <Link
              href="/tasks"
              className="inline-flex items-center gap-1 text-xs font-medium text-accent-cyan hover:text-sky-300 whitespace-nowrap"
            >
              Ver todas
              <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>
          </div>
          {recent.length === 0 ? (
            <p className="text-sm text-slate-500 py-8 text-center">
              No hay tareas registradas en esta organización.
            </p>
          ) : (
            <div className="divide-y divide-line/60">
              {recent.slice(0, 8).map((t) => {
                const indicator = statusIndicator(t.status);
                return (
                  <div
                    key={t.id}
                    className="flex items-center justify-between gap-4 py-3 first:pt-0 last:pb-0 text-sm"
                  >
                    <div className="min-w-0">
                      <p className="truncate font-medium text-slate-200">{t.title}</p>
                      <p className="text-xs text-slate-500 mt-0.5 font-mono">
                        {t.assignee_type === "agent" ? "Agente IA" : "Humano"} ·{" "}
                        {TASK_PRIORITY_LABELS[t.priority] || t.priority}
                      </p>
                    </div>
                    <span
                      className={`inline-flex items-center gap-2 text-xs font-medium shrink-0 whitespace-nowrap ${indicator.text}`}
                    >
                      <span className={`h-1.5 w-1.5 rounded-full ${indicator.dot}`} />
                      {TASK_STATUS_LABELS[t.status] || t.status}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </Card>

        <div className="space-y-6">
          <Card className="p-5">
            <h2 className="font-display text-sm font-semibold text-slate-100 mb-4">
              Distribución por prioridad
            </h2>
            <div className="space-y-3.5">
              {Object.entries(TASK_PRIORITY_LABELS).map(([key, label]) => {
                const count = stats?.byPriority?.[key] ?? 0;
                const pct = totalTasks > 0 ? Math.round((count / totalTasks) * 100) : 0;
                return (
                  <div key={key} className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-slate-300 font-medium">{label}</span>
                      <span className="font-mono text-slate-400 tabular-nums">
                        {NUMBER_FORMAT.format(count)} ({pct}%)
                      </span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface-overlay">
                      <div
                        className={`h-full rounded-full transition-all duration-300 ${
                          priorityBarColors[key] ?? "bg-accent"
                        }`}
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>

          <Card className="p-5 space-y-3">
            <h2 className="font-display text-sm font-semibold text-slate-100">
              Accesos Enterprise
            </h2>
            <div className="space-y-2">
              <Link
                href="/settings/billing"
                className="flex items-center justify-between rounded-xl border border-line/80 bg-surface-overlay/50 px-3.5 py-2.5 text-xs text-slate-200 transition-colors hover:border-accent-cyan/40 hover:bg-surface-overlay"
              >
                <span className="flex items-center gap-2.5 font-medium">
                  <CreditCard className="h-4 w-4 text-accent-cyan shrink-0" />
                  Plan y facturación Stripe
                </span>
                <ArrowUpRight className="h-3.5 w-3.5 text-slate-400" />
              </Link>
              <Link
                href="/settings/sso"
                className="flex items-center justify-between rounded-xl border border-line/80 bg-surface-overlay/50 px-3.5 py-2.5 text-xs text-slate-200 transition-colors hover:border-accent-cyan/40 hover:bg-surface-overlay"
              >
                <span className="flex items-center gap-2.5 font-medium">
                  <KeyRound className="h-4 w-4 text-accent-cyan shrink-0" />
                  SSO / OIDC corporativo
                </span>
                <ArrowUpRight className="h-3.5 w-3.5 text-slate-400" />
              </Link>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
