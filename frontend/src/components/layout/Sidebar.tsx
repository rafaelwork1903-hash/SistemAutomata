"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  LayoutDashboard,
  FileText,
  Workflow,
  ClipboardList,
  Bot,
  Bell,
  LogOut,
  Plug,
  Building2,
  UserCircle,
  Terminal,
  X,
} from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";

const primaryNav = [
  { href: "/dashboard", label: "Panel", icon: LayoutDashboard },
  { href: "/tasks", label: "Tareas", icon: FileText },
  { href: "/agents", label: "Agentes IA", icon: Bot },
  { href: "/approvals", label: "Aprobaciones", icon: ClipboardList },
  { href: "/notifications", label: "Notificaciones", icon: Bell },
  { href: "/workflows", label: "Flujos", icon: Workflow },
];

const settingsNav = [
  { href: "/settings/integrations", label: "Integraciones", icon: Plug },
  { href: "/settings/sandbox", label: "Sandbox", icon: Terminal },
  { href: "/settings/observability", label: "Observabilidad", icon: Activity },
  { href: "/settings/org", label: "Organización", icon: Building2 },
  { href: "/settings/profile", label: "Perfil", icon: UserCircle },
];

export function Sidebar({
  open = false,
  onClose,
  onLogout,
}: {
  open?: boolean;
  onClose?: () => void;
  onLogout: () => void;
}) {
  const { currentOrganization, user } = useAuth();
  const pathname = usePathname();
  const router = useRouter();

  const handleLogout = () => {
    onLogout();
    router.replace("/login");
  };

  const isActive = (href: string) =>
    pathname === href || pathname.startsWith(`${href}/`);

  return (
    <>
      {open && (
        <div
          className="fixed inset-0 z-30 bg-black/60 md:hidden"
          onClick={onClose}
          aria-hidden="true"
        />
      )}
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-line bg-surface-raised transition-transform duration-200 md:translate-x-0 ${
          open ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex items-center justify-between gap-2 px-4 py-5 border-b border-line">
          <Link href="/dashboard" className="flex items-center gap-2" onClick={onClose}>
            <div className="w-8 h-8 rounded-lg bg-accent flex items-center justify-center">
              <span className="text-white text-xs font-bold">SA</span>
            </div>
            <span className="font-semibold text-zinc-100 text-sm tracking-tight">
              SistemAutomata
            </span>
          </Link>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-surface-overlay hover:text-zinc-200 md:hidden"
            aria-label="Cerrar menú"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="flex-1 overflow-y-auto px-2 py-3 space-y-4">
          <div className="space-y-1">
            {primaryNav.map((item) => {
              const active = isActive(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={onClose}
                  className={`flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors ${
                    active
                      ? "bg-accent/10 text-accent border-r-2 border-accent"
                      : "text-zinc-400 hover:bg-surface-overlay hover:text-zinc-200"
                  }`}
                >
                  <item.icon className="h-4 w-4 shrink-0" />
                  {item.label}
                </Link>
              );
            })}
          </div>

          <div className="pt-2 border-t border-line/60 space-y-1">
            <p className="px-3 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
              Configuración
            </p>
            {settingsNav.map((item) => {
              const active = isActive(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={onClose}
                  className={`flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors ${
                    active
                      ? "bg-accent/10 text-accent border-r-2 border-accent"
                      : "text-zinc-400 hover:bg-surface-overlay hover:text-zinc-200"
                  }`}
                >
                  <item.icon className="h-4 w-4 shrink-0" />
                  {item.label}
                </Link>
              );
            })}
          </div>
        </nav>

        <div className="border-t border-line p-4 space-y-3">
          <div className="flex items-center gap-3 px-1">
            <div className="w-8 h-8 rounded-full bg-zinc-800 flex items-center justify-center text-xs font-medium shrink-0">
              {user?.full_name?.charAt(0)?.toUpperCase() || user?.email?.charAt(0)?.toUpperCase() || "?"}
            </div>
            <div className="flex flex-col leading-tight min-w-0">
              <span className="text-xs font-medium text-zinc-100 truncate">
                {user?.full_name || "Usuario"}
              </span>
              <span className="text-xs text-zinc-500 truncate">{user?.email}</span>
            </div>
          </div>
          {currentOrganization && (
            <div className="px-1 flex items-center justify-between text-xs">
              <span className="text-zinc-300 truncate">{currentOrganization.name}</span>
              <span className="text-[10px] uppercase px-1.5 py-0.5 rounded bg-zinc-800 text-zinc-400 shrink-0">
                {currentOrganization.plan}
              </span>
            </div>
          )}
          <button
            type="button"
            onClick={handleLogout}
            className="w-full flex items-center gap-3 rounded-lg px-3 py-2 text-sm text-zinc-400 hover:bg-surface-overlay hover:text-zinc-200 transition-colors"
          >
            <LogOut className="h-4 w-4" /> Cerrar sesión
          </button>
        </div>
      </aside>
    </>
  );
}

export function Topbar({ onMenuToggle }: { onMenuToggle?: () => void }) {
  const { organizations, selectOrganization, currentOrganization } = useAuth();

  const handleOrgChange = async (e: React.ChangeEvent<HTMLSelectElement>) => {
    const orgId = e.target.value;
    if (!orgId) return;
    await selectOrganization(orgId);
  };

  return (
    <header className="sticky top-0 z-20 flex items-center justify-between px-4 py-3 border-b border-line bg-surface-raised">
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={onMenuToggle}
          className="rounded-lg p-2 text-zinc-400 hover:bg-surface-overlay hover:text-zinc-200 md:hidden"
          aria-label="Abrir menú"
        >
          <svg className="h-5 w-5" stroke="currentColor" fill="none" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 6h16M4 12h16M4 18h16" />
          </svg>
        </button>
        <span className="text-sm font-semibold text-zinc-100 truncate max-w-xs">
          Centro Operativo
        </span>
      </div>

      <div className="flex items-center gap-3">
        {organizations.length > 0 && (
          <select
            aria-label="Organización activa"
            value={currentOrganization?.id || ""}
            onChange={handleOrgChange}
            className="text-xs rounded-lg border border-line bg-surface px-2.5 py-1.5 text-zinc-300 focus:border-accent outline-none"
          >
            {organizations.map((org) => (
              <option key={org.id} value={org.id}>
                {org.name}
              </option>
            ))}
          </select>
        )}
        <Link
          href="/notifications"
          className="relative rounded-lg p-2 text-zinc-400 hover:bg-surface-overlay hover:text-zinc-200"
          aria-label="Notificaciones"
        >
          <Bell className="h-5 w-5" />
        </Link>
      </div>
    </header>
  );
}
