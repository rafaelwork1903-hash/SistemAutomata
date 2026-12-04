"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import {
  TASK_STATUS_LABELS,
  TASK_PRIORITY_LABELS,
  type Task,
} from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import { TrendingUp, CheckCircle, AlertTriangle, Clock, FileText } from "lucide-react";

interface DashboardStats {
  total: number;
  byStatus: Record<string, number>;
  byPriority: Record<string, number>;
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
    return <div className="flex h-64 items-center justify-center text-zinc-500">Cargando…</div>;
  }
  if (error) return <div className="p-4 text-red-400 text-sm">{error}</div>;

  const statRows = [
    { label: "Tareas totales", value: stats?.total ?? 0, icon: TrendingUp, color: "text-blue-400" },
    { label: "Pendientes", value: stats?.byStatus?.todo ?? 0, icon: Clock, color: "text-zinc-400" },
    { label: "En progreso", value: stats?.byStatus?.in_progress ?? 0, icon: AlertTriangle, color: "text-amber-400" },
    { label: "Completadas", value: stats?.byStatus?.done ?? 0, icon: CheckCircle, color: "text-green-400" },
  ];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-zinc-100">Panel operativo</h1>
        <p className="text-zinc-400 text-sm">Estado de tareas y ejecuciones recientes</p>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {statRows.map((s) => (
          <Card key={s.label} className="p-4">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-xs text-zinc-400 uppercase tracking-wider">{s.label}</p>
                <p className="text-2xl font-bold text-zinc-100">{s.value}</p>
              </div>
              <s.icon className={`h-6 w-6 ${s.color}`} />
            </div>
          </Card>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card className="p-4">
          <h2 className="text-sm font-semibold text-zinc-200 mb-3 flex items-center gap-2">
            <FileText className="h-4 w-4" /> Tareas recientes
          </h2>
          {recent.length === 0 ? (
            <p className="text-sm text-zinc-500">No hay tareas recientes.</p>
          ) : (
            <ul className="space-y-2">
              {recent.slice(0, 8).map((t) => (
                <li key={t.id} className="flex items-center justify-between text-sm">
                  <span className="truncate mr-2">{t.title}</span>
                  <span
                    className={`text-xs font-medium px-2 py-0.5 rounded-full shrink-0 ${
                      t.status === "done"
                        ? "bg-green-900/30 text-green-400"
                        : t.status === "in_progress"
                          ? "bg-amber-900/30 text-amber-400"
                          : t.status === "blocked"
                            ? "bg-red-900/30 text-red-400"
                            : "bg-zinc-800 text-zinc-400"
                    }`}
                  >
                    {TASK_STATUS_LABELS[t.status] || t.status}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card className="p-4">
          <h2 className="text-sm font-semibold text-zinc-200 mb-3">Prioridades</h2>
          <div className="space-y-2">
            {Object.entries(TASK_PRIORITY_LABELS).map(([key, label]) => {
              const count = stats?.byPriority?.[key] ?? 0;
              return (
                <div key={key} className="flex items-center justify-between text-sm">
                  <span className="text-zinc-300">{label}</span>
                  <span className="text-zinc-400 font-medium">{count}</span>
                </div>
              );
            })}
          </div>
        </Card>
      </div>
    </div>
  );
}
