"use client";

import * as React from "react";
import { useState, useEffect, useCallback } from "react";
import { useParams, useRouter } from "next/navigation";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import { RUN_STATUS_LABELS, type AgentRun, type AgentRunStep } from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import { useRealtimeEvents } from "@/hooks/useRealtimeEvents";
import { Bot, X, RefreshCw, Clock, Terminal, CheckCircle, Play } from "lucide-react";

const STATUS_COLOR: Record<string, string> = {
  queued: "bg-zinc-800 text-zinc-300",
  planning: "bg-blue-900/30 text-blue-400",
  executing: "bg-amber-900/30 text-amber-400",
  waiting_approval: "bg-purple-900/30 text-purple-400",
  succeeded: "bg-green-900/30 text-green-400",
  failed: "bg-red-900/30 text-red-400",
  cancelled: "bg-zinc-700 text-zinc-500",
};

const KIND_ICON: Record<string, { icon: React.ComponentType<{ className?: string }>; color: string }> = {
  thought: { icon: Terminal, color: "text-blue-400" },
  action: { icon: Play, color: "text-amber-400" },
  observation: { icon: Clock, color: "text-zinc-400" },
  tool_call: { icon: Bot, color: "text-green-400" },
  output: { icon: CheckCircle, color: "text-green-400" },
};

