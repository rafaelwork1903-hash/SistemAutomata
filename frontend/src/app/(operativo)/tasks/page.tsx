"use client";

import { useState, useEffect, useCallback } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import {
  TASK_STATUS_LABELS,
  TASK_PRIORITY_LABELS,
  type Task,
  type TaskPriority,
  type AssigneeType,
  type LLMProfile,
} from "@/lib/types";
import { Plus, Trash2, User, Bot } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { useRealtimeEvents } from "@/hooks/useRealtimeEvents";

const STATUS_BADGE: Record<string, string> = {
  todo: "bg-zinc-800 text-zinc-300",
  in_progress: "bg-amber-900/30 text-amber-400",
  blocked: "bg-red-900/30 text-red-400",
  review: "bg-blue-900/30 text-blue-400",
  done: "bg-green-900/30 text-green-400",
  cancelled: "bg-zinc-700 text-zinc-500",
};

export default function TasksPage() {
  const router = useRouter();
  const { currentOrganization } = useAuth();
  const [tasks, setTasks] = useState<Task[]>([]);
  const [loading, setLoading] = useState(true);
  const [openForm, setOpenForm] = useState(false);
  const [authTask, setAuthTask] = useState<Task | null>(null);
  const [execTask, setExecTask] = useState<Task | null>(null);
  const [execGoal, setExecGoal] = useState("");
  const [selectedProfileName, setSelectedProfileName] = useState("");
  const [execLoading, setExecLoading] = useState(false);
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [profilesLoading, setProfilesLoading] = useState(false);
  const [execError, setExecError] = useState("");
  const [form, setForm] = useState<{
    title: string;
    description: string;
    priority: TaskPriority;
    assignee_type: AssigneeType;
  }>({
    title: "",
    description: "",
    priority: "medium",
    assignee_type: "human",
  });
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await api.listTasks({ limit: "50" });
      setTasks(data.items || []);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cargando tareas");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadProfiles = useCallback(async () => {
    setProfilesLoading(true);
    setExecError("");
    try {
      const data = await api.listProfiles();
      setProfiles(data || []);
    } catch (e: unknown) {
      setExecError(e instanceof Error ? e.message : "Error cargando perfiles de agente");
    } finally {
      setProfilesLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    loadProfiles();
  }, [load, loadProfiles, currentOrganization?.id]);

  useRealtimeEvents((event) => {
    if (event.type.startsWith("task.")) {
      load();
    }
  });

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      await api.createTask(form);
      setOpenForm(false);
      setForm({ title: "", description: "", priority: "medium", assignee_type: "human" });
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error creando tarea");
    }
  };

  const handleStatus = async (id: string, status: string) => {
    try {
      await api.updateTask(id, { status });
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error actualizando");
    }
  };

  const handleAuthorize = async (id: string, authorized: boolean) => {
    try {
      await api.authorizeAgent(id, authorized);
      setAuthTask(null);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error actualizando autorización");
    }
  };

  const openExecModal = (task: Task) => {
    setExecError("");
    setExecTask(task);
    setExecGoal(task.description || task.title);
    setSelectedProfileName(profiles[0]?.name ?? "");
  };

  const handleExecute = async () => {
    if (!execTask) return;
    setExecError("");
    setExecLoading(true);
    try {
      const selectedProfile = profiles.find((p) => p.name === selectedProfileName);
      const run = await api.startAgentRun({
        task_id: execTask.id,
        provider: selectedProfile?.provider,
        model: selectedProfile?.model,
        goal: execGoal.trim() || execTask.title,
      });
      setExecTask(null);
      router.push(`/agents/${run.id}`);
    } catch (e: unknown) {
      setExecError(e instanceof Error ? e.message : "Error ejecutando agente");
    } finally {
      setExecLoading(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (!confirm("¿Eliminar esta tarea?")) return;
    try {
      await api.deleteTask(id);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error eliminando");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Tareas</h1>
          <p className="text-zinc-400 text-sm">Panel operativo: humano vs agente IA</p>
        </div>
        <button
          onClick={() => setOpenForm(true)}
          className="flex items-center gap-2 rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white hover:bg-accent-hover"
        >
          <Plus className="h-4 w-4" /> Nueva tarea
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
              <th className="p-3">Título</th>
              <th className="p-3">Estado</th>
              <th className="p-3">Prioridad</th>
              <th className="p-3">Asignado a</th>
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
            ) : tasks.length === 0 ? (
              <tr>
                <td colSpan={5} className="p-4 text-center text-zinc-500">
                  Sin tareas. Crea la primera.
                </td>
              </tr>
            ) : (
              tasks.map((t) => (
                <tr key={t.id} className="hover:bg-surface-overlay transition-colors group">
                  <td className="p-3">
                    <div className="font-medium text-zinc-200">{t.title}</div>
                    {t.description && (
                      <div className="text-xs text-zinc-500 mt-0.5">{t.description}</div>
                    )}
                  </td>
                  <td className="p-3">
                    <span
                      className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                        STATUS_BADGE[t.status] ?? "bg-zinc-800"
                      }`}
                    >
                      {TASK_STATUS_LABELS[t.status] || t.status}
                    </span>
                  </td>
                  <td className="p-3 text-xs text-zinc-300">
                    {TASK_PRIORITY_LABELS[t.priority] || t.priority}
                  </td>
                  <td className="p-3">
                    {t.assignee_type === "agent" ? (
                      <div className="flex items-center gap-1.5">
                        <Bot className="h-3.5 w-3.5 text-blue-400" />
                        <span className="text-xs text-zinc-300">
                          {t.agent_label_authorized ? "Autorizado" : "Sin autorizar"}
                        </span>
                      </div>
                    ) : (
                      <div className="flex items-center gap-1.5">
                        <User className="h-3.5 w-3.5 text-zinc-400" />
                        <span className="text-xs text-zinc-300">Humano</span>
                      </div>
                    )}
                  </td>
                  <td className="p-3 text-right">
                    <div className="inline-flex items-center justify-end gap-3">
                      <select
                        value={t.status}
                        onChange={(e) => handleStatus(t.id, e.target.value)}
                        className="text-xs bg-surface border border-line rounded px-2 py-1 text-zinc-300 cursor-pointer"
                      >
                        {(["todo", "in_progress", "blocked", "review", "done", "cancelled"] as const).map(
                          (s) => (
                            <option key={s} value={s}>
                              {TASK_STATUS_LABELS[s]}
                            </option>
                          ),
                        )}
                      </select>
                      {t.assignee_type === "agent" && (
                        <>
                          <button
                            onClick={() => setAuthTask(t)}
                            className="text-xs text-blue-400 hover:underline"
                            title={
                              t.agent_label_authorized
                                ? "Revocar autorización"
                                : "Autorizar agente IA"
                            }
                          >
                            {t.agent_label_authorized ? "Revocar" : "Autorizar"}
                          </button>
                          {t.agent_label_authorized && (
                            <button
                              onClick={() => openExecModal(t)}
                              className="text-xs text-green-400 hover:underline"
                              title="Ejecutar agente IA"
                            >
                              Ejecutar agente
                            </button>
                          )}
                        </>
                      )}
                      <button
                        onClick={() => handleDelete(t.id)}
                        className="text-xs text-red-400 hover:text-red-300"
                        title="Eliminar"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {openForm && (
        <Card className="p-5 mt-4">
          <h2 className="text-sm font-semibold text-zinc-200 mb-3">Nueva tarea</h2>
          <form onSubmit={handleCreate} className="space-y-3">
            <div className="space-y-2">
              <label className="label">Título</label>
              <input
                className="input"
                value={form.title}
                onChange={(e) => setForm({ ...form, title: e.target.value })}
                required
              />
            </div>
            <div className="space-y-2">
              <label className="label">Descripción</label>
              <textarea
                className="input h-24"
                value={form.description}
                onChange={(e) => setForm({ ...form, description: e.target.value })}
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-2">
                <label className="label">Prioridad</label>
                <select
                  value={form.priority}
                  onChange={(e) =>
                    setForm({ ...form, priority: e.target.value as TaskPriority })
                  }
                  className="input"
                >
                  {(["low", "medium", "high", "urgent"] as const).map((p) => (
                    <option key={p} value={p}>
                      {TASK_PRIORITY_LABELS[p]}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-2">
                <label className="label">Tipo</label>
                <select
                  value={form.assignee_type}
                  onChange={(e) =>
                    setForm({ ...form, assignee_type: e.target.value as AssigneeType })
                  }
                  className="input"
                >
                  <option value="human">Humano</option>
                  <option value="agent">Agente IA</option>
                </select>
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setOpenForm(false)}
                className="px-3 py-1.5 text-sm text-zinc-400 hover:text-zinc-200"
              >
                Cancelar
              </button>
              <button
                type="submit"
                className="px-3 py-1.5 text-sm font-semibold text-white bg-accent rounded hover:bg-accent-hover"
              >
                Crear
              </button>
            </div>
          </form>
        </Card>
      )}

      {authTask && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          style={{ background: "rgba(0,0,0,0.6)" }}
        >
          <div className="bg-surface-raised rounded-xl border border-line p-6 w-full max-w-md space-y-4">
            <h2 className="text-sm font-semibold text-zinc-200">
              Autorización de agente IA
            </h2>
            <p className="text-sm text-zinc-400">
              {authTask.agent_label_authorized
                ? `¿Revocar la autorización del agente IA en "${authTask.title}"?`
                : `¿Autorizar al agente IA para ejecutar "${authTask.title}"? (Equivalente a etiqueta en Linear)`}
            </p>
            <div className="flex gap-2">
              {authTask.agent_label_authorized ? (
                <button
                  onClick={() => handleAuthorize(authTask.id, false)}
                  className="flex-1 py-2 rounded-lg bg-red-900/30 text-red-400 hover:bg-red-900/50 text-sm font-medium"
                >
                  Revocar autorización
                </button>
              ) : (
                <button
                  onClick={() => handleAuthorize(authTask.id, true)}
                  className="flex-1 py-2 rounded-lg bg-green-900/30 text-green-400 hover:bg-green-900/50 text-sm font-medium"
                >
                  Autorizar agente
                </button>
              )}
              <button
                onClick={() => setAuthTask(null)}
                className="flex-1 py-2 rounded-lg border border-zinc-700 text-zinc-300 hover:bg-zinc-800 text-sm"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}

      {execTask && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          style={{ background: "rgba(0,0,0,0.6)" }}
        >
          <div className="bg-surface-raised rounded-xl border border-line p-6 w-full max-w-md space-y-4">
            <h2 className="text-sm font-semibold text-zinc-200">
              Ejecutar agente IA
            </h2>
            <p className="text-sm text-zinc-400">
              Ejecutar “{execTask.title}” con un agente IA. Selecciona el perfil de modelo y el objetivo.
            </p>

            {execError && (
              <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200">
                {execError}
              </div>
            )}

            <div className="space-y-3">
              <div className="space-y-2">
                <label className="label">Perfil de modelo</label>
                <select
                  value={selectedProfileName}
                  disabled={profilesLoading || execLoading}
                  onChange={(e) => setSelectedProfileName(e.target.value)}
                  className="input"
                >
                  <option value="">Por defecto de la organización</option>
                  {profiles.map((p) => (
                    <option key={p.name} value={p.name}>
                      {p.name} — {p.provider} ({p.model})
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-2">
                <label className="label">Objetivo</label>
                <textarea
                  value={execGoal}
                  onChange={(e) => setExecGoal(e.target.value)}
                  disabled={execLoading}
                  className="input h-24 text-zinc-200 bg-zinc-900/50"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  onClick={() => setExecTask(null)}
                  className="px-3 py-1.5 text-sm text-zinc-400 hover:text-zinc-200"
                >
                  Cancelar
                </button>
                <button
                  onClick={handleExecute}
                  disabled={execLoading || profilesLoading}
                  className="px-3 py-1.5 text-sm font-semibold text-white bg-accent rounded hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {execLoading ? "Ejecutando…" : "Ejecutar agente"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
