"""Pydantic schemas for the Internal Workflow Marketplace (Fase 3C)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.schemas.workflow import WorkflowDefinition


class MarketplaceTemplateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    template_ref: str
    id: uuid.UUID | None = None
    org_id: uuid.UUID | None = None
    key: str | None = None
    slug: str
    source: Literal["system", "organization"]
    readonly: bool
    name: str
    description: str
    category: str
    trigger_type: str
    tags: list[str] = Field(default_factory=list)
    version: str
    definition: dict[str, Any]
    required_integrations: list[str] = Field(default_factory=list)
    is_published: bool
    install_count: StrictInt = 0
    created_by: uuid.UUID | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class MarketplaceTemplateCreate(BaseModel):
    slug: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    category: str = Field(default="custom", max_length=32)
    trigger_type: str = Field(default="manual", max_length=20)
    tags: list[str] = Field(default_factory=list)
    version: str = Field(default="1.0.0", max_length=32)
    definition: WorkflowDefinition
    required_integrations: list[str] | None = None
    is_published: StrictBool = True


class MarketplacePublishFromWorkflowRequest(BaseModel):
    slug: str | None = Field(default=None, min_length=2, max_length=80)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    category: str = Field(default="custom", max_length=32)
    tags: list[str] = Field(default_factory=list)
    version: str = Field(default="1.0.0", max_length=32)
    required_integrations: list[str] | None = None
    is_published: StrictBool = True


class MarketplaceTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    category: str | None = Field(default=None, max_length=32)
    trigger_type: str | None = Field(default=None, max_length=20)
    tags: list[str] | None = None
    version: str | None = Field(default=None, max_length=32)
    definition: WorkflowDefinition | None = None
    required_integrations: list[str] | None = None
    is_published: StrictBool | None = None


class MarketplaceInstallRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)


class MarketplaceExportBundleTemplate(BaseModel):
    slug: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    category: str = Field(default="custom", max_length=32)
    trigger_type: str = Field(default="manual", max_length=20)
    tags: list[str] = Field(default_factory=list)
    version: str = Field(default="1.0.0", max_length=32)
    required_integrations: list[str] = Field(default_factory=list)
    definition: WorkflowDefinition


class MarketplaceExportBundle(BaseModel):
    schema_version: str = Field(default="1.0", max_length=16)
    exported_at: str | None = None
    template: MarketplaceExportBundleTemplate


class MarketplaceImportRequest(BaseModel):
    schema_version: str = Field(min_length=1, max_length=16)
    exported_at: str | None = None
    template: dict[str, Any]
    is_published: StrictBool = True


__all__ = [
    "MarketplaceExportBundle",
    "MarketplaceExportBundleTemplate",
    "MarketplaceImportRequest",
    "MarketplaceInstallRequest",
    "MarketplacePublishFromWorkflowRequest",
    "MarketplaceTemplateCreate",
    "MarketplaceTemplateRead",
    "MarketplaceTemplateUpdate",
]
