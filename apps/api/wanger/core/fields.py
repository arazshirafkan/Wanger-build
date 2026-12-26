"""Declarative base and column vocabulary.

Columns carry ``info`` metadata (choices, references, bounds, read-only flags). The resource engine derives API
schemas and form metadata from it, so a field's rules are written exactly once.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

from .money import CURRENCIES
from .units import UNIT_CODES


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


# --- column vocabulary -------------------------------------------------------------------------------------


def _col(type_: Any, req: bool, default: Any, info: dict[str, Any], **kw: Any) -> Any:
    info = {k: v for k, v in info.items() if v is not None}
    if default is not None:
        kw["default"] = default
    return mapped_column(type_, nullable=not req and default is None, info=info, **kw)


def s(n: int = 200, *, req: bool = False, default: str | None = None, ro: bool = False, kind: str | None = None,
      **kw: Any) -> Any:
    return _col(String(n), req, default, {"ro": ro, "kind": kind or "text"}, **kw)


def long(*, req: bool = False, ro: bool = False, **kw: Any) -> Any:
    return _col(Text, req, None, {"ro": ro, "kind": "longtext", "max_length": 20000}, **kw)


def num(p: int = 20, sc: int = 4, *, req: bool = False, default: Any = None, ro: bool = False, lo: Any = None,
        hi: Any = None, kind: str = "number", **kw: Any) -> Any:
    default = None if default is None else Decimal(default)
    return _col(Numeric(p, sc), req, default, {"ro": ro, "kind": kind, "min": lo, "max": hi}, **kw)


def money(*, lo: Any = 0, **kw: Any) -> Any:
    return num(20, 4, kind="money", lo=lo, **kw)


def qty(*, lo: Any = 0, **kw: Any) -> Any:
    return num(20, 6, kind="quantity", lo=lo, **kw)


def pct(*, hi: Any = 1000, **kw: Any) -> Any:
    return num(9, 4, kind="percent", lo=0, hi=hi, **kw)


def integer(*, req: bool = False, default: int | None = None, ro: bool = False, lo: int | None = None,
            hi: int | None = None, **kw: Any) -> Any:
    return _col(Integer, req, default, {"ro": ro, "kind": "integer", "min": lo, "max": hi}, **kw)


def date(*, req: bool = False, ro: bool = False, **kw: Any) -> Any:
    return _col(Date, req, None, {"ro": ro, "kind": "date"}, **kw)


def ts(*, req: bool = False, ro: bool = False, **kw: Any) -> Any:
    return _col(DateTime(timezone=True), req, None, {"ro": ro, "kind": "datetime"}, **kw)


def flag(default: bool = False, *, ro: bool = False) -> Any:
    return _col(Boolean, True, default, {"ro": ro, "kind": "boolean"})


def choice(options: str, default: str | None = None, *, req: bool = False, ro: bool = False) -> Any:
    return _col(String(40), req, default, {"ro": ro, "kind": "enum", "choices": options.split()})


def status(options: str) -> Any:
    """Workflow state: first option is the initial one; only transitions may change it."""
    values = options.split()
    return _col(String(40), True, values[0], {"ro": True, "kind": "enum", "choices": values}, index=True)


def currency(*, req: bool = False, ro: bool = False) -> Any:
    return _col(String(3), req, None, {"ro": ro, "kind": "currency"})


def unit(*, req: bool = False) -> Any:
    return _col(String(16), req, None, {"kind": "unit", "choices": list(UNIT_CODES)})


def tags() -> Any:
    return _col(ARRAY(String(60)), True, list, {"kind": "tags"})


def data(*, ro: bool = False) -> Any:
    return _col(JSONB, True, dict, {"ro": ro, "kind": "json"})


def ref(table: str, *, req: bool = False, ro: bool = False, index: bool = True, cyclic: bool = False) -> Any:
    """Foreign key. The constraint itself is added by :func:`finalize`."""
    return _col(Uuid, req, None, {"ro": ro, "kind": "ref", "ref": table, "cyclic": cyclic or None}, index=index)


# --- mixins ------------------------------------------------------------------------------------------------


class Entity:
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Versioned(Entity):
    version: Mapped[int] = mapped_column(Integer, nullable=False)

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, Any]:
        return {"version_id_col": cls.version}


class OrgRow(Entity):
    """Minimal tenant-owned row (line items, ledger entries)."""

    organization_id: Mapped[uuid.UUID] = ref("organizations", req=True, ro=True)


class OrgRecord(Versioned):
    """Tenant-owned record managed by the resource engine."""

    organization_id: Mapped[uuid.UUID] = ref("organizations", req=True, ro=True)
    created_by_id: Mapped[uuid.UUID | None] = ref("users", ro=True, index=False)
    deleted_at: Mapped[dt.datetime | None] = ts(ro=True)


class ProjectRecord(OrgRecord):
    project_id: Mapped[uuid.UUID] = ref("projects", req=True, ro=True)


class Line(OrgRow):
    """Child row edited together with its parent record."""

    position: Mapped[int] = integer(default=0)


BASE_COLUMNS = {
    "id", "created_at", "updated_at", "version", "organization_id", "created_by_id", "deleted_at", "project_id",
}


def finalize(base: type[DeclarativeBase]) -> None:
    """Add foreign keys, enum and range checks from column metadata.

    A reference between two tenant tables becomes a composite key on ``(organization_id, id)``. The database
    itself then rejects any row that points at another organization's record, whatever the application does.
    """
    tables = base.metadata.tables
    targeted: set[str] = set()
    for table in tables.values():
        for col in list(table.columns):
            target = col.info.get("ref")
            if target:
                if "organization_id" in table.c and "organization_id" in tables[target].c:
                    targeted.add(target)
                    table.append_constraint(
                        ForeignKeyConstraint(
                            ["organization_id", col.name], [f"{target}.organization_id", f"{target}.id"],
                            use_alter=bool(col.info.get("cyclic")),
                        )
                    )
                else:
                    table.append_constraint(ForeignKeyConstraint([col.name], [f"{target}.id"]))
            choices = col.info.get("choices")
            if choices:
                quoted = ", ".join(f"'{c}'" for c in choices)
                table.append_constraint(CheckConstraint(f"{col.name} in ({quoted})", name=f"{col.name}_choice"))
            if col.info.get("min") is not None:
                table.append_constraint(CheckConstraint(f"{col.name} >= {col.info['min']}", name=f"{col.name}_min"))
            if col.info.get("max") is not None:
                table.append_constraint(CheckConstraint(f"{col.name} <= {col.info['max']}", name=f"{col.name}_max"))
    for name in targeted:
        tables[name].append_constraint(UniqueConstraint("organization_id", "id"))


__all__ = [n for n in dir() if not n.startswith("_")] + ["CURRENCIES"]
