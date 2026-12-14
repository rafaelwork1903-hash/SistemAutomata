"use client";

import { useState, useEffect, useCallback } from "react";
import { useParams, useRouter } from "next/navigation";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import type { Workflow, WorkflowRun, WorkflowRunStep } from "@/lib/types";
import { Play, RefreshCw, Trash2, FileText, Save, List } from "lucide-react";

export default function WorkflowDetailPage() {
  const { id } = useParams();
  const router = useRouter();
  const workflowId = typeof id === "string" ? id : id?.[0] ?? "";
  const [workflow, setWorkflow] = useState<Workflow | null>(null);
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [selectedRun, setSelectedRun] = useState<WorkflowRun | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [nodeEditId, setNodeEditId] = useState<string | null>(null);
  const [nodeLabel, setNodeLabel] = useState("");
  const [nodeConfig, setNodeConfig] = useState("");
  const [saveLoading, setSaveLoading] = useState(false);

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

  const loadSelectedRun = useCallback(async (runId: string) => {
    setError("");
    try {
      const run = await api.getWorkflowRun(runId);
      setSelectedRun(run);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cargando ejecución");
    }
  }, []);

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

  const handleStartEditNode = (node: Workflow["definition"]["nodes"][number]) => {
    setError("");
    setNodeEditId(node.id);
    setNodeLabel(node.label || "");
    setNodeConfig(JSON.stringify(node.config ?? {}, null, 2));
  };

  const handleSaveNodeProps = async () => {
    if (!workflow || !nodeEditId) return;
    setError("");
    let config: Record<string, unknown> = {};
    try {
      const parsed: unknown = nodeConfig.trim() === "" ? {} : JSON.parse(nodeConfig);
      if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
        setError("El config debe ser un objeto JSON válido (ej. {\"key\": \"value\"})");
        return;
      }
      config = parsed as Record<string, unknown>;
    } catch {
      setError("El config debe ser un JSON de objeto válido");
      return;
    }
    setSaveLoading(true);
    try {
      const definition = {
        ...workflow.definition,
        nodes: workflow.definition.nodes.map((n) =>
          n.id === nodeEditId ? { ...n, label: nodeLabel, config } : n,
        ),
      };
      await api.updateWorkflow(workflowId, { definition });
      setNodeEditId(null);
      setNodeLabel("");
      setNodeConfig("");
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error guardando propiedades del nodo");
    } finally {
      setSaveLoading(false);
    }
  };

  if (loading) {
    return <div className="flex h-64 items-center justify-center text-zinc-500">Cargando…</div>;
  }
  if (!workflow) {
    return <div className="p-4 text-red-400 text-sm">{error || "Flujo no encontrado"}</div>;
  }

  const selectedRunSteps: WorkflowRunStep[] = selectedRun?.steps ?? [];

  const statusColor: Record<string, string> = {
    succeeded: "bg-green-900/30 text-green-400",
    failed: "bg-red-900/30 text-red-400",
    running: "bg-amber-900/30 text-amber-400",
    pending: "bg-zinc-800 text-zinc-300",
    cancelled: "bg-zinc-700 text-zinc-500",
  };

  const nodeForEdit = workflow.definition.nodes.find((n) => n.id === nodeEditId);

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

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Izquierda: definición y editor de propiedades */}
        <div className="lg:col-span-7 space-y-6">
          <Card className="p-5">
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

            {workflow.definition.nodes?.length > 0 && (
              <div className="mt-5 space-y-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                  Nodos del flujo
                </h3>
                <div className="space-y-2">
                  {workflow.definition.nodes.map((node) => (
                    <div
                      key={node.id}
                      className={`flex items-center justify-between rounded-lg border px-3 py-2 text-xs ${
                        nodeEditId === node.id
                          ? "border-accent bg-accent/10"
                          : "border-line/50 bg-zinc-900/30"
                      }`}
                    >
                      <div className="min-w-0">
                        <div className="font-medium text-zinc-200 truncate">
                          {node.label || node.id}
                        </div>
                        <div className="text-[11px] text-zinc-500">
                          {node.type} • {node.id}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => handleStartEditNode(node)}
                        className="shrink-0 text-xs text-blue-400 hover:underline ml-3"
                      >
                        Editar
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {nodeEditId && nodeForEdit && (
              <div className="mt-6 border border-line/50 bg-zinc-900/30 rounded-lg p-4 space-y-4">
                <h3 className="text-xs font-semibold text-zinc-200 uppercase tracking-wider">
                  Editar nodo: {nodeForEdit.label}
                </h3>
                <div className="space-y-3">
                  <div className="space-y-1.5">
                    <label className="label">Label</label>
                    <input
                      value={nodeLabel}
                      onChange={(e) => setNodeLabel(e.target.value)}
                      className="input"
                      placeholder="Etiqueta del nodo"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <label className="label">Config (JSON objeto)</label>
                    <textarea
                      value={nodeConfig}
                      onChange={(e) => setNodeConfig(e.target.value)}
                      className="input h-32 font-mono text-xs text-zinc-300 bg-zinc-900/50"
                      spellCheck={false}
                    />
                    <p className="text-[10px] text-zinc-500">
                      El config debe ser un objeto JSON válido
                    </p>
                  </div>
                  <div className="flex justify-end gap-2">
                    <button
                      onClick={() => setNodeEditId(null)}
                      className="px-3 py-1.5 text-sm text-zinc-400 hover:text-zinc-200"
                    >
                      Cancelar
                    </button>
                    <button
                      onClick={handleSaveNodeProps}
                      disabled={saveLoading}
                      className="flex items-center justify-center gap-2 rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
                    >
                      <Save className="h-4 w-4" />
                      {saveLoading ? "Guardando…" : "Guardar propiedades"}
                    </button>
                  </div>
                </div>
              </div>
            )}
          </Card>
        </div>

        {/* Derecha: ejecuciones recientes + detalle de run seleccionado */}
        <div className="lg:col-span-5 space-y-6">
          <Card className="p-5">
            <h2 className="text-sm font-semibold text-zinc-200 mb-3 flex items-center gap-2">
              <FileText className="h-4 w-4" /> Ejecuciones recientes
            </h2>
            <div className="space-y-3 mt-2">
              {runs.length === 0 ? (
                <p className="text-sm text-zinc-500">Sin ejecuciones.</p>
              ) : (
                runs.slice(0, 10).map((r) => (
                  <button
                    key={r.id}
                    onClick={() => loadSelectedRun(r.id)}
                    className={`w-full flex items-center justify-between p-2 rounded-lg border text-left hover:bg-zinc-800/50 transition-colors ${
                      selectedRun?.id === r.id
                        ? "border-accent bg-accent/10"
                        : "border-line/50 bg-zinc-900/30"
                    }`}
                  >
                    <div>
                      <div className="text-sm text-zinc-200 truncate">
                        Run {r.id.slice(0, 8)}
                      </div>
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
                  </button>
                ))
              )}
            </div>
          </Card>

          {selectedRun && (
            <Card className="p-5 space-y-4">
              <div className="flex items-center justify-between mb-2">
                <h2 className="text-sm font-semibold text-zinc-200 flex items-center gap-2">
                  <List className="h-4 w-4" /> Pasos de la ejecución
                </h2>
                <button
                  onClick={() => setSelectedRun(null)}
                  className="text-xs text-zinc-400 hover:text-zinc-200"
                >
                  Cerrar
                </button>
              </div>
              <div>
                <div className="text-xs text-zinc-500 mb-2">
                  Estado:{ " "}
                  <span
                    className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                      statusColor[selectedRun.status] ?? "bg-zinc-800"
                    }`}
                  >
                    {selectedRun.status}
                  </span>
                  {selectedRun.error && (
                    <span className="ml-2 text-xs text-red-400">{selectedRun.error}</span>
                  )}
                </div>
                {selectedRunSteps.length === 0 ? (
                  <p className="text-sm text-zinc-500">Sin pasos registrados.</p>
                ) : (
                  <div className="space-y-2">
                    {selectedRunSteps.map((s) => (
                      <div
                        key={s.id}
                        className="p-2 rounded-lg border border-line/50 bg-zinc-900/30"
                      >
                        <div className="flex items-center justify-between text-xs mb-1">
                          <span className="font-medium text-zinc-200">{s.node_type}</span>
                          <span className="text-zinc-500">Paso {s.seq}</span>
                        </div>
                        <div className="text-[10px] text-zinc-500 mb-1">
                          {s.status}
                        </div>
                        {s.input && Object.keys(s.input).length > 0 && (
                          <div className="text-[10px] text-zinc-400 mb-1">
                            Entrada: {JSON.stringify(s.input).slice(0, 120)}
                          </div>
                        )}
                        {s.output && Object.keys(s.output).length > 0 && (
                          <div className="text-[10px] text-zinc-400 mb-1">
                            Salida: {JSON.stringify(s.output).slice(0, 120)}
                          </div>
                        )}
                        {s.error && (
                          <div className="text-[10px] text-red-400">Error: {s.error}</div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
                {selectedRun.output && typeof selectedRun.output === "object" && "summary" in selectedRun.output && (
                  <div className="mt-3 p-3 rounded-lg border border-line/50 bg-zinc-900/50 text-xs text-zinc-300">
                    <span className="text-[10px] uppercase tracking-wider text-zinc-500 block mb-1">
                      Resumen
                    </span>
                    {String((selectedRun.output as { summary?: string }).summary)}
                  </div>
                )}
              </div>
            </Card>
          )}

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
    </div>
  );
}
