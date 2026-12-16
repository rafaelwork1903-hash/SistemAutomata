"""Internal Workflow Marketplace service (Fase 3C).

Provides a unified catalog combining read-only built-in system templates with
tenant-scoped ``WorkflowTemplate`` records persisted under PostgreSQL RLS.
Enforces acyclic DAG validation, strict secret stripping/rejection inside node
configs, quota checks (``active_workflows``) on install, portable JSON
export/import bundles, and immutable audit logging.
"""

from __future__ import annotations

import copy
import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    TEMPLATE_CATEGORIES,
    TRIGGER_TYPES,
    TemplateCategory,
    Workflow,
    WorkflowTemplate,
)
from app.schemas.workflow import WorkflowDefinition
from app.services.audit_service import record_audit
from app.services.quota_service import QuotaService
from app.workflows.templates import TEMPLATES

SCHEMA_VERSION = "1.0"
MAX_IMPORT_BUNDLE_BYTES = 512 * 1024  # 512 KiB

SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?$")

FORBIDDEN_SECRET_KEYS: frozenset[str] = frozenset(
    {
        "secret",
        "secret_envelope",
        "client_secret",
        "client_secret_envelope",
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "password",
        "passwd",
        "private_key",
        "signing_secret",
        "webhook_secret",
        "bearer_token",
        "auth_token",
    }
)
FORBIDDEN_SECRET_SUFFIXES: tuple[str, ...] = (
    "_secret",
    "_api_key",
    "_apikey",
    "_access_token",
    "_refresh_token",
    "_password",
    "_passwd",
    "_private_key",
    "_envelope",
)
_INLINE_CREDENTIAL_PREFIXES: tuple[str, ...] = (
    "sk-",
    "sk_live_",
    "sk_test_",
    "ghp_",
    "gho_",
    "ghs_",
    "github_pat_",
    "xoxb-",
    "xoxp-",
    "lin_api_",
    "whsec_",
)

SYSTEM_TEMPLATE_METADATA: dict[str, dict[str, Any]] = {
    "incident_to_linear": {
        "category": TemplateCategory.ALERTS.value,
        "tags": ["alerts", "linear", "slack", "incident"],
        "version": "1.0.0",
        "required_integrations": ["linear", "slack"],
    },
    "daily_standup_notify": {
        "category": TemplateCategory.OPERATIONS.value,
        "tags": ["standup", "schedule", "slack", "notifications"],
        "version": "1.0.0",
        "required_integrations": ["slack"],
    },
    "webhook_to_slack": {
        "category": TemplateCategory.ALERTS.value,
        "tags": ["webhook", "slack", "transform"],
        "version": "1.0.0",
        "required_integrations": ["slack"],
    },
    "pr_review_agent": {
        "category": TemplateCategory.ENGINEERING.value,
        "tags": ["github", "ai-agent", "pull-request"],
        "version": "1.0.0",
        "required_integrations": ["github", "linear"],
    },
}

_NODE_INTEGRATION_MAP: dict[str, str] = {
    "linear_action": "linear",
    "slack_message": "slack",
    "odoo_action": "odoo",
    "agent_task": "linear",
    "sandbox_exec": "github",
}


class MarketplaceError(Exception):
    """Base error raised by MarketplaceService."""


class MarketplaceValidationError(MarketplaceError, ValueError):
    """Raised when template payload, slug, DAG, secrets, or bundle is invalid."""


class MarketplaceNotFoundError(MarketplaceError):
    """Raised when a requested template or source workflow does not exist in tenant."""


class MarketplaceConflictError(MarketplaceError):
    """Raised when a slug already exists in the organization."""


class MarketplaceForbiddenError(MarketplaceError):
    """Raised when an operation is forbidden (e.g., mutating read-only system templates)."""


def validate_slug(raw_slug: str) -> str:
    slug = (raw_slug or "").strip()
    if len(slug) < 2 or len(slug) > 80 or not SLUG_RE.match(slug):
        raise MarketplaceValidationError(
            "Slug must be 2-80 chars of lowercase letters, digits, or hyphens "
            "(matching ^[a-z0-9][a-z0-9-]*[a-z0-9]$)"
        )
    return slug


