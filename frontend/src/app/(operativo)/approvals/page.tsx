"use client";

import { useState, useEffect, useCallback } from "react";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import type { Approval } from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import { useRealtimeEvents } from "@/hooks/useRealtimeEvents";
import { Check, X, AlertTriangle, User, RefreshCw } from "lucide-react";

const STATUS_BADGE: Record<string, string> = {
  pending: "bg-zinc-800 text-zinc-300",
  approved: "bg-green-900/30 text-green-400",
  rejected: "bg-red-900/30 text-red-400",
  expired: "bg-purple-900/30 text-purple-400",
  cancelled: "bg-zinc-700 text-zinc-500",
};

export default function ApprovalsPage() {
  const { currentOrganization } = useAuth();
  const [items, setItems] = useState<Approval[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [deciding, setDeciding] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await api.listApprovals({ status: "pending", limit: "50" });
      setItems(data.items || []);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cargando aprobaciones");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, currentOrganization?.id]);

  useRealtimeEvents((event) => {
    if (event.type.startsWith("approval.")) {
      load();
    }
  });

  const handleDecide = async (id: string, approve: boolean, note: string) => {
    setDeciding(id);
    try {
      await api.decideApproval(id, approve, note);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error registrando decisión");
    } finally {
      setDeciding(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Aprobaciones (HITL)</h1>
          <p className="text-zinc-400 text-sm">Decisiones pendientes de agentes IA</p>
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
              <th className="p-3">Solicitud</th>
              <th className="p-3">Estado</th>
              <th className="p-3">Solicitado por</th>
              <th className="p-3 text-right">Decisión</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {loading ? (
              <tr>
                <td colSpan={4} className="p-4 text-center text-zinc-500">
                  Cargando…
                </td>
              </tr>
            ) : items.length === 0 ? (
              <tr>
                <td colSpan={4} className="p-4 text-center text-zinc-500">
                  No hay aprobaciones pendientes.
                </td>
              </tr>
            ) : (
              items.map((a) => (
                <tr key={a.id} className="hover:bg-surface-overlay transition-colors">
                  <td className="p-3">
                    <div className="font-medium text-zinc-200">{a.title}</div>
                    {a.description && (
                      <div className="text-xs text-zinc-500 mt-0.5">{a.description}</div>
                    )}
                  </td>
                  <td className="p-3">
                    <span
                      className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                        STATUS_BADGE[a.status] ?? "bg-zinc-800"
                      }`}
                    >
                      {a.status}
                    </span>
                  </td>
                  <td className="p-3">
                    <div className="flex items-center gap-2 text-xs">
                      <User className="h-3 w-3 text-zinc-500" />
                      <span className="text-zinc-300">
                        {a.requested_by?.slice(0, 8) ?? "—"}
                      </span>
                    </div>
                  </td>
                  <td className="p-3 text-right">
                    {a.status === "pending" && !deciding ? (
                      <div className="inline-flex gap-1">
                        <button
                          onClick={() => handleDecide(a.id, true, "")}
                          className="px-2 py-1 text-xs rounded bg-green-900/30 text-green-400 hover:bg-green-900/50"
                          title="Aprobar"
                        >
                          <Check className="h-3.5 w-3.5" />
                        </button>
                        <button
                          onClick={() => {
                            const n = window.prompt("Motivo del rechazo:");
                            if (n !== null) handleDecide(a.id, false, n);
                          }}
                          className="px-2 py-1 text-xs rounded bg-red-900/30 text-red-400 hover:bg-red-900/50"
                          title="Rechazar"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    ) : deciding === a.id ? (
                      <span className="text-xs text-zinc-500">Decidiendo…</span>
                    ) : (
                      <span className="text-xs text-zinc-500">
                        {a.decided_at ? "Decidido" : "—"}
                      </span>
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
            <AlertTriangle className="h-4 w-4 text-amber-400" /> Human-in-the-Loop
          </h2>
          <p className="text-sm text-zinc-300 mt-1">
            Los agentes solo pueden ejecutar acciones críticas tras tu aprobación explícita.
            Aprueba o rechaza desde esta bandeja; el agente reanuda automáticamente tras tu decisión.
          </p>
        </Card>
      </div>
    </div>
  );
}
