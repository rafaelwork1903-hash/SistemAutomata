"use client";

import { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import type { Workflow, WorkflowTemplate } from "@/lib/types";
import {
  ReactFlow,
  ReactFlowProvider,
  Controls,
  Background,
  MiniMap,
  addEdge,
  useNodesState,
  useEdgesState,
  MarkerType,
  type Connection,
  type Node,
  type Edge,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  Plus,
  Play,
  Link2,
  LayoutList,
  Clock,
  Bot,
  AlertTriangle,
  PlusCircle,
  Edit,
  Save,
  Store,
  type LucideIcon,
} from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";

interface FlowNodeData extends Record<string, unknown> {
  label: string;
  nodeType: string;
  config: Record<string, unknown>;
}

const NODE_TYPES: Record<string, { label: string; icon: LucideIcon; color: string; hex: string }> = {
  manual_trigger: { label: "Disparador manual", icon: Play, color: "bg-blue-500", hex: "#3b82f6" },
  webhook_trigger: { label: "Webhook", icon: Link2, color: "bg-purple-500", hex: "#a855f7" },
  schedule_trigger: { label: "Programado", icon: Clock, color: "bg-indigo-500", hex: "#6366f1" },
  condition: { label: "Condición", icon: AlertTriangle, color: "bg-amber-500", hex: "#f59e0b" },
  delay: { label: "Espera", icon: Clock, color: "bg-zinc-500", hex: "#71717a" },
  transform: { label: "Transformar", icon: LayoutList, color: "bg-zinc-600", hex: "#52525b" },
  http_request: { label: "Petición HTTP", icon: Link2, color: "bg-blue-600", hex: "#2563eb" },
  linear_action: { label: "Acción Linear", icon: Bot, color: "bg-blue-700", hex: "#1d4ed8" },
  github_action: { label: "Acción GitHub", icon: Bot, color: "bg-zinc-800", hex: "#27272a" },
  slack_message: { label: "Mensaje Slack", icon: Bot, color: "bg-purple-600", hex: "#9333ea" },
  mcp_call: { label: "Llamada MCP", icon: Bot, color: "bg-indigo-600", hex: "#4f46e5" },
  create_task: { label: "Crear tarea", icon: PlusCircle, color: "bg-green-500", hex: "#22c55e" },
  update_task: { label: "Actualizar tarea", icon: Edit, color: "bg-green-600", hex: "#16a34a" },
  notify_user: { label: "Notificar usuario", icon: Bot, color: "bg-cyan-500", hex: "#06b6d4" },
  agent_task: { label: "Agente IA", icon: Bot, color: "bg-green-700", hex: "#15803d" },
};

function WorkflowsContent() {
  const { currentOrganization } = useAuth();
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [templates, setTemplates] = useState<WorkflowTemplate[]>([]);
  const [loading, setLoading] = useState(true);
  const [openTemplate, setOpenTemplate] = useState(false);
  const [workflowName, setWorkflowName] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const [nodes, setNodes, onNodesChange] = useNodesState<Node<FlowNodeData>>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);

  const onConnect = useCallback(
    (params: Connection) =>
      setEdges((eds) =>
        addEdge(
          {
            ...params,
            type: "smoothstep",
            animated: true,
            markerEnd: { type: MarkerType.ArrowClosed },
          },
          eds,
        ),
      ),
    [setEdges],
  );

  const loadWorkflows = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [wfs, tmpls] = await Promise.all([api.listWorkflows(), api.listTemplates()]);
      setWorkflows(wfs || []);
      setTemplates(tmpls || []);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cargando flujos");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadWorkflows();
  }, [loadWorkflows, currentOrganization?.id]);

  const handleAddNode = (nodeType: string) => {
    const info = NODE_TYPES[nodeType];
    const offset = nodes.length * 36;
    const newNode: Node<FlowNodeData> = {
      id: `${nodeType}-${Date.now()}`,
      type: "default",
      position: { x: 120 + offset, y: 80 + offset },
      data: {
        label: info?.label || nodeType,
        nodeType,
        config: {},
      },
    };
    setNodes((nds) => [...nds, newNode]);
  };

  const handleCreateFromTemplate = async (key: string) => {
    setError("");
    try {
      await api.createFromTemplate(key);
      setOpenTemplate(false);
      await loadWorkflows();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error creando desde plantilla");
    }
  };

  const handleSave = async () => {
    if (nodes.length === 0) return;
    setSaving(true);
    setError("");
    try {
      // Map React Flow state to backend WorkflowDefinition schema
      const definition = {
        nodes: nodes.map((n) => ({
          id: n.id,
          type: n.data.nodeType || "transform",
          label: n.data.label || n.id,
          config: n.data.config || {},
          position: { x: n.position.x, y: n.position.y },
        })),
        edges: edges.map((e) => ({
          source: e.source,
          target: e.target,
          branch: typeof e.label === "string" ? e.label : null,
        })),
      };
      await api.createWorkflow({
        name: workflowName.trim() || "Flujo nuevo",
        definition,
        trigger_type: "manual",
      });
      setWorkflowName("");
      setNodes([]);
      setEdges([]);
      await loadWorkflows();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error guardando flujo");
    } finally {
      setSaving(false);
    }
  };

  const handleRun = async (id: string) => {
    setError("");
    try {
      await api.startWorkflowRun(id);
      await loadWorkflows();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error ejecutando flujo");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Constructor de flujos</h1>
          <p className="text-zinc-400 text-sm">Editor visual de flujos DAG (React Flow)</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={workflowName}
            onChange={(e) => setWorkflowName(e.target.value)}
            placeholder="Nombre del flujo…"
            className="input w-48"
          />
          <Link
            href="/workflows/marketplace"
            className="flex items-center gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-sm font-medium text-slate-200 hover:border-accent-cyan/50 hover:bg-surface-overlay transition-colors"
          >
            <Store className="h-4 w-4 text-accent-cyan" /> Marketplace
          </Link>
          <button
            onClick={() => setOpenTemplate(true)}
            className="flex items-center gap-2 rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white hover:bg-accent-hover"
          >
            <Plus className="h-4 w-4" /> Desde plantilla
          </button>
          <button
            onClick={handleSave}
            disabled={nodes.length === 0 || saving}
            className="flex items-center gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-sm hover:bg-surface-overlay disabled:opacity-50"
          >
            <Save className="h-4 w-4" /> {saving ? "Guardando…" : "Guardar flujo"}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200">
          {error}
        </div>
      )}

      <div className="flex flex-col lg:flex-row gap-6">
        {/* Izquierda: panel de nodos */}
        <div className="w-full lg:w-72 shrink-0">
          <Card className="p-4">
            <h2 className="text-sm font-semibold text-zinc-200 mb-3">Nodos disponibles</h2>
            <div className="space-y-1.5">
              {Object.entries(NODE_TYPES).map(([type, info]) => (
                <button
                  key={type}
                  onClick={() => handleAddNode(type)}
                  className="w-full flex items-center gap-3 rounded-lg px-3 py-2 text-sm text-zinc-200 hover:bg-surface-overlay border border-transparent hover:border-zinc-700 transition-colors text-left"
                >
                  <div className={`w-6 h-6 rounded-full flex items-center justify-center shrink-0 ${info.color}`}>
                    <info.icon className="h-3 w-3 text-white" />
                  </div>
                  <span>{info.label}</span>
                </button>
              ))}
            </div>
          </Card>
        </div>

        {/* Centro: canvas */}
        <div className="flex-1 h-[600px] relative rounded-xl border border-line overflow-hidden bg-surface-raised">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onConnect={onConnect}
            fitView
          >
            <Controls position="top-right" />
            <Background gap={12} size={1} />
            <MiniMap
              position="bottom-right"
              nodeColor={(n) => {
                const nt = (n.data as FlowNodeData | undefined)?.nodeType ?? "";
                return NODE_TYPES[nt]?.hex || "#334155";
              }}
            />
          </ReactFlow>
          {nodes.length === 0 && (
            <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
              <p className="text-zinc-500 text-sm">
                Añade nodos desde el panel izquierdo y conéctalos para crear tu DAG
              </p>
            </div>
          )}
        </div>
      </div>

      {/* Listado de flujos existentes */}
      <div className="mt-6">
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-sm font-semibold text-zinc-200">Flujos guardados</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse border border-line">
            <thead>
              <tr className="bg-surface border-b border-line text-xs text-zinc-400 uppercase">
                <th className="p-3">Nombre</th>
                <th className="p-3">Disparador</th>
                <th className="p-3 text-right">Ejecutar</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {loading ? (
                <tr>
                  <td colSpan={3} className="p-4 text-center text-zinc-500">
                    Cargando…
                  </td>
                </tr>
              ) : workflows.length === 0 ? (
                <tr>
                  <td colSpan={3} className="p-4 text-center text-zinc-500">
                    Sin flujos guardados.
                  </td>
                </tr>
              ) : (
                workflows.map((w) => (
                  <tr key={w.id} className="hover:bg-surface-overlay transition-colors">
                    <td className="p-3">
                      <Link
                        href={`/workflows/${w.id}`}
                        className="font-medium text-zinc-200 hover:text-accent underline-offset-4 hover:underline"
                      >
                        {w.name}
                      </Link>
                      {w.description && (
                        <div className="text-xs text-zinc-500">{w.description}</div>
                      )}
                    </td>
                    <td className="p-3 text-xs text-zinc-400">{w.trigger_type}</td>
                    <td className="p-3 text-right">
                      <button
                        onClick={() => handleRun(w.id)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 text-xs rounded bg-green-900/30 text-green-400 hover:bg-green-900/50"
                      >
                        <Play className="h-3 w-3" /> Ejecutar
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Modal plantillas */}
      {openTemplate && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          style={{ background: "rgba(0,0,0,0.6)" }}
        >
          <Card className="p-6 w-full max-w-md">
            <h2 className="text-sm font-semibold text-zinc-200 mb-4">Plantillas disponibles</h2>
            <div className="space-y-3">
              {templates.map((t) => (
                <div key={t.key} className="flex items-center justify-between gap-3">
                  <div>
                    <div className="font-medium text-zinc-200">{t.name}</div>
                    <div className="text-xs text-zinc-500">{t.description}</div>
                  </div>
                  <button
                    onClick={() => handleCreateFromTemplate(t.key)}
                    className="text-xs text-blue-400 hover:underline px-2 py-1 shrink-0"
                  >
                    Usar
                  </button>
                </div>
              ))}
            </div>
            <button
              onClick={() => setOpenTemplate(false)}
              className="mt-4 text-xs text-zinc-400 hover:text-zinc-200"
            >
              Cancelar
            </button>
          </Card>
        </div>
      )}
    </div>
  );
}

export default function WorkflowsPage() {
  return (
    <ReactFlowProvider>
      <WorkflowsContent />
    </ReactFlowProvider>
  );
}