def slugify_name(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    if len(cleaned) < 2:
        cleaned = f"tpl-{uuid.uuid4().hex[:8]}"
    return cleaned[:80].strip("-") or f"tpl-{uuid.uuid4().hex[:8]}"


def validate_version(raw_version: str) -> str:
    version = (raw_version or "").strip()
    if not version or len(version) > 32 or not SEMVER_RE.match(version):
        raise MarketplaceValidationError(
            "Version must follow semantic versioning (e.g. '1.0.0')"
        )
    return version


def validate_category(raw_category: str) -> str:
    category = (raw_category or "").strip().lower()
    if category not in TEMPLATE_CATEGORIES:
        allowed = ", ".join(TEMPLATE_CATEGORIES)
        raise MarketplaceValidationError(f"Unsupported category {raw_category!r}; use {allowed}")
    return category


def validate_trigger_type(raw_trigger_type: str) -> str:
    trigger_type = (raw_trigger_type or "").strip().lower()
    if trigger_type not in TRIGGER_TYPES:
        allowed = ", ".join(TRIGGER_TYPES)
        raise MarketplaceValidationError(
            f"Unsupported trigger_type {raw_trigger_type!r}; use {allowed}"
        )
    return trigger_type


def normalize_string_list(values: list[str] | None, *, max_items: int = 20) -> list[str]:
    if not values:
        return []
    if not isinstance(values, list):
        raise MarketplaceValidationError("Expected a list of strings")
    seen: set[str] = set()
    normalized: list[str] = []
    for raw in values:
        if not isinstance(raw, str):
            raise MarketplaceValidationError("List items must be strings")
        item = raw.strip().lower()
        if not item or len(item) > 48:
            continue
        if item not in seen:
            seen.add(item)
            normalized.append(item)
        if len(normalized) >= max_items:
            break
    return normalized


def _is_forbidden_key(key: str) -> bool:
    normalized = key.strip().lower()
    if normalized in FORBIDDEN_SECRET_KEYS:
        return True
    return normalized.endswith(FORBIDDEN_SECRET_SUFFIXES)


def _is_template_placeholder(value: str) -> bool:
    stripped = value.strip()
    return stripped.startswith("{{") and stripped.endswith("}}")


def validate_no_embedded_secrets(obj: Any, path: str = "definition") -> None:
    """Reject any embedded secret keys or literal token strings inside a template definition."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            key_str = str(key)
            child_path = f"{path}.{key_str}"
            if _is_forbidden_key(key_str):
                raise MarketplaceValidationError(
                    f"Embedded secret key '{key_str}' is forbidden in templates ({child_path})"
                )
            if key_str.strip().lower() == "authorization" and isinstance(value, str):
                trimmed = value.strip()
                if trimmed and not _is_template_placeholder(trimmed):
                    if trimmed.lower().startswith(("bearer ", "basic ", "token ")):
                        raise MarketplaceValidationError(
                            f"Embedded authorization credential is forbidden ({child_path})"
                        )
            validate_no_embedded_secrets(value, child_path)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            validate_no_embedded_secrets(item, f"{path}[{idx}]")
    elif isinstance(obj, str):
        trimmed = obj.strip()
        if trimmed and not _is_template_placeholder(trimmed):
            lowered = trimmed.lower()
            if lowered.startswith(_INLINE_CREDENTIAL_PREFIXES):
                raise MarketplaceValidationError(
                    f"Embedded credential token detected in template definition ({path})"
                )


def validate_dag_definition(definition: dict[str, Any]) -> dict[str, Any]:
    """Validate acyclic WorkflowDefinition structure and reject embedded secrets."""
    if not isinstance(definition, dict):
        raise MarketplaceValidationError("Template definition must be a JSON object")
    validate_no_embedded_secrets(definition)
    try:
        parsed = WorkflowDefinition.model_validate(definition)
    except Exception as exc:
        raise MarketplaceValidationError(f"Invalid workflow DAG definition: {exc}") from exc
    return copy.deepcopy(parsed.model_dump())


def infer_required_integrations(definition: dict[str, Any]) -> list[str]:
    integrations: list[str] = []
    seen: set[str] = set()
    for node in definition.get("nodes", []):
        if not isinstance(node, dict):
            continue
        provider = _NODE_INTEGRATION_MAP.get(str(node.get("type", "")))
        if provider and provider not in seen:
            seen.add(provider)
            integrations.append(provider)
    return integrations


def _serialize_system_template(key: str, raw: dict[str, Any]) -> dict[str, Any]:
    meta = SYSTEM_TEMPLATE_METADATA.get(key, {})
    definition = copy.deepcopy(raw["definition"])
    required = list(meta.get("required_integrations") or infer_required_integrations(definition))
    return {
        "template_ref": key,
        "id": None,
        "org_id": None,
        "key": key,
        "slug": key,
        "source": "system",
        "readonly": True,
        "name": raw["name"],
        "description": raw["description"],
        "category": meta.get("category", TemplateCategory.CUSTOM.value),
        "trigger_type": raw["trigger_type"],
        "tags": list(meta.get("tags", [])),
        "version": meta.get("version", "1.0.0"),
        "definition": definition,
        "required_integrations": required,
        "is_published": True,
        "install_count": 0,
        "created_by": None,
        "created_at": None,
        "updated_at": None,
    }


def _serialize_org_template(tpl: WorkflowTemplate) -> dict[str, Any]:
    return {
        "template_ref": str(tpl.id),
        "id": tpl.id,
        "org_id": tpl.org_id,
        "key": None,
        "slug": tpl.slug,
        "source": "organization",
        "readonly": False,
        "name": tpl.name,
        "description": tpl.description,
        "category": tpl.category,
        "trigger_type": tpl.trigger_type,
        "tags": list(tpl.tags or []),
        "version": tpl.version,
        "definition": copy.deepcopy(tpl.definition or {}),
        "required_integrations": list(tpl.required_integrations or []),
        "is_published": bool(tpl.is_published),
        "install_count": int(tpl.install_count or 0),
        "created_by": tpl.created_by,
        "created_at": tpl.created_at,
        "updated_at": tpl.updated_at,
    }


def _matches_filters(
    item: dict[str, Any],
    *,
    category: str | None,
    search: str | None,
) -> bool:
    if category and item["category"] != category:
        return False
    if search:
        needle = search.strip().lower()
        if needle:
            haystack = " ".join(
                [
                    str(item.get("name") or ""),
                    str(item.get("description") or ""),
                    str(item.get("slug") or ""),
                    " ".join(str(t) for t in item.get("tags", [])),
                ]
            ).lower()
            if needle not in haystack:
                return False
    return True


class MarketplaceService:
    """Tenant-scoped service managing system + organization workflow templates."""

    def __init__(self, session: AsyncSession, org_id: uuid.UUID | None = None) -> None:
        self.session = session
        self.org_id = org_id

    def _resolve_org_id(self, org_id: uuid.UUID | None) -> uuid.UUID:
        if org_id is not None and self.org_id is not None and org_id != self.org_id:
            raise MarketplaceValidationError("Organization ID mismatch in MarketplaceService")
        target = org_id or self.org_id
        if target is None:
            raise MarketplaceValidationError("org_id is required")
        return target

    async def _find_org_template(
        self,
        target_org_id: uuid.UUID,
        template_ref: str | uuid.UUID,
    ) -> WorkflowTemplate | None:
        if isinstance(template_ref, uuid.UUID):
            parsed_uuid: uuid.UUID | None = template_ref
            ref_str = str(template_ref)
        else:
            ref_str = str(template_ref or "").strip()
            if not ref_str:
                return None
            try:
                parsed_uuid = uuid.UUID(ref_str)
            except ValueError:
                parsed_uuid = None

        if parsed_uuid is not None:
            stmt = select(WorkflowTemplate).where(
                WorkflowTemplate.org_id == target_org_id,
                WorkflowTemplate.id == parsed_uuid,
            )
        else:
            stmt = select(WorkflowTemplate).where(
                WorkflowTemplate.org_id == target_org_id,
                WorkflowTemplate.slug == ref_str,
            )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_templates(
        self,
        org_id: uuid.UUID | None = None,
        *,
        category: str | None = None,
        search: str | None = None,
        include_system: bool = True,
        include_unpublished: bool = False,
        source: str = "all",
    ) -> list[dict[str, Any]]:
        """List unified system + organization workflow templates filtered by org_id."""
        target_org_id = self._resolve_org_id(org_id)
        normalized_category = validate_category(category) if category else None
        normalized_source = (source or "all").strip().lower()
        if normalized_source not in {"all", "system", "organization"}:
            raise MarketplaceValidationError(
                f"Invalid source filter {source!r}; use 'all', 'system', or 'organization'"
            )

        items: list[dict[str, Any]] = []

        if normalized_source in {"all", "organization"}:
            stmt = select(WorkflowTemplate).where(WorkflowTemplate.org_id == target_org_id)
            if not include_unpublished:
                stmt = stmt.where(WorkflowTemplate.is_published.is_(True))
            stmt = stmt.order_by(WorkflowTemplate.updated_at.desc(), WorkflowTemplate.name.asc())
            rows = (await self.session.execute(stmt)).scalars()
            for row in rows:
                serialized = _serialize_org_template(row)
                if _matches_filters(serialized, category=normalized_category, search=search):
                    items.append(serialized)

        if include_system and normalized_source in {"all", "system"}:
            for key, raw in TEMPLATES.items():
                serialized = _serialize_system_template(key, raw)
                if _matches_filters(serialized, category=normalized_category, search=search):
                    items.append(serialized)

        return items

    async def get_template(
        self,
        org_id: uuid.UUID | None,
        template_ref: str | uuid.UUID,
        *,
        include_unpublished: bool = False,
    ) -> dict[str, Any]:
        """Retrieve a system template by key or an org template by UUID/slug."""
        target_org_id = self._resolve_org_id(org_id)
        ref_str = str(template_ref or "").strip()
        if ref_str in TEMPLATES:
            return _serialize_system_template(ref_str, TEMPLATES[ref_str])

        tpl = await self._find_org_template(target_org_id, template_ref)
        if tpl is None or (not tpl.is_published and not include_unpublished):
            raise MarketplaceNotFoundError("Workflow template not found")
        return _serialize_org_template(tpl)

    async def create_template(
        self,
        org_id: uuid.UUID | None,
        payload: dict[str, Any],
        *,
        actor_user_id: uuid.UUID | None = None,
        audit_action: str = "marketplace.template_published",
        extra_audit_data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Validate, persist, and audit a new organization workflow template."""
        target_org_id = self._resolve_org_id(org_id)
        slug = validate_slug(str(payload.get("slug", "")))
        if slug in TEMPLATES:
            raise MarketplaceConflictError(
                f"Slug '{slug}' collides with a built-in system template key"
            )

        existing = (
            await self.session.execute(
                select(WorkflowTemplate.id).where(
                    WorkflowTemplate.org_id == target_org_id,
                    WorkflowTemplate.slug == slug,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise MarketplaceConflictError(
                f"Template with slug '{slug}' already exists in this organization"
            )

        name = str(payload.get("name") or "").strip()
        if not name or len(name) > 200:
            raise MarketplaceValidationError("Template name must be 1-200 characters")

        description = str(payload.get("description") or "").strip()
        category = validate_category(str(payload.get("category") or TemplateCategory.CUSTOM.value))
        trigger_type = validate_trigger_type(str(payload.get("trigger_type") or "manual"))
        version = validate_version(str(payload.get("version") or "1.0.0"))
        definition = validate_dag_definition(payload.get("definition") or {})
        tags = normalize_string_list(payload.get("tags"))
        raw_req = payload.get("required_integrations")
        if raw_req is None:
            required_integrations = infer_required_integrations(definition)
        else:
            required_integrations = normalize_string_list(raw_req)
        is_published = bool(payload.get("is_published", True))

        tpl = WorkflowTemplate(
            org_id=target_org_id,
            slug=slug,
            name=name,
            description=description,
            category=category,
            trigger_type=trigger_type,
            tags=list(tags),
            version=version,
            definition=copy.deepcopy(definition),
            required_integrations=list(required_integrations),
            is_published=is_published,
            install_count=0,
            created_by=actor_user_id,
        )
        self.session.add(tpl)
        await self.session.flush()

        audit_data: dict[str, Any] = {
            "slug": tpl.slug,
            "version": tpl.version,
            "category": tpl.category,
            "is_published": tpl.is_published,
        }
        if extra_audit_data:
            audit_data.update(extra_audit_data)

        await record_audit(
            self.session,
            org_id=target_org_id,
            actor_user_id=actor_user_id,
            action=audit_action,
            resource_type="workflow_template",
            resource_id=tpl.id,
            data=audit_data,
        )
        return _serialize_org_template(tpl)

    async def publish_from_workflow(
        self,
        org_id: uuid.UUID | None,
        workflow_id: uuid.UUID,
        metadata: dict[str, Any] | None = None,
        *,
        actor_user_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        """Publish an existing organization Workflow as a reusable Marketplace template."""
        target_org_id = self._resolve_org_id(org_id)
        workflow = (
            await self.session.execute(
                select(Workflow).where(
                    Workflow.id == workflow_id,
                    Workflow.org_id == target_org_id,
                )
            )
        ).scalar_one_or_none()
        if workflow is None:
            raise MarketplaceNotFoundError("Workflow not found")

        meta = dict(metadata or {})
        name = str(meta.get("name") or workflow.name).strip()
        raw_slug = meta.get("slug") or slugify_name(name)
        payload = {
            "slug": raw_slug,
            "name": name,
            "description": (
                meta["description"]
                if meta.get("description") is not None
                else (workflow.description or "")
            ),
            "category": meta.get("category") or TemplateCategory.CUSTOM.value,
            "trigger_type": workflow.trigger_type,
            "tags": meta.get("tags") or [],
            "version": meta.get("version") or "1.0.0",
            "definition": workflow.definition,
            "required_integrations": meta.get("required_integrations"),
            "is_published": meta.get("is_published", True),
        }
        return await self.create_template(
            target_org_id,
            payload,
            actor_user_id=actor_user_id,
            extra_audit_data={"source_workflow_id": str(workflow.id)},
        )

    async def update_template(
        self,
        org_id: uuid.UUID | None,
        template_id: str | uuid.UUID,
        payload: dict[str, Any],
        *,
        actor_user_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        """Update an organization template with safe top-level JSONB assignment (INC-011)."""
        target_org_id = self._resolve_org_id(org_id)
        if str(template_id) in TEMPLATES:
            raise MarketplaceForbiddenError("Built-in system templates are read-only")

        tpl = await self._find_org_template(target_org_id, template_id)
        if tpl is None:
            raise MarketplaceNotFoundError("Workflow template not found")

        changed_fields: list[str] = []

        if "name" in payload and payload["name"] is not None:
            name = str(payload["name"]).strip()
            if not name or len(name) > 200:
                raise MarketplaceValidationError("Template name must be 1-200 characters")
            tpl.name = name
            changed_fields.append("name")

        if "description" in payload and payload["description"] is not None:
            tpl.description = str(payload["description"]).strip()
            changed_fields.append("description")

        if "category" in payload and payload["category"] is not None:
            tpl.category = validate_category(str(payload["category"]))
            changed_fields.append("category")

        if "trigger_type" in payload and payload["trigger_type"] is not None:
            tpl.trigger_type = validate_trigger_type(str(payload["trigger_type"]))
            changed_fields.append("trigger_type")

        if "version" in payload and payload["version"] is not None:
            tpl.version = validate_version(str(payload["version"]))
            changed_fields.append("version")

        if "is_published" in payload and payload["is_published"] is not None:
            tpl.is_published = bool(payload["is_published"])
            changed_fields.append("is_published")

        if "tags" in payload and payload["tags"] is not None:
            # INC-011: assign a brand-new list so SQLAlchemy marks JSONB column dirty.
            tpl.tags = list(normalize_string_list(payload["tags"]))
            changed_fields.append("tags")

        if "definition" in payload and payload["definition"] is not None:
            validated_def = validate_dag_definition(payload["definition"])
            tpl.definition = copy.deepcopy(validated_def)
            changed_fields.append("definition")

        if "required_integrations" in payload and payload["required_integrations"] is not None:
            tpl.required_integrations = list(
                normalize_string_list(payload["required_integrations"])
            )
            changed_fields.append("required_integrations")

        await self.session.flush()
        await record_audit(
            self.session,
            org_id=target_org_id,
            actor_user_id=actor_user_id,
            action="marketplace.template_updated",
            resource_type="workflow_template",
            resource_id=tpl.id,
            data={"slug": tpl.slug, "version": tpl.version, "fields": changed_fields},
        )
        return _serialize_org_template(tpl)

    async def delete_template(
        self,
        org_id: uuid.UUID | None,
        template_id: str | uuid.UUID,
        *,
        actor_user_id: uuid.UUID | None = None,
    ) -> None:
        """Delete an organization template (tenant-filtered) and record AuditLog."""
        target_org_id = self._resolve_org_id(org_id)
        if str(template_id) in TEMPLATES:
            raise MarketplaceForbiddenError("Built-in system templates cannot be deleted")

        tpl = await self._find_org_template(target_org_id, template_id)
        if tpl is None:
            raise MarketplaceNotFoundError("Workflow template not found")

        # INC-013: capture scalar fields before deletion/flush.
        tpl_id = tpl.id
        tpl_slug = tpl.slug
        await self.session.delete(tpl)
        await self.session.flush()
        await record_audit(
            self.session,
            org_id=target_org_id,
            actor_user_id=actor_user_id,
            action="marketplace.template_deleted",
            resource_type="workflow_template",
            resource_id=tpl_id,
            data={"slug": tpl_slug},
        )

    async def install_template(
        self,
        org_id: uuid.UUID | None,
        template_id_or_key: str | uuid.UUID,
        *,
        name: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        allow_unpublished: bool = False,
    ) -> Workflow:
        """Install a system or organization template as an active Workflow.

        Enforces ``QuotaService.check_quota("active_workflows")`` before creating
        the workflow, increments ``install_count`` for organization templates,
        and writes an immutable ``AuditLog`` entry.
        """
        target_org_id = self._resolve_org_id(org_id)
        ref_str = str(template_id_or_key or "").strip()

        org_template_row: WorkflowTemplate | None = None
        if ref_str in TEMPLATES:
            serialized = _serialize_system_template(ref_str, TEMPLATES[ref_str])
        else:
            org_template_row = await self._find_org_template(target_org_id, template_id_or_key)
            if org_template_row is None or (
                not org_template_row.is_published and not allow_unpublished
            ):
                raise MarketplaceNotFoundError("Workflow template not found")
            serialized = _serialize_org_template(org_template_row)

        # Enforce active_workflows quota BEFORE mutating DB state.
        await QuotaService(self.session, target_org_id).check_quota("active_workflows")

        workflow_name = (name or "").strip() or str(serialized["name"])
        if len(workflow_name) > 200:
            raise MarketplaceValidationError("Workflow name must not exceed 200 characters")

        definition = validate_dag_definition(serialized["definition"])
        workflow = Workflow(
            org_id=target_org_id,
            name=workflow_name,
            description=serialized["description"],
            definition=definition,
            trigger_type=serialized["trigger_type"],
            is_active=True,
            created_by=actor_user_id,
        )
        self.session.add(workflow)

        if org_template_row is not None:
            org_template_row.install_count = int(org_template_row.install_count or 0) + 1

        await self.session.flush()
        await record_audit(
            self.session,
            org_id=target_org_id,
            actor_user_id=actor_user_id,
            action="marketplace.template_installed",
            resource_type="workflow",
            resource_id=workflow.id,
            data={
                "template_ref": serialized["template_ref"],
                "slug": serialized["slug"],
                "source": serialized["source"],
                "version": serialized["version"],
            },
        )
        return workflow

    async def export_template_json(
        self,
        org_id: uuid.UUID | None,
        template_id: str | uuid.UUID,
        *,
        include_unpublished: bool = False,
    ) -> dict[str, Any]:
        """Export a system or organization template as a portable versioned JSON bundle."""
        tpl = await self.get_template(
            org_id, template_id, include_unpublished=include_unpublished
        )
        validate_no_embedded_secrets(tpl["definition"])
        return {
            "schema_version": SCHEMA_VERSION,
            "exported_at": datetime.now(UTC).isoformat(),
            "template": {
                "slug": tpl["slug"],
                "name": tpl["name"],
                "description": tpl["description"],
                "category": tpl["category"],
                "trigger_type": tpl["trigger_type"],
                "tags": list(tpl["tags"]),
                "version": tpl["version"],
                "required_integrations": list(tpl["required_integrations"]),
                "definition": copy.deepcopy(tpl["definition"]),
            },
        }

    async def import_template_json(
        self,
        org_id: uuid.UUID | None,
        bundle: dict[str, Any],
        *,
        actor_user_id: uuid.UUID | None = None,
        is_published: bool = True,
    ) -> dict[str, Any]:
        """Validate and import a versioned JSON template bundle into the organization."""
        target_org_id = self._resolve_org_id(org_id)
        if not isinstance(bundle, dict):
            raise MarketplaceValidationError("Import bundle must be a JSON object")

        try:
            encoded_size = len(json.dumps(bundle, separators=(",", ":")).encode("utf-8"))
        except (TypeError, ValueError) as exc:
            raise MarketplaceValidationError("Import bundle is not valid JSON") from exc
        if encoded_size > MAX_IMPORT_BUNDLE_BYTES:
            raise MarketplaceValidationError(
                f"Import bundle exceeds maximum size of {MAX_IMPORT_BUNDLE_BYTES} bytes"
            )

        schema_version = bundle.get("schema_version")
        if schema_version != SCHEMA_VERSION:
            raise MarketplaceValidationError(
                f"Unsupported schema_version {schema_version!r}; expected {SCHEMA_VERSION!r}"
            )

        raw_tpl = bundle.get("template")
        if not isinstance(raw_tpl, dict):
            raise MarketplaceValidationError("Import bundle must contain a 'template' object")

        validate_no_embedded_secrets(raw_tpl, path="template")

        raw_name = raw_tpl.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise MarketplaceValidationError("Template 'name' must be a non-empty string")

        for field_name in ("slug", "description", "category", "trigger_type", "version"):
            raw_val = raw_tpl.get(field_name)
            if raw_val is not None and not isinstance(raw_val, str):
                raise MarketplaceValidationError(f"Template '{field_name}' must be a string")

        raw_definition = raw_tpl.get("definition")
        if not isinstance(raw_definition, dict):
            raise MarketplaceValidationError("Template 'definition' must be a JSON object")

        raw_slug = raw_tpl.get("slug")
        slug = raw_slug.strip() if isinstance(raw_slug, str) and raw_slug.strip() else None
        payload = {
            "slug": slug or slugify_name(raw_name),
            "name": raw_name,
            "description": raw_tpl.get("description") or "",
            "category": raw_tpl.get("category") or TemplateCategory.CUSTOM.value,
            "trigger_type": raw_tpl.get("trigger_type") or "manual",
            "tags": raw_tpl.get("tags") or [],
            "version": raw_tpl.get("version") or "1.0.0",
            "required_integrations": raw_tpl.get("required_integrations"),
            "definition": raw_definition,
            "is_published": is_published,
        }
        return await self.create_template(
            target_org_id,
            payload,
            actor_user_id=actor_user_id,
            audit_action="marketplace.template_imported",
            extra_audit_data={"schema_version": SCHEMA_VERSION},
        )


__all__ = [
    "FORBIDDEN_SECRET_KEYS",
    "FORBIDDEN_SECRET_SUFFIXES",
    "MAX_IMPORT_BUNDLE_BYTES",
    "SCHEMA_VERSION",
    "SEMVER_RE",
    "SLUG_RE",
    "SYSTEM_TEMPLATE_METADATA",
    "MarketplaceConflictError",
    "MarketplaceError",
    "MarketplaceForbiddenError",
    "MarketplaceNotFoundError",
    "MarketplaceService",
    "MarketplaceValidationError",
    "infer_required_integrations",
    "normalize_string_list",
    "slugify_name",
    "validate_category",
    "validate_dag_definition",
    "validate_no_embedded_secrets",
    "validate_slug",
    "validate_trigger_type",
    "validate_version",
]
