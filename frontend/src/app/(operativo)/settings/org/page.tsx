"use client";

import { useState, useEffect, useCallback } from "react";
import { api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import type { MembershipDetailed, OrganizationRead } from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import { Users, ShieldCheck, Save, RefreshCw } from "lucide-react";

export default function SettingsOrgPage() {
  const { currentOrganization } = useAuth();
  const [org, setOrg] = useState<OrganizationRead | null>(null);
  const [members, setMembers] = useState<MembershipDetailed[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState({ name: "", plan: "free" });

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [o, m] = await Promise.all([api.currentOrganization(), api.listMembers()]);
      setOrg(o);
      setMembers(m);
      setForm({ name: o.name, plan: o.plan });
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error cargando organización");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, currentOrganization?.id]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      await api.updateOrganization({ name: form.name, plan: form.plan });
      setEditing(false);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error guardando");
    }
  };

  const handleToggleEdit = () => {
    if (editing && org) {
      setForm({ name: org.name, plan: org.plan });
    }
    setEditing(!editing);
  };

  const handleInvite = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError("");
    const formEl = e.currentTarget;
    const formData = new FormData(formEl);
    const email = String(formData.get("invite-email") ?? "");
    const role = String(formData.get("invite-role") ?? "member");
    try {
      await api.inviteMember({ email, role });
      formEl.reset();
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error invitando");
    }
  };

  const handleRemove = async (id: string) => {
    if (!confirm("¿Eliminar miembro?")) return;
    try {
      await api.removeMember(id);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error eliminando miembro");
    }
  };

  const roleBadge = (role: string) => {
    if (role === "OWNER") return "bg-blue-900/30 text-blue-400";
    if (role === "ADMIN") return "bg-purple-900/30 text-purple-400";
    return "bg-zinc-800 text-zinc-400";
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-zinc-100">Configuración de organización</h1>
          <p className="text-zinc-400 text-sm">Gestiona tu organización y miembros</p>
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

      {!loading && org && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <Card className="lg:col-span-2 p-5">
            <h2 className="text-sm font-semibold text-zinc-200 mb-4 flex items-center gap-2">
              <Users className="h-4 w-4" /> Datos de la organización
            </h2>
            <form onSubmit={handleSave} className="space-y-4">
              <div className="space-y-2">
                <label className="label">Nombre</label>
                <input
                  className="input disabled:opacity-60"
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  disabled={!editing}
                  required
                />
              </div>
              <div className="space-y-2">
                <label className="label">Plan</label>
                <select
                  className="input disabled:opacity-60"
                  value={form.plan}
                  onChange={(e) => setForm({ ...form, plan: e.target.value })}
                  disabled={!editing}
                >
                  <option value="free">Free</option>
                  <option value="pro">Pro</option>
                  <option value="enterprise">Enterprise</option>
                </select>
              </div>
              <div className="flex items-center gap-3">
                <button
                  type="submit"
                  disabled={!editing}
                  className="flex items-center justify-center gap-2 rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  <Save className="h-4 w-4" /> Guardar cambios
                </button>
                <button
                  type="button"
                  onClick={handleToggleEdit}
                  className="text-xs text-zinc-400 hover:text-zinc-200 py-1"
                >
                  {editing ? "Cancelar" : "Editar"}
                </button>
              </div>
            </form>
          </Card>

          <Card className="p-5">
            <h2 className="text-sm font-semibold text-zinc-200 mb-4 flex items-center gap-2">
              <ShieldCheck className="h-4 w-4" /> Miembros
            </h2>
            <div className="space-y-4">
              <form onSubmit={handleInvite} className="space-y-2">
                <input
                  name="invite-email"
                  type="email"
                  className="input"
                  placeholder="correo@empresa.com"
                  required
                />
                <div className="flex gap-2">
                  <select name="invite-role" className="input flex-1">
                    <option value="member">Miembro</option>
                    <option value="admin">Administrador</option>
                    <option value="viewer">Observador</option>
                  </select>
                  <button
                    type="submit"
                    className="rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white hover:bg-accent-hover shrink-0"
                  >
                    Invitar
                  </button>
                </div>
              </form>

              <div className="border-t border-line pt-4">
                <ul className="space-y-2">
                  {members.map((m) => (
                    <li
                      key={m.id}
                      className="flex items-center justify-between gap-2 p-2 rounded-lg border border-line/50 bg-zinc-900/30"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="text-sm text-zinc-200 truncate">{m.user_email}</span>
                        <span className={`text-[10px] px-1.5 py-0.5 rounded-full shrink-0 ${roleBadge(m.role)}`}>
                          {m.role}
                        </span>
                      </div>
                      <button
                        onClick={() => handleRemove(m.id)}
                        className="text-xs text-red-400 hover:underline disabled:opacity-40 shrink-0"
                        disabled={m.role === "OWNER"}
                      >
                        Eliminar
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
