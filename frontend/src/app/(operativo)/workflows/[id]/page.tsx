"use client";

import { useState, useEffect, useCallback } from "react";
import { useParams, useRouter } from "next/navigation";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import type { Workflow, WorkflowRun } from "@/lib/types";
import { Play, RefreshCw, Trash2, FileText } from "lucide-react";

export default function WorkflowDetailPage() {
  const { id } = useParams();
  const router = useRouter();
  const workflowId = typeof id === "string" ? id : id?.[0] ?? "";
  const [workflow, setWorkflow] = useState<Workflow | null>(null);
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    if (!workflowId) return;
    setLoading(true);
    setError("");
    try {
      const [wf, runData] = await Promise.all([
        api.getWorkflow(workflowId),
        api.listWorkflowRuns(workflowId),
      ]);
      setWorkflow(wf);
      setRuns(runData.items || []);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cargando flujo");
    } finally {
      setLoading(false);
    }
  }, [workflowId]);

  useEffect(() => {
    load();
  }, [load]);

  const handleRun = async () => {
    try {
      await api.startWorkflowRun(workflowId);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error ejecutando flujo");
    }
  };

  const handleDelete = async () => {
    if (!confirm("¿Eliminar este flujo?")) return;
    try {
      await api.deleteWorkflow(workflowId);
      router.push("/workflows");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error eliminando");
    }
  };

  if (loading) {
    return <div className="flex h-64 items-center justify-center text-zinc-500">Cargando…</div>;
  }
  if (!workflow) {
    return <div className="p-4 text-red-400 text-sm">{error || "Flujo no encontrado"}</div>;
  }

  const statusColor: Record<string, string> = {
    succeeded: "bg-green-900/30 text-green-400",
    failed: "bg-red-900/30 text-red-400",
    running: "bg-amber-900/30 text-amber-400",
    pending: "bg-zinc-800 text-zinc-300",
    cancelled: "bg-zinc-700 text-zinc-500",
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">{workflow.name}</h1>
          <p className="text-zinc-400 text-sm">
            {workflow.description ?? "Sin descripción"} • v{workflow.version}
          </p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={handleRun}
            disabled={!workflow.is_active}
            className="flex items-center gap-2 rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
          >
            <Play className="h-4 w-4" /> Ejecutar flujo
          </button>
          <button
            onClick={handleDelete}
            className="flex items-center gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-sm text-red-400 hover:bg-red-500/10"
          >
            <Trash2 className="h-4 w-4" /> Eliminar
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <Card className="lg:col-span-2 p-5">
          <h2 className="text-sm font-semibold text-zinc-200 mb-3">Definición (DAG)</h2>
          <div className="overflow-x-auto">
            <pre className="text-xs text-zinc-400 bg-zinc-900/50 p-3 rounded-lg">
              {JSON.stringify(workflow.definition, null, 2)}
            </pre>
          </div>
          <div className="mt-3 flex gap-2">
            <span className="text-[10px] px-2 py-0.5 rounded bg-blue-900/30 text-blue-400 border border-blue-900/50">
              {workflow.trigger_type}
            </span>
            <span className="text-[10px] px-2 py-0.5 rounded bg-zinc-800 text-zinc-500">
              Nodos: {workflow.definition.nodes?.length ?? 0}
            </span>
            <span className="text-[10px] px-2 py-0.5 rounded bg-zinc-800 text-zinc-500">
              Aristas: {workflow.definition.edges?.length ?? 0}
            </span>
          </div>
        </Card>

        <Card className="p-5">
          <h2 className="text-sm font-semibold text-zinc-200 mb-3 flex items-center gap-2">
            <FileText className="h-4 w-4" /> Ejecuciones recientes
          </h2>
          <div className="space-y-3 mt-2">
            {runs.length === 0 ? (
              <p className="text-sm text-zinc-500">Sin ejecuciones.</p>
            ) : (
              runs.slice(0, 10).map((r) => (
                <div
                  key={r.id}
                  className="flex items-center justify-between p-2 rounded-lg border border-line/50 bg-zinc-900/30"
                >
                  <div>
                    <div className="text-sm text-zinc-200 truncate">Run {r.id.slice(0, 8)}</div>
                    <div className="text-xs text-zinc-500">
                      {new Date(r.created_at).toLocaleString()}
                    </div>
                  </div>
                  <span
                    className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                      statusColor[r.status] ?? "bg-zinc-800"
                    }`}
                  >
                    {r.status}
                  </span>
                </div>
              ))
            )}
          </div>
        </Card>

        <Card className="p-5">
          <h2 className="text-sm font-semibold text-zinc-200 mb-3">Acciones</h2>
          <div className="space-y-2">
            <button
              onClick={handleRun}
              disabled={!workflow.is_active}
              className="w-full flex items-center justify-center gap-2 rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
            >
              <Play className="h-4 w-4" /> Ejecutar ahora
            </button>
            <button
              onClick={load}
              className="w-full flex items-center justify-center gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-sm text-zinc-300 hover:bg-surface-overlay"
            >
              <RefreshCw className="h-4 w-4" /> Actualizar
            </button>
          </div>
        </Card>
      </div>
    </div>
  );
}
