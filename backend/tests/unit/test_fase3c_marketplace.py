"""Fase 3C unit tests: Marketplace DAG/secret validation, export/import, slugs & install_count."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.db.models import Workflow, WorkflowTemplate
from app.services.marketplace_service import (
    MAX_IMPORT_BUNDLE_BYTES,
    SCHEMA_VERSION,
    MarketplaceConflictError,
    MarketplaceForbiddenError,
    MarketplaceService,
    MarketplaceValidationError,
    validate_dag_definition,
    validate_no_embedded_secrets,
    validate_slug,
)
from app.services.quota_service import QuotaExceededError, QuotaService


def _valid_definition() -> dict:
    return {
        "nodes": [
            {
                "id": "trigger",
                "type": "webhook_trigger",
                "label": "Webhook",
                "config": {},
                "position": {"x": 0, "y": 0},
            },
            {
                "id": "notify",
                "type": "slack_message",
                "label": "Notify Slack",
                "config": {"channel": "#ops", "text": "Hello {{input.summary}}"},
                "position": {"x": 240, "y": 0},
            },
        ],
        "edges": [{"source": "trigger", "target": "notify"}],
    }


def test_validate_dag_definition_rejects_cycles_and_self_loops() -> None:
    cyclic = {
        "nodes": [
            {"id": "a", "type": "transform", "label": "A", "config": {}},
            {"id": "b", "type": "transform", "label": "B", "config": {}},
        ],
        "edges": [
            {"source": "a", "target": "b"},
            {"source": "b", "target": "a"},
        ],
    }
    with pytest.raises(MarketplaceValidationError, match="Cycle"):
        validate_dag_definition(cyclic)

    self_loop = {
        "nodes": [{"id": "a", "type": "transform", "label": "A", "config": {}}],
        "edges": [{"source": "a", "target": "a"}],
    }
    with pytest.raises(MarketplaceValidationError, match="Self-loop"):
        validate_dag_definition(self_loop)


@pytest.mark.parametrize(
    "bad_config",
    [
        {"api_key": "sk-test-secret-123"},
        {"password": "plain-password"},
        {"access_token": "tok_12345"},
        {"secret": "my-secret"},
        {"secret_envelope": "enc-data"},
        {"nested": {"client_secret": "abc"}},
        {"headers": {"Authorization": "Bearer hardcoded-jwt-token"}},
        {"url": "https://example.com", "token_hint": "ghp_1234567890abcdef"},
    ],
)
def test_validate_no_embedded_secrets_blocks_sensitive_fields(bad_config: dict) -> None:
    definition = {
        "nodes": [
            {
                "id": "n1",
                "type": "http_request",
                "label": "Call API",
                "config": bad_config,
            }
        ],
        "edges": [],
    }
    with pytest.raises(MarketplaceValidationError, match="(secret|credential|forbidden)"):
        validate_dag_definition(definition)


def test_validate_no_embedded_secrets_allows_template_placeholders() -> None:
    definition = {
        "nodes": [
            {
                "id": "n1",
                "type": "http_request",
                "label": "Authorized Call",
                "config": {"headers": {"Authorization": "{{input.auth_header}}"}},
            }
        ],
        "edges": [],
    }
    validated = validate_dag_definition(definition)
    assert validated["nodes"][0]["id"] == "n1"
    validate_no_embedded_secrets(validated)


@pytest.mark.parametrize(
    "bad_slug",
    [
        "",
        "a",
        "Upper-Case",
        "has_underscore",
        "-leading-hyphen",
        "trailing-hyphen-",
        "a" * 81,
        "bad slug",
    ],
)
def test_validate_slug_rejects_invalid_values(bad_slug: str) -> None:
    with pytest.raises(MarketplaceValidationError, match="Slug"):
        validate_slug(bad_slug)


@pytest.mark.asyncio
async def test_export_and_import_bundle_roundtrip_and_validation() -> None:
    org_id = uuid.uuid4()
    actor_id = uuid.uuid4()
    tpl_id = uuid.uuid4()
    now = datetime.now(UTC)

    row = WorkflowTemplate(
        id=tpl_id,
        org_id=org_id,
        slug="ops-alert-sync",
        name="Ops Alert Sync",
        description="Syncs ops alerts to Slack",
        category="alerts",
        trigger_type="webhook",
        tags=["ops", "slack"],
        version="1.2.0",
        definition=_valid_definition(),
        required_integrations=["slack"],
        is_published=True,
        install_count=3,
        created_by=actor_id,
        created_at=now,
        updated_at=now,
    )

    find_res = MagicMock()
    find_res.scalar_one_or_none.return_value = row
    session = AsyncMock()
    session.execute = AsyncMock(return_value=find_res)

    svc = MarketplaceService(session, org_id)
    bundle = await svc.export_template_json(org_id, str(tpl_id))

    assert bundle["schema_version"] == SCHEMA_VERSION
    assert bundle["template"]["slug"] == "ops-alert-sync"
    assert bundle["template"]["version"] == "1.2.0"
    assert bundle["template"]["required_integrations"] == ["slack"]

    # Reject wrong schema_version
    with pytest.raises(MarketplaceValidationError, match="schema_version"):
        await svc.import_template_json(
            org_id,
            {**bundle, "schema_version": "2.0"},
            actor_user_id=actor_id,
        )

    # Reject oversized bundle
    oversized = {
        "schema_version": SCHEMA_VERSION,
        "template": {
            **bundle["template"],
            "description": "x" * (MAX_IMPORT_BUNDLE_BYTES + 100),
        },
    }
    with pytest.raises(MarketplaceValidationError, match="maximum size"):
        await svc.import_template_json(org_id, oversized, actor_user_id=actor_id)

    # Reject cyclic DAG on import
    cyclic_bundle = {
        "schema_version": SCHEMA_VERSION,
        "template": {
            **bundle["template"],
            "slug": "cyclic-import",
            "definition": {
                "nodes": [
                    {"id": "a", "type": "transform", "label": "A", "config": {}},
                    {"id": "b", "type": "transform", "label": "B", "config": {}},
                ],
                "edges": [
                    {"source": "a", "target": "b"},
                    {"source": "b", "target": "a"},
                ],
            },
        },
    }
    no_dup_res = MagicMock()
    no_dup_res.scalar_one_or_none.return_value = None
    session.execute = AsyncMock(return_value=no_dup_res)
    with pytest.raises(MarketplaceValidationError, match="Cycle"):
        await svc.import_template_json(org_id, cyclic_bundle, actor_user_id=actor_id)

    # Successful import persists template & records audit
    session.execute = AsyncMock(return_value=no_dup_res)
    session.add = MagicMock()
    session.flush = AsyncMock()
    import_bundle = {
        "schema_version": SCHEMA_VERSION,
        "template": {**bundle["template"], "slug": "ops-alert-imported"},
    }
    with patch("app.services.marketplace_service.record_audit", new=AsyncMock()) as audit_mock:
        imported = await svc.import_template_json(org_id, import_bundle, actor_user_id=actor_id)

    assert imported["slug"] == "ops-alert-imported"
    assert imported["source"] == "organization"
    audit_mock.assert_awaited_once()
    assert audit_mock.await_args.kwargs["action"] == "marketplace.template_imported"


@pytest.mark.asyncio
async def test_install_template_increments_install_count_and_checks_quota() -> None:
    org_id = uuid.uuid4()
    actor_id = uuid.uuid4()
    tpl_id = uuid.uuid4()

    tpl_row = WorkflowTemplate(
        id=tpl_id,
        org_id=org_id,
        slug="custom-erp-sync",
        name="Custom ERP Sync",
        description="Syncs ERP invoices",
        category="erp",
        trigger_type="manual",
        tags=["erp"],
        version="1.0.0",
        definition=_valid_definition(),
        required_integrations=["slack"],
        is_published=True,
        install_count=2,
        created_by=actor_id,
    )

    find_res = MagicMock()
    find_res.scalar_one_or_none.return_value = tpl_row
    session = AsyncMock()
    session.execute = AsyncMock(return_value=find_res)
    session.add = MagicMock()
    session.flush = AsyncMock()

    svc = MarketplaceService(session, org_id)

    with (
        patch.object(QuotaService, "check_quota", new=AsyncMock()) as quota_mock,
        patch("app.services.marketplace_service.record_audit", new=AsyncMock()) as audit_mock,
    ):
        wf = await svc.install_template(
            org_id,
            str(tpl_id),
            name="Installed ERP Flow",
            actor_user_id=actor_id,
        )

    quota_mock.assert_awaited_once_with("active_workflows")
    assert isinstance(wf, Workflow)
    assert wf.name == "Installed ERP Flow"
    assert tpl_row.install_count == 3
    audit_mock.assert_awaited_once()
    assert audit_mock.await_args.kwargs["action"] == "marketplace.template_installed"

    # QuotaExceededError aborts install without incrementing install_count or adding Workflow
    session.add.reset_mock()
    with (
        patch.object(
            QuotaService,
            "check_quota",
            new=AsyncMock(
                side_effect=QuotaExceededError(
                    resource="workflows", used=5, limit=5, org_id=org_id
                )
            ),
        ),
        pytest.raises(QuotaExceededError),
    ):
        await svc.install_template(org_id, str(tpl_id), actor_user_id=actor_id)

    assert tpl_row.install_count == 3
    session.add.assert_not_called()


@pytest.mark.asyncio
async def test_update_template_assigns_fresh_jsonb_lists_and_protects_system() -> None:
    org_id = uuid.uuid4()
    actor_id = uuid.uuid4()
    orig_tags = ["old"]
    orig_reqs = ["slack"]
    tpl_row = WorkflowTemplate(
        id=uuid.uuid4(),
        org_id=org_id,
        slug="editable-tpl",
        name="Editable",
        description="",
        category="custom",
        trigger_type="manual",
        tags=orig_tags,
        version="1.0.0",
        definition=_valid_definition(),
        required_integrations=orig_reqs,
        is_published=True,
        install_count=0,
    )

    find_res = MagicMock()
    find_res.scalar_one_or_none.return_value = tpl_row
    session = AsyncMock()
    session.execute = AsyncMock(return_value=find_res)
    session.flush = AsyncMock()

    svc = MarketplaceService(session, org_id)

    with pytest.raises(MarketplaceForbiddenError, match="read-only"):
        await svc.update_template(org_id, "incident_to_linear", {"name": "Hack"})

    with patch("app.services.marketplace_service.record_audit", new=AsyncMock()):
        updated = await svc.update_template(
            org_id,
            str(tpl_row.id),
            {"tags": ["NewTag", "Ops"], "version": "1.1.0", "is_published": False},
            actor_user_id=actor_id,
        )

    assert tpl_row.tags is not orig_tags
    assert updated["tags"] == ["newtag", "ops"]
    assert updated["version"] == "1.1.0"
    assert updated["is_published"] is False


@pytest.mark.asyncio
async def test_create_template_rejects_duplicate_slug() -> None:
    org_id = uuid.uuid4()
    dup_res = MagicMock()
    dup_res.scalar_one_or_none.return_value = uuid.uuid4()
    session = AsyncMock()
    session.execute = AsyncMock(return_value=dup_res)

    svc = MarketplaceService(session, org_id)
    with pytest.raises(MarketplaceConflictError, match="already exists"):
        await svc.create_template(
            org_id,
            {
                "slug": "duplicate-slug",
                "name": "Dup",
                "definition": _valid_definition(),
            },
        )


@pytest.mark.asyncio
async def test_import_template_json_rejects_non_string_metadata_and_outer_secrets() -> None:
    org_id = uuid.uuid4()
    session = AsyncMock()
    svc = MarketplaceService(session, org_id)

    with pytest.raises(MarketplaceValidationError, match="non-empty string"):
        await svc.import_template_json(
            org_id,
            {
                "schema_version": SCHEMA_VERSION,
                "template": {
                    "slug": "bad-name-type",
                    "name": {"not": "a-string"},
                    "definition": _valid_definition(),
                },
            },
        )

    with pytest.raises(MarketplaceValidationError, match="must be a string"):
        await svc.import_template_json(
            org_id,
            {
                "schema_version": SCHEMA_VERSION,
                "template": {
                    "slug": 12345,
                    "name": "Bad Slug Type",
                    "definition": _valid_definition(),
                },
            },
        )

    with pytest.raises(MarketplaceValidationError, match="(secret|forbidden)"):
        await svc.import_template_json(
            org_id,
            {
                "schema_version": SCHEMA_VERSION,
                "template": {
                    "slug": "outer-secret-key",
                    "name": "Outer Secret",
                    "api_key": "sk-live-secret-in-metadata",
                    "definition": _valid_definition(),
                },
            },
        )