export default function AgentRunDetailPage() {
  const { id } = useParams();
  const router = useRouter();
  const runId = typeof id === "string" ? id : id?.[0] ?? "";
  const { currentOrganization } = useAuth();
  const [run, setRun] = useState<AgentRun | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [cancelLoading, setCancelLoading] = useState(false);

  const load = useCallback(async () => {
    if (!runId) return;
    setLoading(true);
    setError("");
    try {
      const data = await api.getAgentRun(runId);
      setRun(data);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cargando ejecución de agente");
    } finally {
      setLoading(false);
    }
  }, [runId]);

  useEffect(() => {
    load();
  }, [load, currentOrganization?.id]);

  useRealtimeEvents((event) => {
    if (event.type.startsWith("agent.") || event.type.startsWith("task.")) {
      load();
    }
  });

  const handleCancel = async () => {
    if (!run) return;
    setCancelLoading(true);
    try {
      await api.cancelAgentRun(run.id);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cancelando ejecución");
    } finally {
      setCancelLoading(false);
    }
  };

  const canCancel = Boolean(
    run &&
      (run.status === "queued" ||
        run.status === "planning" ||
        run.status === "executing" ||
        run.status === "waiting_approval"),
  );

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center text-zinc-500">
        Cargando ejecución…
      </div>
    );
  }
  if (!run) {
    return <div className="p-4 text-red-400 text-sm">{error || "Ejecución no encontrada"}</div>;
  }

  const steps = [...run.steps].sort((a, b) => a.seq - b.seq);
  const output = run.output as { summary?: string } | null;
  const tokenUsage = run.token_usage as Record<string, number> | null;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <LinkBack onClick={() => router.push("/agents")} />
          <h1 className="text-xl font-bold text-zinc-100 mb-1">{run.goal || "Ejecución de agente"}</h1>
          <p className="text-zinc-400 text-sm">
            {run.task_id ? `Tarea ${run.task_id.slice(0, 8)}…` : "Sin tarea vinculada"} •
            {run.provider} / {run.model}
          </p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={load}
            disabled={loading}
            className="flex items-center gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-sm hover:bg-surface-overlay disabled:opacity-50"
          >
            <RefreshCw className="h-4 w-4" /> Actualizar
          </button>
          {canCancel && (
            <button
              onClick={handleCancel}
              disabled={cancelLoading}
              className="flex items-center gap-2 rounded-lg border border-red-500/30 bg-red-900/20 px-3 py-2 text-sm text-red-400 hover:bg-red-900/40 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <X className="h-4 w-4" /> Cancelar
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200">
          {error}
        </div>
      )}

      {/* Metadatos */}
      <Card className="p-5">
        <h2 className="text-sm font-semibold text-zinc-200 mb-4 flex items-center gap-2">
          <Terminal className="h-4 w-4" /> Metadatos de la corrida
        </h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <MetaRow
            label="Estado"
            value={RUN_STATUS_LABELS[run.status] || run.status}
            color={STATUS_COLOR[run.status] ?? "bg-zinc-800"}
          />
          <MetaRow label="Proveedor" value={run.provider} />
          <MetaRow label="Modelo" value={run.model} />
          <MetaRow
            label="Tokens"
            value={
              tokenUsage
                ? `${tokenUsage.input_tokens ?? tokenUsage.prompt_tokens ?? 0} in + ${tokenUsage.output_tokens ?? tokenUsage.completion_tokens ?? 0} out`
                : "—"
            }
          />
          {run.linear_issue_id && (
            <MetaRow label="Linear" value={run.linear_issue_id} color="bg-blue-900/30 text-blue-400" />
          )}
          {run.started_at && (
            <MetaRow label="Iniciada" value={new Date(run.started_at).toLocaleString()} />
          )}
          {run.finished_at && (
            <MetaRow label="Finalizada" value={new Date(run.finished_at).toLocaleString()} />
          )}
          {run.error && (
            <MetaRow label="Error" value={run.error} color="bg-red-900/30 text-red-400" />
          )}
        </div>
      </Card>

      {/* Output */}
      {output?.summary && (
        <Card className="p-5">
          <h2 className="text-sm font-semibold text-zinc-200 mb-3 flex items-center gap-2">
            <CheckCircle className="h-4 w-4 text-green-400" /> Resultado
          </h2>
          <div className="bg-zinc-900/50 rounded-lg p-4 text-sm text-zinc-300 whitespace-pre-wrap break-words">
            {output.summary}
          </div>
        </Card>
      )}

      {/* Ledger paso a paso */}
      <Card className="p-5">
        <h2 className="text-sm font-semibold text-zinc-200 mb-4 flex items-center gap-2">
          <Bot className="h-4 w-4" /> Ledger de pasos
        </h2>
        {steps.length === 0 ? (
          <p className="text-sm text-zinc-500">Sin pasos registrados.</p>
        ) : (
          <div className="space-y-3">
            {steps.map((step) => (
              <StepCard key={step.id} step={step} />
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

function LinkBack({ onClick }: { onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      className="inline-flex items-center gap-1 text-xs text-blue-400 hover:text-blue-300 hover:underline"
    >
      ← Volver a Agentes IA
    </button>
  );
}

function MetaRow({
  label,
  value,
  color,
}: {
  label: string;
  value: string | number;
  color?: string;
}) {
  return (
    <div className="space-y-1">
      <span className="text-[10px] uppercase tracking-wider text-zinc-500">{label}</span>
      <span
        className={`text-sm font-medium text-zinc-200 truncate ${
          color ?? "text-zinc-300"
        }`}
      >
        {value}
      </span>
    </div>
  );
}

function StepCard({ step }: { step: AgentRunStep }) {
  const info = KIND_ICON[step.kind] || { icon: Clock, color: "text-zinc-400" };
  const statusColor: Record<string, string> = {
    queued: "bg-zinc-800 text-zinc-300",
    pending: "bg-zinc-800 text-zinc-300",
    planning: "bg-blue-900/30 text-blue-400",
    executing: "bg-amber-900/30 text-amber-400",
    running: "bg-amber-900/30 text-amber-400",
    waiting_approval: "bg-purple-900/30 text-purple-400",
    succeeded: "bg-green-900/30 text-green-400",
    completed: "bg-green-900/30 text-green-400",
    failed: "bg-red-900/30 text-red-400",
    cancelled: "bg-zinc-700 text-zinc-500",
  };

  return (
    <div className="border border-line/50 bg-zinc-900/30 rounded-lg p-4 overflow-hidden">
      <div className="flex items-start justify-between gap-3 mb-2">
        <div className="flex items-center gap-2">
          <div className={`shrink-0 ${info.color}`}>
            <info.icon className="h-4 w-4" />
          </div>
          <div>
            <span className="text-xs font-medium text-zinc-200">{step.name}</span>
            <span className="text-[10px] ml-1 px-1.5 py-0 rounded bg-zinc-800 text-zinc-500">
              {step.kind}
            </span>
          </div>
        </div>
        <span
          className={`text-[10px] font-medium px-1.5 py-0.5 rounded-full ${
            statusColor[step.status] ?? "bg-zinc-800 text-zinc-300"
          }`}
        >
          {step.status}
        </span>
      </div>

      <div className="space-y-2">
        {step.input && Object.keys(step.input).length > 0 && (
          <DetailBlock title="Entrada" data={step.input} />
        )}
        {step.output && Object.keys(step.output).length > 0 && (
          <DetailBlock title="Salida" data={step.output} />
        )}
        {step.error && (
          <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-300">
            {step.error}
          </div>
        )}
      </div>
    </div>
  );
}

function DetailBlock({ title, data }: { title: string; data: Record<string, unknown> }) {
  const entries = Object.entries(data);
  return (
    <div className="border-t border-line/30 pt-3 space-y-1">
      <span className="text-[10px] uppercase tracking-wider text-zinc-500">{title}</span>
      <div className="space-y-1">
        {entries.map(([key, value]) => (
          <div key={key} className="flex justify-between text-xs text-zinc-300">
            <span className="text-zinc-500">{key}</span>
            <span className="truncate max-w-[200px]">
              {typeof value === "object" ? JSON.stringify(value) : String(value)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
