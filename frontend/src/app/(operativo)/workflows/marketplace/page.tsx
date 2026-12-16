"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ApiError, api } from "@/lib/api-client";
import { Card } from "@/components/ui/card";
import {
  MARKETPLACE_CATEGORY_LABELS,
  type MarketplaceCategory,
  type MarketplaceExportBundle,
  type MarketplaceTemplate,
  type Role,
  type Workflow,
} from "@/lib/types";
import { useAuth } from "@/contexts/AuthContext";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Copy,
  Download,
  Eye,
  EyeOff,
  FileCode2,
  Layers,
  Lock,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Store,
  Trash2,
  Upload,
  X,
} from "lucide-react";

const CATEGORIES: { value: "" | MarketplaceCategory; label: string }[] = [
  { value: "", label: "Todas las categorías" },
  { value: "operations", label: MARKETPLACE_CATEGORY_LABELS.operations },
  { value: "engineering", label: MARKETPLACE_CATEGORY_LABELS.engineering },
  { value: "erp", label: MARKETPLACE_CATEGORY_LABELS.erp },
  { value: "alerts", label: MARKETPLACE_CATEGORY_LABELS.alerts },
  { value: "custom", label: MARKETPLACE_CATEGORY_LABELS.custom },
];

const SOURCE_OPTIONS: { value: "all" | "system" | "organization"; label: string }[] = [
  { value: "all", label: "Todos" },
  { value: "system", label: "Sistema" },
  { value: "organization", label: "Organización" },
];

function decodeJwtRole(token: string | null): Role | null {
  if (!token) return null;
  const parts = token.split(".");
  if (parts.length !== 3) return null;
  try {
    const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64 + "=".repeat((4 - (base64.length % 4)) % 4);
    const decoded = JSON.parse(atob(padded)) as { role?: unknown };
    const raw = typeof decoded.role === "string" ? decoded.role.toUpperCase() : "";
    if (raw === "OWNER" || raw === "ADMIN" || raw === "MEMBER" || raw === "VIEWER") {
      return raw;
    }
  } catch {
    return null;
  }
  return null;
}

function slugifyName(value: string): string {
  return value
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 80);
}

