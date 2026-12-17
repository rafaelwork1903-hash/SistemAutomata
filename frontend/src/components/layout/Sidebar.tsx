"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  Bell,
  Bot,
  Building2,
  ClipboardList,
  CreditCard,
  FileText,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Menu,
  Plug,
  Radar,
  ShieldCheck,
  Store,
  Terminal,
  UserCircle,
  Webhook,
  Workflow,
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
  { href: "/workflows/marketplace", label: "Marketplace", icon: Store },
];

const settingsNav = [
  { href: "/settings/integrations", label: "Integraciones", icon: Plug },
  { href: "/settings/sandbox", label: "Sandbox", icon: Terminal },
  { href: "/settings/observability", label: "Observabilidad", icon: Activity },
  { href: "/settings/sentinel", label: "Centinela", icon: Radar },
  { href: "/settings/audit", label: "Auditoría", icon: ShieldCheck },
  { href: "/settings/webhooks", label: "Webhooks y Digests", icon: Webhook },
  { href: "/settings/billing", label: "Facturación", icon: CreditCard },
  { href: "/settings/sso", label: "SSO Enterprise", icon: KeyRound },
  { href: "/settings/org", label: "Organización", icon: Building2 },
  { href: "/settings/profile", label: "Perfil", icon: UserCircle },
];

const ALL_NAV = [...primaryNav, ...settingsNav];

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

  const isActive = (href: string) => {
    if (href === "/workflows" && pathname.startsWith("/workflows/marketplace")) {
      return false;
    }
    return pathname === href || pathname.startsWith(`${href}/`);
  };

  return (
    <>
      {open && (
        <div
          className="fixed inset-0 z-30 bg-slate-950/75 backdrop-blur-sm md:hidden"
          onClick={onClose}
          aria-hidden="true"
        />
      )}
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-line/90 bg-surface-raised/90 backdrop-blur-xl transition-transform duration-200 md:translate-x-0 ${
          open ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex items-center justify-between gap-2 px-4 py-4 border-b border-line/80">
          <Link href="/dashboard" className="flex items-center gap-3 min-w-0" onClick={onClose}>
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-accent to-sky-500 text-white shadow-glow">
              <span className="font-display text-xs font-bold tracking-tight">SA</span>
            </div>
            <div className="min-w-0">
              <span className="block font-display font-semibold text-slate-100 text-sm tracking-tight truncate">
                SistemAutomata
              </span>
              <span className="block text-[10px] font-mono uppercase tracking-[0.14em] text-slate-500">
                Control Plane
              </span>
            </div>
          </Link>
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl p-1.5 text-slate-400 hover:bg-surface-overlay hover:text-slate-100 md:hidden"
            aria-label="Cerrar menú"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-5">
          <div className="space-y-1">
            <p className="px-3 pb-1 text-[10px] font-mono font-medium uppercase tracking-[0.14em] text-slate-500">
              Operaciones
            </p>
            {primaryNav.map((item) => {
              const active = isActive(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={onClose}
                  className={`group relative flex items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium transition-colors whitespace-nowrap ${
                    active
                      ? "bg-accent/15 text-slate-100 ring-1 ring-inset ring-accent-cyan/25"
                      : "text-slate-400 hover:bg-surface-overlay/80 hover:text-slate-100"
                  }`}
                >
                  {active && (
                    <span
                      className="absolute left-0 top-2 bottom-2 w-0.5 rounded-full bg-accent-cyan"
                      aria-hidden="true"
                    />
                  )}
                  <item.icon
                    className={`h-4 w-4 shrink-0 transition-colors ${
                      active ? "text-accent-cyan" : "text-slate-500 group-hover:text-slate-300"
                    }`}
                  />
                  <span className="truncate">{item.label}</span>
                </Link>
              );
            })}
          </div>

          <div className="pt-3 border-t border-line/60 space-y-1">
            <p className="px-3 pb-1 text-[10px] font-mono font-medium uppercase tracking-[0.14em] text-slate-500">
              Configuración
            </p>
            {settingsNav.map((item) => {
              const active = isActive(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={onClose}
                  className={`group relative flex items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium transition-colors whitespace-nowrap ${
                    active
                      ? "bg-accent/15 text-slate-100 ring-1 ring-inset ring-accent-cyan/25"
                      : "text-slate-400 hover:bg-surface-overlay/80 hover:text-slate-100"
                  }`}
                >
                  {active && (
                    <span
                      className="absolute left-0 top-2 bottom-2 w-0.5 rounded-full bg-accent-cyan"
                      aria-hidden="true"
                    />
                  )}
                  <item.icon
                    className={`h-4 w-4 shrink-0 transition-colors ${
                      active ? "text-accent-cyan" : "text-slate-500 group-hover:text-slate-300"
                    }`}
                  />
                  <span className="truncate">{item.label}</span>
                </Link>
              );
            })}
          </div>
        </nav>

        <div className="border-t border-line/80 p-3.5 space-y-3 bg-surface/40">
          <div className="flex items-center gap-3 px-1">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-line bg-surface-overlay text-xs font-semibold text-accent-cyan">
              {user?.full_name?.charAt(0)?.toUpperCase() ||
                user?.email?.charAt(0)?.toUpperCase() ||
                "?"}
            </div>
            <div className="flex flex-col leading-tight min-w-0">
              <span className="text-xs font-medium text-slate-100 truncate">
                {user?.full_name || "Usuario"}
              </span>
              <span className="text-[11px] text-slate-500 truncate">{user?.email}</span>
            </div>
          </div>
          {currentOrganization && (
            <div className="flex items-center justify-between gap-2 rounded-xl border border-line/70 bg-surface-overlay/50 px-2.5 py-1.5 text-xs">
              <span className="text-slate-300 truncate font-medium">
                {currentOrganization.name}
              </span>
              <span className="font-mono text-[10px] uppercase tracking-wider text-accent-cyan shrink-0">
                {currentOrganization.plan}
              </span>
            </div>
          )}
          <button
            type="button"
            onClick={handleLogout}
            className="w-full flex items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium text-slate-400 hover:bg-surface-overlay hover:text-slate-100 transition-colors whitespace-nowrap"
          >
            <LogOut className="h-4 w-4 shrink-0" />
            Cerrar sesión
          </button>
        </div>
      </aside>
    </>
  );
}

