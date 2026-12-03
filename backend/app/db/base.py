"""Declarative base, shared mixins and RLS helpers.

Multi-tenant isolation strategy (Postgres Row-Level Security):

* every org-scoped table carries ``org_id uuid NOT NULL``;
* a ``tenant_isolation`` policy allows a row only when
  ``current_setting('app.current_org_id')`` equals ``org_id``, or when the
  current user holds the NOLOGIN ``sistemautomata_rls_bypass`` role
  (reserved for maintenance/admin tooling);
* the application connects with a dedicated non-superuser role and RLS is
  forced on the owner too (``FORCE ROW LEVEL SECURITY``), so nothing can
  read across tenants by accident;
* sessions must run inside a transaction that executed
  ``set_config('app.current_org_id', '<uuid>', true)`` (see
  ``db/session.py``); unset context matches no org — deny-by-default.
"""

import uuid
from datetime import datetime
from typing import ClassVar

from sqlalchemy import DateTime, ForeignKey, MetaData, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

RLS_ORG_SETTING = "app.current_org_id"
RLS_USER_SETTING = "app.current_user_id"
RLS_BYPASS_ROLE = "sistemautomata_rls_bypass"


class Base(DeclarativeBase):
    """Common declarative base with deterministic constraint naming."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    type_annotation_map: ClassVar[dict] = {
        dict: JSONB,
        datetime: DateTime(timezone=True),
    }


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    @declared_attr
    @classmethod
    def __mapper_args__(cls) -> dict:
        # Fetch server-generated timestamps (INSERT/UPDATE RETURNING) eagerly:
        # without this, ``updated_at`` expires after UPDATE and any access
        # outside a greenlet (e.g. response encoding) raises MissingGreenlet.
        return {"eager_defaults": True}


class OrgScopedMixin:
    """Mixin adding the tenant discriminator + audit timestamps."""

    @declared_attr
    @classmethod
    def org_id(cls) -> Mapped[uuid.UUID]:
        return mapped_column(
            Uuid(as_uuid=True),
            ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
            comment="Tenant (organization) owner of the row",
        )


__all__ = [
    "NAMING_CONVENTION",
    "RLS_BYPASS_ROLE",
    "RLS_ORG_SETTING",
    "RLS_USER_SETTING",
    "Base",
    "OrgScopedMixin",
    "TimestampMixin",
]