export default function WorkflowMarketplacePage() {
  const router = useRouter();
  const { currentOrganization, tokens, user } = useAuth();

  const [templates, setTemplates] = useState<MarketplaceTemplate[]>([]);
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [userRole, setUserRole] = useState<Role>("MEMBER");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Filters
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState<"" | MarketplaceCategory>("");
  const [sourceFilter, setSourceFilter] = useState<"all" | "system" | "organization">("all");
  const [showUnpublished, setShowUnpublished] = useState(false);

  // Action states
  const [installingRef, setInstallingRef] = useState<string | null>(null);
  const [togglingId, setTogglingId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  // Detail / Export modal
  const [previewTemplate, setPreviewTemplate] = useState<MarketplaceTemplate | null>(null);
  const [exportBundle, setExportBundle] = useState<MarketplaceExportBundle | null>(null);
  const [exportLoading, setExportLoading] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [copiedJson, setCopiedJson] = useState(false);
  const [customInstallName, setCustomInstallName] = useState("");

  // Publish from workflow modal (ADMIN/OWNER)
  const [publishModalOpen, setPublishModalOpen] = useState(false);
  const [selectedWorkflowId, setSelectedWorkflowId] = useState("");
  const [pubName, setPubName] = useState("");
  const [pubSlug, setPubSlug] = useState("");
  const [pubSlugTouched, setPubSlugTouched] = useState(false);
  const [pubDescription, setPubDescription] = useState("");
  const [pubCategory, setPubCategory] = useState<MarketplaceCategory>("custom");
  const [pubVersion, setPubVersion] = useState("1.0.0");
  const [pubTags, setPubTags] = useState("");
  const [pubPublished, setPubPublished] = useState(true);
  const [pubSubmitting, setPubSubmitting] = useState(false);
  const [pubError, setPubError] = useState("");

  // Import JSON modal (ADMIN/OWNER)
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [importJsonText, setImportJsonText] = useState("");
  const [importPublished, setImportPublished] = useState(true);
  const [importSubmitting, setImportSubmitting] = useState(false);
  const [importError, setImportError] = useState("");

  const isAdmin = userRole === "ADMIN" || userRole === "OWNER";
  const isViewer = userRole === "VIEWER";

  // Detect active org role safely without breaking MEMBER / VIEWER (INC-014)
  useEffect(() => {
    let active = true;
    const resolveRole = async () => {
      const jwtRole = decodeJwtRole(tokens.accessToken);
      if (jwtRole) {
        if (active) setUserRole(jwtRole);
        return;
      }
      try {
        const members = await api.listMembers();
        if (!active) return;
        const me = members.find((m) => m.user_id === user?.id || m.user_email === user?.email);
        if (me) setUserRole(me.role);
      } catch (e: unknown) {
        if (!active) return;
        if (e instanceof ApiError && e.status === 403) {
          setUserRole("VIEWER");
        }
      }
    };
    void resolveRole();
    return () => {
      active = false;
    };
  }, [tokens.accessToken, user?.email, user?.id, currentOrganization?.id]);

  const loadCatalog = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const params = {
        category: category || undefined,
        search: search.trim() || undefined,
        source: sourceFilter,
        include_unpublished: isAdmin && showUnpublished ? true : undefined,
      };
      let data: MarketplaceTemplate[];
      try {
        data = await api.listMarketplaceTemplates(params);
      } catch (e: unknown) {
        if (e instanceof ApiError && e.status === 403 && params.include_unpublished) {
          data = await api.listMarketplaceTemplates({
            ...params,
            include_unpublished: undefined,
          });
        } else {
          throw e;
        }
      }
      setTemplates(data || []);
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setError("No tienes permisos suficientes para esta operación en la organización.");
      } else {
        setError(e instanceof Error ? e.message : "Error cargando el marketplace de flujos");
      }
    } finally {
      setLoading(false);
    }
  }, [category, isAdmin, search, showUnpublished, sourceFilter]);

  useEffect(() => {
    setError("");
    setNotice("");
    setPreviewError("");
    setConfirmDeleteId(null);
    setPreviewTemplate(null);
    setExportBundle(null);
    setPublishModalOpen(false);
    setImportModalOpen(false);
  }, [currentOrganization?.id]);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog, currentOrganization?.id]);

  const openPublishModal = async () => {
    setPubError("");
    setPubCategory("custom");
    setPubVersion("1.0.0");
    setPubTags("");
    setPubPublished(true);
    setPublishModalOpen(true);
    try {
      const wfs = await api.listWorkflows();
      setWorkflows(wfs || []);
      if (wfs.length > 0) {
        const first = wfs[0];
        setSelectedWorkflowId(first.id);
        setPubName(first.name);
        setPubSlug(slugifyName(first.name));
        setPubSlugTouched(false);
        setPubDescription(first.description ?? "");
      } else {
        setSelectedWorkflowId("");
        setPubName("");
        setPubSlug("");
        setPubDescription("");
      }
    } catch (e: unknown) {
      setPubError(e instanceof Error ? e.message : "No se pudieron cargar los flujos");
    }
  };

  const handleWorkflowSelection = (wfId: string) => {
    setSelectedWorkflowId(wfId);
    const wf = workflows.find((w) => w.id === wfId);
    if (!wf) return;
    setPubName(wf.name);
    if (!pubSlugTouched) {
      setPubSlug(slugifyName(wf.name));
    }
    setPubDescription(wf.description ?? "");
  };

  const handlePublishSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedWorkflowId) {
      setPubError("Selecciona un flujo existente para publicar.");
      return;
    }
    setPubSubmitting(true);
    setPubError("");
    setNotice("");
    try {
      const tags = pubTags
        .split(",")
        .map((t) => t.trim().toLowerCase())
        .filter(Boolean);
      const created = await api.publishWorkflowToMarketplace(selectedWorkflowId, {
        name: pubName.trim() || undefined,
        slug: pubSlug.trim() || undefined,
        description: pubDescription.trim(),
        category: pubCategory,
        version: pubVersion.trim() || "1.0.0",
        tags,
        is_published: pubPublished,
      });
      setPublishModalOpen(false);
      setNotice(`Plantilla "${created.name}" (${created.version}) publicada en el catálogo.`);
      await loadCatalog();
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setPubError("Solo los roles ADMIN u OWNER pueden publicar plantillas.");
      } else {
        setPubError(e instanceof Error ? e.message : "Error publicando plantilla");
      }
    } finally {
      setPubSubmitting(false);
    }
  };

  const handleInstall = async (
    tpl: MarketplaceTemplate,
    customName?: string,
    fromPreview = false,
  ) => {
    setInstallingRef(tpl.template_ref);
    if (fromPreview) {
      setPreviewError("");
    } else {
      setError("");
    }
    setNotice("");
    try {
      const wf = await api.installMarketplaceTemplate(
        tpl.template_ref,
        customName?.trim() ? { name: customName.trim() } : undefined,
      );
      router.push(`/workflows/${wf.id}`);
    } catch (e: unknown) {
      const message =
        e instanceof ApiError && e.status === 429
          ? `Cuota de workflows activos alcanzada (429): ${e.message}. Ajusta el límite en Configuración → Observabilidad o mejora el plan.`
          : e instanceof ApiError && e.status === 403
            ? "Tu rol actual (VIEWER) no permite instalar nuevos workflows."
            : e instanceof Error
              ? e.message
              : "No se pudo instalar la plantilla";
      if (fromPreview) {
        setPreviewError(message);
      } else {
        setError(message);
      }
    } finally {
      setInstallingRef(null);
    }
  };

  const handleExport = async (tpl: MarketplaceTemplate) => {
    setPreviewTemplate(tpl);
    setCustomInstallName(tpl.name);
    setExportBundle(null);
    setExportLoading(true);
    setPreviewError("");
    setCopiedJson(false);
    setError("");
    try {
      const bundle = await api.exportMarketplaceTemplate(tpl.template_ref);
      setExportBundle(bundle);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Error exportando la plantilla JSON");
      setPreviewTemplate(null);
    } finally {
      setExportLoading(false);
    }
  };

  const handleDownloadJson = () => {
    if (!exportBundle || !previewTemplate) return;
    const json = JSON.stringify(exportBundle, null, 2);
    const blob = new Blob([json], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${previewTemplate.slug || "template"}.marketplace.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const handleCopyJson = async () => {
    if (!exportBundle) return;
    try {
      await navigator.clipboard.writeText(JSON.stringify(exportBundle, null, 2));
      setCopiedJson(true);
    } catch {
      setCopiedJson(false);
    }
  };

  const handleImportFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const input = e.target;
    const file = input.files?.[0];
    if (!file) return;
    setImportError("");
    try {
      if (file.size > 512 * 1024) {
        setImportError("El archivo JSON excede el límite máximo permitido de 512 KiB.");
        return;
      }
      const text = await file.text();
      setImportJsonText(text);
    } finally {
      input.value = "";
    }
  };

  const handleImportSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setImportError("");
    setNotice("");

    let parsed: unknown;
    try {
      parsed = JSON.parse(importJsonText);
    } catch {
      setImportError("El contenido no es un JSON válido.");
      return;
    }

    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
      setImportError(
        "El JSON importado debe ser un objeto válido con 'schema_version' y 'template'.",
      );
      return;
    }

    const bundle = parsed as Record<string, unknown>;
    if (bundle.schema_version !== "1.0") {
      setImportError("Versión de esquema no soportada: 'schema_version' debe ser '1.0'.");
      return;
    }
    if (
      typeof bundle.template !== "object" ||
      bundle.template === null ||
      Array.isArray(bundle.template)
    ) {
      setImportError("El campo 'template' debe ser un objeto JSON válido.");
      return;
    }

    setImportSubmitting(true);
    try {
      const imported = await api.importMarketplaceTemplate({
        schema_version: "1.0",
        exported_at: typeof bundle.exported_at === "string" ? bundle.exported_at : undefined,
        template: bundle.template as Record<string, unknown>,
        is_published: importPublished,
      });
      setImportModalOpen(false);
      setImportJsonText("");
      setNotice(`Plantilla "${imported.name}" importada en la organización.`);
      await loadCatalog();
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setImportError("Solo los roles ADMIN u OWNER pueden importar plantillas.");
      } else {
        setImportError(e instanceof Error ? e.message : "Error importando el JSON");
      }
    } finally {
      setImportSubmitting(false);
    }
  };

  const handleTogglePublished = async (tpl: MarketplaceTemplate) => {
    if (!tpl.id) return;
    setTogglingId(tpl.id);
    setError("");
    setNotice("");
    try {
      const updated = await api.updateMarketplaceTemplate(tpl.id, {
        is_published: !tpl.is_published,
      });
      setNotice(
        updated.is_published
          ? `Plantilla "${updated.name}" publicada en el catálogo.`
          : `Plantilla "${updated.name}" movida a borrador.`,
      );
      await loadCatalog();
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setError("Solo ADMIN u OWNER pueden cambiar el estado de publicación.");
      } else {
        setError(e instanceof Error ? e.message : "Error actualizando plantilla");
      }
    } finally {
      setTogglingId(null);
    }
  };

  const handleDelete = async (tpl: MarketplaceTemplate) => {
    if (!tpl.id) return;
    setDeletingId(tpl.id);
    setError("");
    setNotice("");
    try {
      await api.deleteMarketplaceTemplate(tpl.id);
      setConfirmDeleteId(null);
      setNotice(`Plantilla "${tpl.name}" eliminada.`);
      await loadCatalog();
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 403) {
        setError("Solo ADMIN u OWNER pueden eliminar plantillas de la organización.");
      } else {
        setError(e instanceof Error ? e.message : "Error eliminando plantilla");
      }
    } finally {
      setDeletingId(null);
    }
  };

  const stats = useMemo(() => {
    const systemCount = templates.filter((t) => t.source === "system").length;
    const orgCount = templates.filter((t) => t.source === "organization").length;
    const totalInstalls = templates.reduce((acc, t) => acc + (t.install_count || 0), 0);
    return { systemCount, orgCount, totalInstalls };
  }, [templates]);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-[0.12em] text-accent-cyan">
            <Link
              href="/workflows"
              className="inline-flex items-center gap-1 text-slate-400 hover:text-slate-100 transition-colors"
            >
              <ArrowLeft className="h-3.5 w-3.5" /> Flujos
            </Link>
            <span className="text-slate-700">/</span>
            <span>Marketplace</span>
          </div>
          <h1 className="font-display text-2xl font-bold tracking-tight text-slate-100 flex items-center gap-2.5">
            <Store className="h-6 w-6 text-accent-cyan" />
            Marketplace de Plantillas
          </h1>
          <p className="text-sm text-slate-400 max-w-2xl">
            Clona flujos DAG validados del sistema o reutiliza plantillas versionadas de tu
            organización con exportación e importación JSON portable.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={() => void loadCatalog()}
            className="inline-flex items-center gap-2 rounded-xl border border-line bg-surface-raised px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-surface-overlay transition-colors"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Actualizar
          </button>

          {isAdmin ? (
            <>
              <button
                type="button"
                onClick={() => {
                  setImportError("");
                  setImportModalOpen(true);
                }}
                className="inline-flex items-center gap-2 rounded-xl border border-line bg-surface-raised px-3.5 py-2 text-xs font-medium text-slate-200 hover:border-accent-cyan/50 hover:bg-surface-overlay transition-colors"
              >
                <Upload className="h-3.5 w-3.5 text-accent-cyan" /> Importar JSON
              </button>
              <button
                type="button"
                onClick={() => void openPublishModal()}
                className="inline-flex items-center gap-2 rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-white hover:bg-accent-hover shadow-glow transition-colors"
              >
                <Plus className="h-3.5 w-3.5" /> Publicar desde flujo
              </button>
            </>
          ) : (
            <span className="inline-flex items-center gap-1.5 rounded-xl border border-line/80 bg-surface-raised/80 px-3 py-2 text-xs text-slate-400">
              <Lock className="h-3.5 w-3.5 text-slate-500" />
              Publicación reservada a ADMIN/OWNER
            </span>
          )}
        </div>
      </div>

      {/* Summary Bar */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <Card className="p-4 flex items-center justify-between">
          <div>
            <p className="text-xs font-mono uppercase tracking-[0.1em] text-slate-500">
              Catálogo visible
            </p>
            <p className="font-display text-2xl font-bold text-slate-100 mt-1">
              {templates.length}
            </p>
          </div>
          <Layers className="h-5 w-5 text-accent-cyan" />
        </Card>
        <Card className="p-4 flex items-center justify-between">
          <div>
            <p className="text-xs font-mono uppercase tracking-[0.1em] text-slate-500">
              Organización / Sistema
            </p>
            <p className="font-display text-2xl font-bold text-slate-100 mt-1">
              {stats.orgCount} <span className="text-slate-600">/</span> {stats.systemCount}
            </p>
          </div>
          <Sparkles className="h-5 w-5 text-indigo-400" />
        </Card>
        <Card className="p-4 flex items-center justify-between">
          <div>
            <p className="text-xs font-mono uppercase tracking-[0.1em] text-slate-500">
              Instalaciones org
            </p>
            <p className="font-display text-2xl font-bold text-slate-100 mt-1">
              {stats.totalInstalls}
            </p>
          </div>
          <FileCode2 className="h-5 w-5 text-emerald-400" />
        </Card>
      </div>

      {/* Banners */}
      {error && (
        <div
          role="alert"
          className="flex items-start gap-3 rounded-xl border border-rose-500/40 bg-rose-500/10 p-3.5 text-sm text-rose-200"
        >
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-rose-400" />
          <span className="flex-1">{error}</span>
          <button
            type="button"
            onClick={() => setError("")}
            aria-label="Cerrar error"
            className="text-rose-300 hover:text-rose-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {notice && (
        <div
          role="status"
          className="flex items-start gap-3 rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3.5 text-sm text-emerald-200"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5 text-emerald-400" />
          <span className="flex-1">{notice}</span>
          <button
            type="button"
            onClick={() => setNotice("")}
            aria-label="Cerrar aviso"
            className="text-emerald-300 hover:text-emerald-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Filter toolbar */}
      <Card className="p-4">
        <div className="flex flex-col lg:flex-row lg:items-center gap-3">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Buscar plantilla por nombre, slug, descripción o etiqueta…"
              aria-label="Buscar plantillas"
              className="w-full rounded-xl border border-line bg-surface pl-9 pr-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-accent-cyan/70 focus:outline-none focus:ring-2 focus:ring-accent-cyan/20"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <div className="inline-flex rounded-xl border border-line bg-surface p-1">
              {SOURCE_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => setSourceFilter(opt.value)}
                  className={`rounded-lg px-3 py-1 text-xs font-medium transition-colors ${
                    sourceFilter === opt.value
                      ? "bg-accent text-white"
                      : "text-slate-400 hover:text-slate-100"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <select
              aria-label="Filtrar por categoría"
              value={category}
              onChange={(e) => setCategory(e.target.value as "" | MarketplaceCategory)}
              className="rounded-xl border border-line bg-surface px-3 py-2 text-xs text-slate-200 focus:border-accent-cyan/70 focus:outline-none"
            >
              {CATEGORIES.map((c) => (
                <option key={c.value || "all"} value={c.value}>
                  {c.label}
                </option>
              ))}
            </select>

            {isAdmin && (
              <label className="inline-flex items-center gap-2 rounded-xl border border-line bg-surface px-3 py-2 text-xs text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={showUnpublished}
                  onChange={(e) => setShowUnpublished(e.target.checked)}
                  className="rounded border-line bg-surface-raised text-accent focus:ring-accent"
                />
                Incluir borradores
              </label>
            )}
          </div>
        </div>
      </Card>

      {/* Catalog grid */}
      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
          {[0, 1, 2].map((idx) => (
            <Card key={idx} className="p-5 h-60 animate-pulse bg-surface-raised/60" />
          ))}
        </div>
      ) : templates.length === 0 ? (
        <Card className="p-10 text-center space-y-2">
          <Store className="h-8 w-8 text-slate-500 mx-auto" />
          <h2 className="font-display text-base font-semibold text-slate-200">
            No se encontraron plantillas
          </h2>
          <p className="text-sm text-slate-400">
            Ajusta los filtros de búsqueda o publica un flujo existente de tu organización.
          </p>
        </Card>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
          {templates.map((tpl) => {
            const isSystem = tpl.source === "system";
            const nodeCount = tpl.definition?.nodes?.length ?? 0;
            const categoryLabel = MARKETPLACE_CATEGORY_LABELS[tpl.category] ?? tpl.category;
            return (
              <Card
                key={tpl.template_ref}
                className="p-5 flex flex-col justify-between gap-4 hover:border-slate-600/80 transition-colors"
              >
                <div className="space-y-3">
                  {/* Top metadata row */}
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span
                        className={`inline-flex items-center rounded-md px-2 py-0.5 text-[11px] font-mono uppercase tracking-wider border ${
                          isSystem
                            ? "border-sky-500/30 bg-sky-500/10 text-sky-300"
                            : "border-indigo-500/30 bg-indigo-500/10 text-indigo-300"
                        }`}
                      >
                        {isSystem ? "Sistema" : "Organización"}
                      </span>
                      <span className="inline-flex items-center rounded-md border border-line bg-surface px-2 py-0.5 text-[11px] font-medium text-slate-300">
                        {categoryLabel}
                      </span>
                      {!tpl.is_published && (
                        <span className="inline-flex items-center rounded-md border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-300">
                          Borrador
                        </span>
                      )}
                    </div>
                    <span className="font-mono text-xs text-slate-400">v{tpl.version}</span>
                  </div>

                  {/* Title & slug */}
                  <div>
                    <h2 className="font-display text-base font-semibold text-slate-100 leading-snug">
                      {tpl.name}
                    </h2>
                    <p className="font-mono text-[11px] text-slate-500 mt-0.5 truncate">
                      {tpl.slug}
                    </p>
                  </div>

                  <p className="text-xs text-slate-400 leading-relaxed line-clamp-3">
                    {tpl.description || "Plantilla lista para clonar en tu espacio de flujos."}
                  </p>

                  {/* Integrations + DAG info */}
                  <div className="flex flex-wrap items-center gap-1.5 pt-1">
                    <span className="rounded-md bg-surface px-2 py-0.5 text-[11px] text-slate-400 border border-line/70">
                      {nodeCount} {nodeCount === 1 ? "nodo" : "nodos"} · {tpl.trigger_type}
                    </span>
                    {tpl.required_integrations.map((prov) => (
                      <span
                        key={prov}
                        className="rounded-md border border-emerald-500/25 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-mono text-emerald-300"
                      >
                        {prov}
                      </span>
                    ))}
                  </div>

                  {tpl.tags.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {tpl.tags.slice(0, 4).map((tag) => (
                        <span
                          key={tag}
                          className="rounded-md bg-surface-overlay/70 px-2 py-0.5 text-[11px] text-slate-400"
                        >
                          #{tag}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                {/* Footer actions */}
                <div className="pt-3 border-t border-line/70 space-y-2.5">
                  <div className="flex items-center justify-between text-xs text-slate-500">
                    <span>
                      {isSystem
                        ? "Plantilla oficial (solo lectura)"
                        : `${tpl.install_count} ${tpl.install_count === 1 ? "instalación" : "instalaciones"}`}
                    </span>
                    <button
                      type="button"
                      onClick={() => void handleExport(tpl)}
                      className="inline-flex items-center gap-1 text-slate-300 hover:text-accent-cyan transition-colors"
                    >
                      <Download className="h-3.5 w-3.5" /> Exportar JSON
                    </button>
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={isViewer || installingRef === tpl.template_ref}
                      onClick={() => void handleInstall(tpl)}
                      title={
                        isViewer
                          ? "Los observadores (VIEWER) no pueden instalar workflows"
                          : "Clonar esta plantilla como un workflow activo"
                      }
                      className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-xl bg-accent px-3 py-2 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      {installingRef === tpl.template_ref ? "Instalando…" : "Instalar flujo"}
                    </button>

                    {!isSystem && isAdmin && tpl.id && (
                      <>
                        <button
                          type="button"
                          disabled={togglingId === tpl.id}
                          onClick={() => void handleTogglePublished(tpl)}
                          title={tpl.is_published ? "Mover a borrador" : "Publicar plantilla"}
                          aria-label={tpl.is_published ? "Mover a borrador" : "Publicar plantilla"}
                          className="rounded-xl border border-line bg-surface p-2 text-slate-300 hover:bg-surface-overlay transition-colors disabled:opacity-50"
                        >
                          {tpl.is_published ? (
                            <EyeOff className="h-3.5 w-3.5" />
                          ) : (
                            <Eye className="h-3.5 w-3.5 text-emerald-400" />
                          )}
                        </button>

                        {confirmDeleteId === tpl.id ? (
                          <button
                            type="button"
                            disabled={deletingId === tpl.id}
                            onClick={() => void handleDelete(tpl)}
                            className="rounded-xl border border-rose-500/60 bg-rose-500/20 px-2.5 py-2 text-xs font-medium text-rose-200 hover:bg-rose-500/30 transition-colors"
                          >
                            {deletingId === tpl.id ? "…" : "Confirmar"}
                          </button>
                        ) : (
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(tpl.id)}
                            title="Eliminar plantilla"
                            aria-label="Eliminar plantilla"
                            className="rounded-xl border border-line bg-surface p-2 text-slate-400 hover:border-rose-500/50 hover:text-rose-300 transition-colors"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </>
                    )}
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {/* Modal: Publish from Workflow */}
      {publishModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 backdrop-blur-sm p-4">
          <Card className="w-full max-w-lg p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="font-display text-lg font-semibold text-slate-100">
                Publicar flujo como plantilla
              </h2>
              <button
                type="button"
                onClick={() => setPublishModalOpen(false)}
                aria-label="Cerrar modal"
                className="text-slate-400 hover:text-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {pubError && (
              <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
                {pubError}
              </div>
            )}

            <form onSubmit={handlePublishSubmit} className="space-y-3">
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">
                  Flujo origen
                </label>
                <select
                  value={selectedWorkflowId}
                  onChange={(e) => handleWorkflowSelection(e.target.value)}
                  className="w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm text-slate-100"
                >
                  {workflows.length === 0 ? (
                    <option value="">No hay flujos en la organización</option>
                  ) : (
                    workflows.map((wf) => (
                      <option key={wf.id} value={wf.id}>
                        {wf.name} ({wf.definition?.nodes?.length ?? 0} nodos)
                      </option>
                    ))
                  )}
                </select>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">Nombre</label>
                  <input
                    type="text"
                    required
                    value={pubName}
                    onChange={(e) => {
                      setPubName(e.target.value);
                      if (!pubSlugTouched) setPubSlug(slugifyName(e.target.value));
                    }}
                    className="w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm text-slate-100"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Slug único
                  </label>
                  <input
                    type="text"
                    required
                    pattern="^[a-z0-9][a-z0-9-]*[a-z0-9]$"
                    value={pubSlug}
                    onChange={(e) => {
                      setPubSlugTouched(true);
                      setPubSlug(e.target.value.toLowerCase());
                    }}
                    placeholder="mi-plantilla-ops"
                    className="w-full rounded-xl border border-line bg-surface px-3 py-2 font-mono text-xs text-slate-100"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">Categoría</label>
                  <select
                    value={pubCategory}
                    onChange={(e) => setPubCategory(e.target.value as MarketplaceCategory)}
                    className="w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm text-slate-100"
                  >
                    {CATEGORIES.filter((c) => c.value !== "").map((c) => (
                      <option key={c.value} value={c.value}>
                        {c.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Versión semver
                  </label>
                  <input
                    type="text"
                    required
                    value={pubVersion}
                    onChange={(e) => setPubVersion(e.target.value)}
                    placeholder="1.0.0"
                    className="w-full rounded-xl border border-line bg-surface px-3 py-2 font-mono text-xs text-slate-100"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Descripción</label>
                <textarea
                  rows={2}
                  value={pubDescription}
                  onChange={(e) => setPubDescription(e.target.value)}
                  className="w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm text-slate-100"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">
                  Etiquetas (separadas por coma)
                </label>
                <input
                  type="text"
                  value={pubTags}
                  onChange={(e) => setPubTags(e.target.value)}
                  placeholder="ops, linear, triage"
                  className="w-full rounded-xl border border-line bg-surface px-3 py-2 text-xs text-slate-100"
                />
              </div>

              <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={pubPublished}
                  onChange={(e) => setPubPublished(e.target.checked)}
                />
                Publicar inmediatamente para todos los miembros de la organización
              </label>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setPublishModalOpen(false)}
                  className="rounded-xl border border-line px-4 py-2 text-xs font-medium text-slate-300 hover:bg-surface-overlay"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={pubSubmitting || !selectedWorkflowId}
                  className="rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
                >
                  {pubSubmitting ? "Publicando…" : "Publicar plantilla"}
                </button>
              </div>
            </form>
          </Card>
        </div>
      )}

      {/* Modal: Import JSON */}
      {importModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 backdrop-blur-sm p-4">
          <Card className="w-full max-w-xl p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="font-display text-lg font-semibold text-slate-100">
                Importar plantilla JSON (v1.0)
              </h2>
              <button
                type="button"
                onClick={() => setImportModalOpen(false)}
                aria-label="Cerrar modal"
                className="text-slate-400 hover:text-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {importError && (
              <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
                {importError}
              </div>
            )}

            <form onSubmit={handleImportSubmit} className="space-y-3">
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">
                  Cargar archivo .json (opcional)
                </label>
                <input
                  type="file"
                  accept=".json,application/json"
                  onChange={(e) => void handleImportFile(e)}
                  className="block w-full text-xs text-slate-300 file:mr-3 file:rounded-lg file:border file:border-line file:bg-surface file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-slate-200 hover:file:bg-surface-overlay"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">
                  Bundle JSON (`schema_version: &quot;1.0&quot;`)
                </label>
                <textarea
                  required
                  rows={10}
                  value={importJsonText}
                  onChange={(e) => setImportJsonText(e.target.value)}
                  placeholder='{"schema_version": "1.0", "template": {"slug": "mi-flujo", "name": "Mi Flujo", "category": "operations", "definition": {"nodes": [...], "edges": [...]}}}'
                  className="w-full rounded-xl border border-line bg-surface p-3 font-mono text-xs text-slate-100"
                />
              </div>

              <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={importPublished}
                  onChange={(e) => setImportPublished(e.target.checked)}
                />
                Publicar inmediatamente tras validar DAG y secretos
              </label>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setImportModalOpen(false)}
                  className="rounded-xl border border-line px-4 py-2 text-xs font-medium text-slate-300 hover:bg-surface-overlay"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={importSubmitting}
                  className="rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
                >
                  {importSubmitting ? "Validando e importando…" : "Importar plantilla"}
                </button>
              </div>
            </form>
          </Card>
        </div>
      )}

      {/* Modal: Export JSON / Install preview */}
      {previewTemplate && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 backdrop-blur-sm p-4">
          <Card className="w-full max-w-2xl p-6 space-y-4">
            <div className="flex items-center justify-between gap-3">
              <div>
                <h2 className="font-display text-lg font-semibold text-slate-100">
                  {previewTemplate.name}
                </h2>
                <p className="font-mono text-xs text-slate-400">
                  {previewTemplate.slug} · v{previewTemplate.version}
                </p>
              </div>
              <button
                type="button"
                onClick={() => {
                  setPreviewTemplate(null);
                  setPreviewError("");
                }}
                aria-label="Cerrar vista previa"
                className="text-slate-400 hover:text-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {previewError && (
              <div
                role="alert"
                className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200"
              >
                {previewError}
              </div>
            )}

            {exportLoading ? (
              <div className="py-8 text-center text-xs text-slate-400">
                Generando bundle JSON portable…
              </div>
            ) : (
              exportBundle && (
                <pre className="max-h-72 overflow-auto rounded-xl border border-line bg-surface p-3 font-mono text-[11px] text-slate-200">
                  {JSON.stringify(exportBundle, null, 2)}
                </pre>
              )
            )}

            <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-line/70">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={!exportBundle}
                  onClick={() => void handleCopyJson()}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-surface px-3 py-2 text-xs font-medium text-slate-200 hover:bg-surface-overlay disabled:opacity-50"
                >
                  <Copy className="h-3.5 w-3.5" />
                  {copiedJson ? "Copiado" : "Copiar JSON"}
                </button>
                <button
                  type="button"
                  disabled={!exportBundle}
                  onClick={handleDownloadJson}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-surface px-3 py-2 text-xs font-medium text-slate-200 hover:bg-surface-overlay disabled:opacity-50"
                >
                  <Download className="h-3.5 w-3.5 text-accent-cyan" /> Descargar .json
                </button>
              </div>

              {!isViewer && (
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={customInstallName}
                    onChange={(e) => setCustomInstallName(e.target.value)}
                    placeholder="Nombre del nuevo flujo"
                    className="rounded-xl border border-line bg-surface px-3 py-2 text-xs text-slate-100 w-48"
                  />
                  <button
                    type="button"
                    disabled={installingRef === previewTemplate.template_ref}
                    onClick={() => void handleInstall(previewTemplate, customInstallName, true)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
                  >
                    <Plus className="h-3.5 w-3.5" /> Instalar flujo
                  </button>
                </div>
              )}
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