export function Topbar({ onMenuToggle }: { onMenuToggle?: () => void }) {
  const { organizations, selectOrganization, currentOrganization } = useAuth();
  const pathname = usePathname();

  const currentSection =
    [...ALL_NAV]
      .sort((a, b) => b.href.length - a.href.length)
      .find((item) => pathname === item.href || pathname.startsWith(`${item.href}/`))?.label ??
    "Centro Operativo";

  const handleOrgChange = async (e: React.ChangeEvent<HTMLSelectElement>) => {
    const orgId = e.target.value;
    if (!orgId) return;
    await selectOrganization(orgId);
  };

  return (
    <header className="sticky top-0 z-20 flex items-center justify-between gap-3 px-4 sm:px-6 py-3 border-b border-line/80 bg-surface-raised/80 backdrop-blur-xl">
      <div className="flex items-center gap-3 min-w-0">
        <button
          type="button"
          onClick={onMenuToggle}
          className="rounded-xl p-2 text-slate-400 hover:bg-surface-overlay hover:text-slate-100 md:hidden"
          aria-label="Abrir menú"
        >
          <Menu className="h-5 w-5" />
        </button>
        <div className="flex items-center gap-2 min-w-0">
          <span className="hidden sm:inline text-xs font-mono uppercase tracking-[0.12em] text-slate-500">
            SistemAutomata
          </span>
          <span className="hidden sm:inline text-slate-700">/</span>
          <span className="font-display text-sm font-semibold text-slate-100 truncate">
            {currentSection}
          </span>
        </div>
      </div>

      <div className="flex items-center gap-2.5 shrink-0">
        {organizations.length > 0 && (
          <select
            aria-label="Organización activa"
            value={currentOrganization?.id || ""}
            onChange={handleOrgChange}
            className="text-xs rounded-xl border border-line bg-surface-overlay/90 px-3 py-1.5 text-slate-200 focus:border-accent-cyan/70 focus:outline-none focus:ring-2 focus:ring-accent-cyan/20 max-w-[180px] sm:max-w-[240px]"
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
          className="relative rounded-xl border border-line/80 bg-surface-overlay/60 p-2 text-slate-400 hover:border-slate-600 hover:text-slate-100 transition-colors"
          aria-label="Notificaciones"
        >
          <Bell className="h-4 w-4" />
        </Link>
      </div>
    </header>
  );
}
