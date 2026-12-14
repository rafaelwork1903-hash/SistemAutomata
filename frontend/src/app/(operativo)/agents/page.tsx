"use client";

import { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import { RUN_STATUS_LABELS, type AgentRun } from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import { useRealtimeEvents } from "@/hooks/useRealtimeEvents";
import { Bot, X, RefreshCw, Clock, Terminal, CheckCircle } from "lucide-react";

const STATUS_COLOR: Record<string, string> = {
  queued: "bg-zinc-800 text-zinc-300",
  planning: "bg-blue-900/30 text-blue-400",
  executing: "bg-amber-900/30 text-amber-400",
  waiting_approval: "bg-purple-900/30 text-purple-400",
  succeeded: "bg-green-900/30 text-green-400",
  failed: "bg-red-900/30 text-red-400",
  cancelled: "bg-zinc-700 text-zinc-500",
};

export default function AgentsPage() {
  const { currentOrganization } = useAuth();
  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await api.listAgentRuns({ limit: "50" });
      setRuns(data.items || []);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cargando ejecuciones de agentes");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, currentOrganization?.id]);

  useRealtimeEvents((event) => {
    if (event.type.startsWith("agent.")) {
      load();
    }
  });

  const handleCancel = async (id: string) => {
    try {
      await api.cancelAgentRun(id);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cancelando");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Agentes IA</h1>
          <p className="text-zinc-400 text-sm">Ejecuciones de agentes controladas por Linear</p>
        </div>
        <button
          onClick={load}
          className="flex items-center gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-sm hover:bg-surface-overlay"
        >
          <RefreshCw className="h-4 w-4" /> Actualizar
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
              <th className="p-3">Tarea</th>
              <th className="p-3">Proveedor / Modelo</th>
              <th className="p-3">Estado</th>
              <th className="p-3">Pasos</th>
              <th className="p-3 text-right">Acciones</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {loading ? (
              <tr>
                <td colSpan={5} className="p-4 text-center text-zinc-500">
                  Cargando…
                </td>
              </tr>
            ) : runs.length === 0 ? (
              <tr>
                <td colSpan={5} className="p-4 text-center text-zinc-500">
                  No hay ejecuciones de agentes.
                </td>
              </tr>
            ) : (
              runs.map((r) => (
                <tr key={r.id} className="hover:bg-surface-overlay transition-colors">
                  <td className="p-3">
                    <Link
                      href={`/agents/${r.id}`}
                      className="font-medium text-zinc-200 hover:text-accent underline-offset-4 hover:underline truncate max-w-xs block"
                    >
                      {r.goal || "Agente"}
                    </Link>
                    {r.task_id && (
                      <div className="text-xs text-zinc-500 mt-0.5">
                        Tarea {r.task_id.slice(0, 8)}…
                      </div>
                    )}
                  </td>
                  <td className="p-3 text-xs text-zinc-300">
                    <div>{r.provider}</div>
                    <div className="text-zinc-500">{r.model}</div>
                  </td>
                  <td className="p-3">
                    <span
                      className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                        STATUS_COLOR[r.status] ?? "bg-zinc-800"
                      }`}
                    >
                      {RUN_STATUS_LABELS[r.status] || r.status}
                    </span>
                  </td>
                  <td className="p-3 text-xs text-zinc-300">{r.steps?.length ?? 0}</td>
                  <td className="p-3 text-right">
                    {r.status === "queued" ||
                    r.status === "planning" ||
                    r.status === "executing" ||
                    r.status === "waiting_approval" ? (
                      <button
                        onClick={() => handleCancel(r.id)}
                        className="inline-flex items-center gap-1 text-xs text-red-400 hover:underline"
                      >
                        <X className="h-3 w-3" /> Cancelar
                      </button>
                    ) : (
                      <span className="text-xs text-zinc-500">—</span>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <div className="mt-6">
        <Card className="p-4">
          <h2 className="text-sm font-semibold text-zinc-200 mb-3 flex items-center gap-2">
            <Terminal className="h-4 w-4" /> Cómo funcionan los agentes
          </h2>
          <ul className="space-y-2 text-sm text-zinc-300">
            <li className="flex items-start gap-2">
              <CheckCircle className="h-4 w-4 text-green-400 mt-0.5 shrink-0" />
              Los agentes solo ejecutan tareas autorizadas (etiqueta en Linear).
            </li>
            <li className="flex items-start gap-2">
              <Clock className="h-4 w-4 text-zinc-400 mt-0.5 shrink-0" />
              Las acciones críticas pausan para aprobación humana (HITL).
            </li>
            <li className="flex items-start gap-2">
              <Bot className="h-4 w-4 text-blue-400 mt-0.5 shrink-0" />
              Cada paso queda registrado para auditoría.
            </li>
          </ul>
        </Card>
      </div>
    </div>
  );
}
