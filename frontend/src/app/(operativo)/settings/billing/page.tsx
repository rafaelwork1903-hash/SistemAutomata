"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import {
  BILLING_STATUS_LABELS,
  type BillingPlanId,
  type BillingSummary,
  type PlanCatalogItem,
} from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import {
  AlertTriangle,
  Check,
  CreditCard,
  ExternalLink,
  RefreshCw,
  ShieldAlert,
  Sparkles,
} from "lucide-react";

const NUMBER_FORMAT = new Intl.NumberFormat("es-ES");

function formatQuotaLimit(limit: number): string {
  return limit === 0 ? "Ilimitado" : NUMBER_FORMAT.format(limit);
}

function statusTone(status: BillingSummary["status"]): string {
  switch (status) {
    case "active":
      return "text-emerald-400";
    case "trialing":
      return "text-accent-cyan";
    case "past_due":
      return "text-amber-400";
    case "canceled":
      return "text-rose-400";
    default:
      return "text-slate-300";
  }
}

export default function SettingsBillingPage() {
  const { currentOrganization } = useAuth();
  const [summary, setSummary] = useState<BillingSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [forbidden, setForbidden] = useState(false);
  const [busyPlan, setBusyPlan] = useState<BillingPlanId | null>(null);
  const [portalBusy, setPortalBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadBilling = useCallback(async (preserveNotice = false) => {
    setLoading(true);
    setError("");
    if (!preserveNotice) {
      setNotice("");
    }
    setForbidden(false);
    try {
      const data = await api.getBillingSummary();
      setSummary(data);
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setForbidden(true);
        setSummary(null);
      } else {
        setError(e instanceof Error ? e.message : "Error cargando facturación");
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let hasCheckoutNotice = false;
    if (typeof window !== "undefined" && window.location.search) {
      const params = new URLSearchParams(window.location.search);
      const checkout = params.get("checkout");
      if (checkout === "success") {
        const plan = (params.get("plan") || "").toUpperCase();
        setNotice(
          plan
            ? `Suscripción ${plan} confirmada en Stripe. Las cuotas se sincronizarán al recibirse el webhook.`
            : "Suscripción confirmada en Stripe. Las cuotas se sincronizarán al recibirse el webhook.",
        );
        hasCheckoutNotice = true;
      } else if (checkout === "canceled") {
        setNotice("Proceso de Stripe Checkout cancelado. No se realizaron cambios en tu plan.");
        hasCheckoutNotice = true;
      }
      if (hasCheckoutNotice) {
        window.history.replaceState(null, "", window.location.pathname);
      }
    }
    void loadBilling(hasCheckoutNotice);
  }, [loadBilling, currentOrganization?.id]);

  const handleCheckout = async (plan: "pro" | "enterprise") => {
    setBusyPlan(plan);
    setError("");
    setNotice("");
    try {
      const res = await api.createBillingCheckout(plan);
      if (res.checkout_url && res.checkout_url.startsWith("https://")) {
        window.location.assign(res.checkout_url);
      } else {
        setNotice(`Sesión de checkout preparada para el plan ${plan.toUpperCase()}.`);
      }
    } catch (e: unknown) {
      setError(
        e instanceof Error
          ? e.message
          : "No se pudo iniciar la sesión de Stripe Checkout",
      );
    } finally {
      setBusyPlan(null);
    }
  };

  const handlePortal = async () => {
    setPortalBusy(true);
    setError("");
    setNotice("");
    try {
      const res = await api.createBillingPortal();
      if (res.portal_url && res.portal_url.startsWith("https://")) {
        window.location.assign(res.portal_url);
      } else {
        setNotice("Portal de facturación generado correctamente.");
      }
    } catch (e: unknown) {
      setError(
        e instanceof Error
          ? e.message
          : "No se pudo abrir el Portal de Cliente de Stripe",
      );
    } finally {
      setPortalBusy(false);
    }
  };

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center text-slate-400 text-sm">
        Cargando estado de facturación…
      </div>
    );
  }

  if (forbidden) {
    return (
      <Card className="p-8 max-w-xl mx-auto text-center space-y-3">
        <ShieldAlert className="h-10 w-10 text-amber-400 mx-auto" />
        <h1 className="font-display text-lg font-semibold text-slate-100">
          Acceso restringido a administradores
        </h1>
        <p className="text-sm text-slate-400">
          Solo los usuarios con rol <strong className="text-slate-200">ADMIN</strong> u{" "}
          <strong className="text-slate-200">OWNER</strong> pueden consultar o gestionar los
          planes y la facturación Stripe de la organización.
        </p>
      </Card>
    );
  }

  if (!summary) {
    return (
      <Card className="p-6 space-y-3">
        <p className="text-sm text-rose-300">{error || "No se pudo cargar facturación."}</p>
        <button
          type="button"
          onClick={() => void loadBilling(false)}
          className="inline-flex items-center gap-2 rounded-xl border border-line bg-surface-overlay px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-surface-raised whitespace-nowrap"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Reintentar
        </button>
      </Card>
    );
  }

  const activeCatalogItem = summary.plans.find((p) => p.id === summary.plan);
  const quotaRows = [
    {
      label: "Ejecuciones de agentes",
      used: summary.usage.agent_runs,
      limit: summary.quotas.max_agent_runs_per_month,
      pct: summary.utilization.agent_runs,
    },
    {
      label: "Tokens LLM",
      used: summary.usage.llm_tokens,
      limit: summary.quotas.max_llm_tokens_per_month,
      pct: summary.utilization.llm_tokens,
    },
    {
      label: "Sandbox Docker",
      used: summary.usage.sandbox_runs,
      limit: summary.quotas.max_sandbox_runs_per_month,
      pct: summary.utilization.sandbox_runs,
    },
    {
      label: "Workflows activos",
      used: summary.usage.workflows,
      limit: summary.quotas.max_active_workflows,
      pct: summary.utilization.workflows,
    },
  ];

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-[11px] font-mono uppercase tracking-[0.14em] text-accent-cyan">
            Facturación &amp; Suscripciones
          </p>
          <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-tight text-slate-100 mt-0.5">
            Planes y Stripe Billing
          </h1>
          <p className="text-sm text-slate-400 mt-1">
            Sincronización automática entre tu suscripción Stripe y las cuotas mensuales de la organización.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void loadBilling(false)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-surface-raised px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-surface-overlay whitespace-nowrap shrink-0"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Actualizar
          </button>
          <button
            type="button"
            disabled={!summary.portal_available || portalBusy}
            onClick={handlePortal}
            title={
              !summary.stripe_configured
                ? "Configura STRIPE_SECRET_KEY en el servidor para habilitar el portal"
                : !summary.stripe_customer_id
                  ? "Disponible una vez completado el primer pago en Stripe"
                  : "Gestionar métodos de pago y facturas en Stripe"
            }
            className="inline-flex items-center gap-1.5 rounded-xl bg-accent px-3.5 py-2 text-xs font-semibold text-white shadow-glow transition-colors hover:bg-accent-hover disabled:opacity-45 disabled:shadow-none whitespace-nowrap shrink-0"
          >
            <ExternalLink className="h-3.5 w-3.5" />
            {portalBusy ? "Abriendo portal…" : "Portal de Cliente Stripe"}
          </button>
        </div>
      </div>

      {!summary.stripe_configured && (
        <div className="rounded-2xl border border-amber-500/30 bg-amber-500/10 p-4 flex items-start gap-3">
          <AlertTriangle className="h-5 w-5 text-amber-400 shrink-0 mt-0.5" />
          <div className="text-xs sm:text-sm text-amber-100 space-y-1">
            <p className="font-semibold">Stripe no configurado en este servidor</p>
            <p className="text-amber-200/80">
              Define <code className="font-mono text-xs">STRIPE_SECRET_KEY</code>,{" "}
              <code className="font-mono text-xs">STRIPE_WEBHOOK_SECRET</code>,{" "}
              <code className="font-mono text-xs">STRIPE_PRICE_PRO</code> y{" "}
              <code className="font-mono text-xs">STRIPE_PRICE_ENTERPRISE</code> en el entorno
              del backend para habilitar Checkout y el Portal de Cliente.
            </p>
          </div>
        </div>
      )}

      {error && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5 text-sm text-rose-200">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3.5 text-sm text-emerald-200">
          {notice}
        </div>
      )}

      {/* Active Subscription Summary + Current Monthly Quotas */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <Card className="p-6 space-y-5">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-[11px] font-mono uppercase tracking-[0.12em] text-slate-400">
                Plan activo
              </p>
              <p className="mt-1 font-display text-3xl font-bold text-slate-100">
                {activeCatalogItem?.name ?? summary.plan.toUpperCase()}
              </p>
            </div>
            <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-sky-500/25 bg-sky-500/10">
              <CreditCard className="h-5 w-5 text-accent-cyan" />
            </div>
          </div>

          <dl className="grid grid-cols-2 gap-4 pt-4 border-t border-line/70 text-xs">
            <div>
              <dt className="text-slate-500 uppercase tracking-wider text-[10px]">Estado</dt>
              <dd className={`mt-1 font-semibold ${statusTone(summary.status)}`}>
                {BILLING_STATUS_LABELS[summary.status]}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500 uppercase tracking-wider text-[10px]">Periodo cuota</dt>
              <dd className="mt-1 font-mono text-slate-200 tabular-nums">{summary.period}</dd>
            </div>
            <div className="col-span-2">
              <dt className="text-slate-500 uppercase tracking-wider text-[10px]">
                Renovación / fin de periodo
              </dt>
              <dd className="mt-1 font-mono text-slate-300 tabular-nums">
                {summary.current_period_end
                  ? new Date(summary.current_period_end).toLocaleDateString("es-ES", {
                      year: "numeric",
                      month: "short",
                      day: "numeric",
                    })
                  : "Sin ciclo de cobro activo"}
                {summary.cancel_at_period_end ? " · Cancelación programada" : ""}
              </dd>
            </div>
          </dl>
        </Card>

        <Card className="p-6 lg:col-span-2 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="font-display text-base font-semibold text-slate-100">
                Cuotas efectivas del mes ({summary.period})
              </h2>
              <p className="text-xs text-slate-400 mt-0.5">
                Al cambiar de plan vía Stripe, estos límites se sincronizan automáticamente (0 = ilimitado).
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {quotaRows.map((row) => {
              const unlimited = row.limit === 0;
              const width = unlimited
                ? row.used > 0
                  ? 100
                  : 0
                : Math.min(100, Math.max(row.used > 0 ? 4 : 0, row.pct));
              const barColor = unlimited
                ? "bg-slate-600"
                : row.pct >= 100
                  ? "bg-rose-500"
                  : row.pct >= 80
                    ? "bg-amber-400"
                    : "bg-accent-cyan";
              return (
                <div
                  key={row.label}
                  className="rounded-xl border border-line/70 bg-surface-overlay/45 p-3.5 space-y-2"
                >
                  <div className="flex items-center justify-between text-xs gap-2">
                    <span className="text-slate-300 font-medium">{row.label}</span>
                    <span className="font-mono text-slate-400 tabular-nums">
                      {NUMBER_FORMAT.format(row.used)} / {formatQuotaLimit(row.limit)}
                    </span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface">
                    <div
                      className={`h-full rounded-full transition-all duration-300 ${barColor}`}
                      style={{ width: `${width}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </Card>
      </div>

      {/* Plan Comparison Matrix */}
      <div className="space-y-3">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-accent-cyan" />
          <h2 className="font-display text-lg font-semibold text-slate-100">
            Comparativa de planes
          </h2>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
          {summary.plans.map((plan: PlanCatalogItem) => {
            const isCurrent = plan.is_current;
            const isPaid = plan.id === "pro" || plan.id === "enterprise";
            const canCheckout = isPaid && !isCurrent && plan.checkout_available;
            const isBusy = busyPlan === plan.id;

            return (
              <Card
                key={plan.id}
                className={`p-6 flex flex-col justify-between gap-6 ${
                  isCurrent
                    ? "border-accent-cyan/50 shadow-glow"
                    : "hover:border-slate-700/90"
                }`}
              >
                <div className="space-y-4">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h3 className="font-display text-xl font-bold text-slate-100">
                        {plan.name}
                      </h3>
                      <p className="text-xs text-slate-400 mt-1">{plan.tagline}</p>
                    </div>
                    {isCurrent && (
                      <span className="font-mono text-[10px] uppercase tracking-wider text-accent-cyan shrink-0">
                        Plan actual
                      </span>
                    )}
                  </div>

                  <div className="flex items-baseline gap-1.5 pt-1">
                    <span className="font-display text-3xl font-bold text-slate-100 tabular-nums">
                      ${plan.monthly_price_usd}
                    </span>
                    <span className="text-xs text-slate-500 font-mono">USD / mes</span>
                  </div>

                  <div className="grid grid-cols-2 gap-2 rounded-xl border border-line/70 bg-surface-overlay/45 p-3 text-xs">
                    <div>
                      <span className="block text-[10px] text-slate-500 uppercase">Agentes/mes</span>
                      <span className="font-mono text-slate-200 tabular-nums">
                        {formatQuotaLimit(plan.quotas.max_agent_runs_per_month)}
                      </span>
                    </div>
                    <div>
                      <span className="block text-[10px] text-slate-500 uppercase">Tokens/mes</span>
                      <span className="font-mono text-slate-200 tabular-nums">
                        {formatQuotaLimit(plan.quotas.max_llm_tokens_per_month)}
                      </span>
                    </div>
                    <div>
                      <span className="block text-[10px] text-slate-500 uppercase">Sandbox/mes</span>
                      <span className="font-mono text-slate-200 tabular-nums">
                        {formatQuotaLimit(plan.quotas.max_sandbox_runs_per_month)}
                      </span>
                    </div>
                    <div>
                      <span className="block text-[10px] text-slate-500 uppercase">Workflows</span>
                      <span className="font-mono text-slate-200 tabular-nums">
                        {formatQuotaLimit(plan.quotas.max_active_workflows)}
                      </span>
                    </div>
                  </div>

                  <ul className="space-y-2 text-xs text-slate-300">
                    {plan.features.map((feat) => (
                      <li key={feat} className="flex items-start gap-2">
                        <Check className="h-4 w-4 text-accent-cyan shrink-0 mt-0.5" />
                        <span>{feat}</span>
                      </li>
                    ))}
                  </ul>
                </div>

                <div className="pt-2">
                  {isCurrent ? (
                    <button
                      type="button"
                      disabled
                      className="w-full rounded-xl border border-accent-cyan/30 bg-accent-cyan/10 px-4 py-2.5 text-xs font-semibold text-accent-cyan cursor-default whitespace-nowrap"
                    >
                      Plan activo en esta organización
                    </button>
                  ) : isPaid ? (
                    <button
                      type="button"
                      disabled={!canCheckout || isBusy}
                      onClick={() => void handleCheckout(plan.id as "pro" | "enterprise")}
                      title={
                        !summary.stripe_configured
                          ? "Configura STRIPE_SECRET_KEY y los Price IDs en el backend"
                          : !plan.checkout_available
                            ? `Falta configurar el Price ID de Stripe para ${plan.name}`
                            : `Actualizar a ${plan.name} mediante Stripe Checkout`
                      }
                      className="w-full flex items-center justify-center gap-2 rounded-xl bg-accent px-4 py-2.5 text-xs font-semibold text-white shadow-glow transition-colors hover:bg-accent-hover disabled:opacity-45 disabled:shadow-none whitespace-nowrap"
                    >
                      {isBusy
                        ? "Redirigiendo a Stripe…"
                        : canCheckout
                          ? `Actualizar a ${plan.name}`
                          : "Stripe Checkout no configurado"}
                    </button>
                  ) : (
                    <p className="text-center text-xs text-slate-500 py-2">
                      Los descensos al plan Free se gestionan desde el Portal de Cliente Stripe.
                    </p>
                  )}
                </div>
              </Card>
            );
          })}
        </div>
      </div>
    </div>
  );
}
