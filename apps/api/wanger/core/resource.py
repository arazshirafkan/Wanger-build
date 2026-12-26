"""Resource engine: one audited code path for every register in the product.

A :class:`Resource` declares *what* is specific to a record type (fields come from the model, plus workflow
states, line items and hooks). This module supplies what must be identical everywhere: validation, tenant and
project reference checks, numbering, optimistic concurrency, workflow, audit, notifications and webhooks.
"""

import datetime as dt
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, create_model
from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert

from ..models import (
    MODELS,
    AuditLog,
    Membership,
    Notification,
    NumberSequence,
    ProjectMembership,
    RolePermission,
    User,
    Webhook,
    WebhookDelivery,
)
from .context import Ctx, project_context, visible_project_ids
from .errors import Conflict, Forbidden, Invalid, NotFound
from .fields import BASE_COLUMNS
from .money import CURRENCIES

Hook = Callable[..., None]


@dataclass
class Transition:
    to: str
    sources: tuple[str, ...]
    action: str = "write"  # permission action within the resource's area
    fields: dict[str, bool] = field(default_factory=dict)  # extra input -> required?
    hook: Hook | None = None  # hook(ctx, obj, data) runs before the state changes
    tone: str = "default"  # hint for clients: default | positive | danger

    @property
    def is_decision(self) -> bool:
        return self.action == "approve"


@dataclass
class Resource:
    model: Any  # mapped class
    area: str
    label: str
    title: str = "name"
    prefix: str | None = None
    search: tuple[str, ...] = ()
    sort: str = "-created_at"
    lines: dict[str, Any] = field(default_factory=dict)
    transitions: dict[str, Transition] = field(default_factory=dict)
    editable: tuple[str, ...] | None = None  # states in which fields may change; None = always
    write: str = "write"  # permission action needed to create or edit
    operations: tuple[str, ...] = ("create", "update", "delete")
    offline: bool = False
    before_save: Hook | None = None  # hook(ctx, obj, lines, is_new)
    after_save: Hook | None = None
    after_delete: Hook | None = None  # hook(ctx, obj); raising cancels the delete
    create_model: type[BaseModel] = field(init=False)
    update_model: type[BaseModel] = field(init=False)
    out_model: type[BaseModel] = field(init=False)
    line_fk: dict[str, str] = field(init=False)

    def __post_init__(self) -> None:
        self.name: str = self.model.__tablename__
        self.columns = {c.name: c for c in self.model.__table__.columns}
        self.project_scoped = "project_id" in self.columns
        self.line_fk = {
            key: next(c.name for c in m.__table__.columns if c.info.get("ref") == self.name
                      and not c.info.get("ro") and not c.nullable)
            for key, m in self.lines.items()
        }
        self.create_model = _input_model(self, creating=True)
        self.update_model = _input_model(self, creating=False)
        self.out_model = _output_model(self)
        self.search = self.search or tuple(n for n in ("number", "code", self.title) if n in self.columns)

    @property
    def event(self) -> str:
        return self.name


REGISTRY: dict[str, Resource] = {}


def register(resource: Resource) -> Resource:
    REGISTRY[resource.name] = resource
    return resource


# --- schemas derived from column metadata --------------------------------------------------------------------


def _iso_currency(value: str) -> str:
    value = value.upper()
    if value not in CURRENCIES:
        raise ValueError("must be an ISO 4217 currency code")
    return value


def _bounded_json(value: dict) -> dict:
    if len(repr(value)) > 20_000:
        raise ValueError("is too large")
    return value


def _python_type(col: Any, *, out: bool) -> Any:
    info = col.info
    kind = info.get("kind")
    if col.name in ("id", "entity_id", "source_id", "target_id") or kind == "ref":
        return uuid.UUID
    if out:
        return {
            "date": dt.date, "datetime": dt.datetime, "boolean": bool, "integer": int, "tags": list[str],
            "json": dict[str, Any], "number": Decimal, "money": Decimal, "quantity": Decimal, "percent": Decimal,
        }.get(kind, str)
    if info.get("choices"):
        return Literal[tuple(info["choices"])]
    if kind == "currency":
        return Annotated[str, Field(min_length=3, max_length=3), AfterValidator(_iso_currency)]
    if kind == "email":
        return EmailStr
    if kind in ("number", "money", "quantity", "percent"):
        # decimal_places makes over-precise input an error instead of a silent rounding.
        return Annotated[Decimal, Field(ge=info.get("min"), le=info.get("max"), allow_inf_nan=False,
                                        max_digits=col.type.precision, decimal_places=col.type.scale)]
    if kind == "integer":
        return Annotated[int, Field(ge=info.get("min", -(2**31)), le=info.get("max", 2**31 - 1))]
    if kind == "date":
        return dt.date
    if kind == "datetime":
        return Annotated[dt.datetime, AfterValidator(_aware)]
    if kind == "boolean":
        return bool
    if kind == "tags":
        return Annotated[list[Annotated[str, Field(min_length=1, max_length=60)]], Field(max_length=40)]
    if kind == "json":
        return Annotated[dict[str, Any], AfterValidator(_bounded_json)]
    return Annotated[str, Field(min_length=0 if col.nullable else 1,
                                max_length=info.get("max_length") or col.type.length)]


def _aware(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        raise ValueError("must include a UTC offset")
    return value


_IN = ConfigDict(extra="forbid", str_strip_whitespace=True)


def writable(columns: dict[str, Any]) -> dict[str, Any]:
    return {n: c for n, c in columns.items() if n not in BASE_COLUMNS and not c.info.get("ro")}


def _fields(columns: dict[str, Any], *, creating: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, col in writable(columns).items():
        typ = _python_type(col, out=False)
        if creating and not col.nullable and col.default is None:
            out[name] = (typ, ...)
        elif col.nullable:
            out[name] = (typ | None, None)
        else:  # has a default; omitting keeps it, explicit null is rejected
            out[name] = (typ, None)
    return out


def _line_model(res: Resource, key: str) -> type[BaseModel]:
    columns = {c.name: c for c in res.lines[key].__table__.columns if c.name not in (res.line_fk[key], "position")}
    return create_model(f"{res.model.__name__}{key.title().replace('_', '')}In", __config__=_IN,
                        id=(uuid.UUID | None, None), **_fields(columns, creating=True))


def _input_model(res: Resource, *, creating: bool) -> type[BaseModel]:
    fields = _fields(res.columns, creating=creating)
    for key in res.lines:
        fields[key] = (Annotated[list[_line_model(res, key)], Field(max_length=2000)] | None, None)  # type: ignore[misc]
    if creating:
        fields["id"] = (uuid.UUID | None, Field(None, description="Optional client-generated id (offline use)"))
    else:
        fields["version"] = (int, Field(description="Version you last read; a newer one gives 409"))
    return create_model(f"{res.model.__name__}{'Create' if creating else 'Update'}", __config__=_IN, **fields)


_HIDDEN = {"deleted_at", "organization_id", "storage_key", "extracted_text", "secret_encrypted", "token_hash"}


def _output_model(res: Resource) -> type[BaseModel]:
    def fields(columns: Iterable[Any]) -> dict[str, Any]:
        out = {}
        for col in columns:
            if col.name in _HIDDEN:
                continue
            typ = {"created_at": dt.datetime, "updated_at": dt.datetime, "version": int}.get(
                col.name) or _python_type(col, out=True)
            out[col.name] = (typ | None, None) if col.nullable else (typ, ...)
        return out

    config = ConfigDict(from_attributes=True)
    own = fields(res.model.__table__.columns)
    for key, model in res.lines.items():
        line = create_model(f"{res.model.__name__}{key.title().replace('_', '')}Out", __config__=config,
                            **fields(model.__table__.columns))
        own[key] = (list[line] | None, None)  # type: ignore[valid-type]
    return create_model(f"{res.model.__name__}Out", __config__=config, **own)


# --- reading -------------------------------------------------------------------------------------------------


def scoped(ctx: Ctx, res: Resource) -> Any:
    model = res.model
    query = select(model).where(model.organization_id == ctx.org.id, model.deleted_at.is_(None))
    if res.project_scoped:
        query = query.where(model.project_id == ctx.project_id)
    elif res.name == "projects":
        query = query.where(model.id.in_(visible_project_ids(ctx)))
    return query


def effective(ctx: Ctx, res: Resource, record_id: uuid.UUID) -> Ctx:
    """A project record is governed by the caller's role inside that project, not their organization role."""
    return project_context(ctx, record_id) if res.name == "projects" else ctx


def fetch(ctx: Ctx, res: Resource, record_id: uuid.UUID, *, lock: bool = False) -> Any:
    query = scoped(ctx, res).where(res.model.id == record_id)
    obj = ctx.db.scalar(query.with_for_update(key_share=True).execution_options(populate_existing=True) if lock else query)
    if obj is None:
        raise NotFound(res.label)
    return obj


def lines_of(ctx: Ctx, res: Resource, key: str, parent_ids: list[uuid.UUID]) -> list[Any]:
    model, fk = res.lines[key], res.line_fk[key]
    return list(ctx.db.scalars(
        select(model).where(getattr(model, fk).in_(parent_ids)).order_by(model.position, model.created_at)))


def dump(ctx: Ctx, res: Resource, objs: list[Any], *, with_lines: bool = True) -> list[dict[str, Any]]:
    out = [res.out_model.model_validate(o).model_dump(mode="json") for o in objs]
    if with_lines and res.lines and objs:
        index = {o["id"]: o for o in out}
        for key in res.lines:
            for row in out:
                row[key] = []
            line_out = res.out_model.model_fields[key].annotation.__args__[0].__args__[0]  # type: ignore[union-attr]
            for line in lines_of(ctx, res, key, [o.id for o in objs]):
                index[str(getattr(line, res.line_fk[key]))][key].append(
                    line_out.model_validate(line).model_dump(mode="json"))
    return out


def reference_labels(ctx: Ctx, res: Resource, rows: list[dict[str, Any]]) -> dict[str, str]:
    """Names for every referenced id, one query per target table, limited to what the reader may see."""
    wanted: dict[str, set[str]] = {}

    def collect(columns: Iterable[Any], row: dict[str, Any]) -> None:
        for col in columns:
            target = col.info.get("ref")
            if target and row.get(col.name) and target != "organizations":
                wanted.setdefault(target, set()).add(row[col.name])

    for row in rows:
        collect(res.model.__table__.columns, row)
        for key, model in res.lines.items():
            for line in row.get(key) or []:
                collect(model.__table__.columns, line)
    labels: dict[str, str] = {}
    for table, ids in wanted.items():
        labels.update(label_ids(ctx, table, ids))
    return labels


def label_ids(ctx: Ctx, table: str, ids: Iterable[Any]) -> dict[str, str]:
    model = MODELS[table]
    if table == "users":
        return {str(i): n for i, n in ctx.db.execute(select(User.id, User.name).where(User.id.in_(ids)))}
    target = REGISTRY.get(table)
    if target is None or not ctx.can(f"{target.area}.read"):
        return {}
    code = next((getattr(model, n) for n in ("number", "code") if n in target.columns), None)
    title = getattr(model, target.title)
    cols = [model.id, title] + ([code] if code is not None and code is not title else [])
    return {str(r[0]): " · ".join(str(v) for v in reversed(r[1:]) if v)
            for r in ctx.db.execute(select(*cols).where(model.id.in_(ids)))}


_OPS = {"gte": "__ge__", "lte": "__le__", "gt": "__gt__", "lt": "__lt__"}
RESERVED = {"q", "page", "page_size", "sort"}


def listing(ctx: Ctx, res: Resource, params: dict[str, str], largest_page: int = 200) -> dict[str, Any]:
    ctx.require(f"{res.area}.read")
    model, query = res.model, scoped(ctx, res)
    for raw, value in params.items():
        if raw in RESERVED:
            continue
        name, _, op = raw.partition("__")
        col = res.columns.get(name)
        if col is None or name in _HIDDEN or (op and op not in _OPS):
            raise Invalid(f"Unknown filter {raw!r}")
        attr = getattr(model, name)
        if op:
            query = query.where(getattr(attr, _OPS[op])(_parse(col, value)))
        elif value == "null":
            query = query.where(attr.is_(None))
        elif col.info.get("kind") == "tags":
            query = query.where(attr.contains([value]))
        else:
            query = query.where(attr.in_([_parse(col, v) for v in value.split(",")]))
    if term := params.get("q", "").strip():
        pattern = "%" + term.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
        query = query.where(or_(*(getattr(model, c).ilike(pattern) for c in res.search)))
    try:
        page, size = max(1, int(params.get("page", 1))), min(largest_page, max(1, int(params.get("page_size", 50))))
    except ValueError:
        raise Invalid("page and page_size must be whole numbers") from None
    total = ctx.db.scalar(select(func.count()).select_from(query.subquery())) or 0
    sort = params.get("sort") or res.sort
    key = sort.lstrip("-")
    if key not in res.columns or key in _HIDDEN:
        raise Invalid(f"Cannot sort by {key!r}")
    order = getattr(model, key)
    query = query.order_by(order.desc().nulls_last() if sort.startswith("-") else order.asc().nulls_last(), model.id)
    objs = list(ctx.db.scalars(query.offset((page - 1) * size).limit(size)))
    rows = dump(ctx, res, objs, with_lines=False)
    return {"items": rows, "total": total, "page": page, "page_size": size,
            "refs": reference_labels(ctx, res, rows)}


def _parse(col: Any, value: str) -> Any:
    kind = col.info.get("kind")
    try:
        if kind == "ref" or col.type.python_type is uuid.UUID:
            return uuid.UUID(value)
        if kind == "boolean":
            return {"true": True, "false": False}[value]
        if kind == "date":
            return dt.date.fromisoformat(value)
        if kind == "datetime" or col.name in ("created_at", "updated_at"):
            return dt.datetime.fromisoformat(value)
        if kind == "integer":
            return int(value)
        if kind in ("number", "money", "quantity", "percent"):
            return Decimal(value)
    except (ValueError, KeyError, ArithmeticError):
        raise Invalid(f"{value!r} is not a valid {col.name}") from None
    return value


def detail(ctx: Ctx, res: Resource, obj: Any) -> dict[str, Any]:
    ctx = effective(ctx, res, obj.id)
    row = dump(ctx, res, [obj])[0]
    state = getattr(obj, "status", None)
    return {
        "record": row,
        "refs": reference_labels(ctx, res, [row]),
        "can_edit": "update" in res.operations and _editable(res, state) and ctx.can(f"{res.area}.{res.write}"),
        "can_delete": "delete" in res.operations and _editable(res, state) and ctx.can(f"{res.area}.{res.write}"),
        "actions": [
            name for name, t in res.transitions.items()
            if state in t.sources and ctx.can(f"{res.area}.{t.action}") and not _sod_blocked(ctx, t, obj)
        ],
    }


# --- writing -------------------------------------------------------------------------------------------------


def _editable(res: Resource, state: str | None) -> bool:
    return res.editable is None or state in res.editable


def had_a_hand_in(user_id: uuid.UUID, record_id: Any) -> Any:
    """Condition: the user changed or submitted this record, so approving it would be approving their own work."""
    return select(AuditLog.id).where(AuditLog.entity_id == record_id, AuditLog.actor_id == user_id,
                                     AuditLog.action.in_(("updated", "submit"))).exists()


def _sod_blocked(ctx: Ctx, t: Transition, obj: Any) -> bool:
    if not t.is_decision or not ctx.org.separation_of_duties:
        return False
    return obj.created_by_id == ctx.user.id or bool(ctx.db.scalar(select(had_a_hand_in(ctx.user.id, obj.id))))


def check_references(ctx: Ctx, obj: Any, names: Iterable[str] | None = None) -> None:
    """Every referenced record must be live, in this organization and, if project-scoped, in this project."""
    for col in type(obj).__table__.columns:
        target, value = col.info.get("ref"), getattr(obj, col.name)
        if not target or value is None or col.name in ("organization_id", "project_id", "created_by_id"):
            continue
        if names is not None and col.name not in names:
            continue
        key = (target, value)
        if key in ctx.cache:
            continue
        model = MODELS[target]
        if target == "users":
            found = ctx.db.scalar(select(Membership.id).where(
                Membership.organization_id == ctx.org.id, Membership.user_id == value,
                Membership.is_active, Membership.deleted_at.is_(None)))
        else:
            query = select(model.id).where(model.id == value, model.organization_id == ctx.org.id)
            if "deleted_at" in model.__table__.c:
                query = query.where(model.deleted_at.is_(None))
            if "project_id" in model.__table__.c:
                query = query.where(model.project_id == ctx.project_id)
            found = ctx.db.scalar(query)
        if found is None:
            raise Invalid(f"{col.name}: that record does not exist here", details={"field": col.name})
        ctx.cache[key] = True


def next_number(ctx: Ctx, prefix: str) -> str:
    scope = ctx.project.id if ctx.project else ctx.org.id
    stmt = insert(NumberSequence).values(
        id=uuid.uuid4(), organization_id=ctx.org.id, scope_id=scope, prefix=prefix, value=1)
    value = ctx.db.scalar(stmt.on_conflict_do_update(
        index_elements=["organization_id", "scope_id", "prefix"],
        set_={"value": NumberSequence.value + 1}).returning(NumberSequence.value))
    return f"{prefix}-{value:04d}"


def _plain(value: Any) -> Any:
    if isinstance(value, dt.date | dt.datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    return str(value) if isinstance(value, uuid.UUID) else value


def _assign(obj: Any, values: dict[str, Any]) -> dict[str, list[Any]]:
    changes = {}
    for name, value in values.items():
        old = getattr(obj, name)
        if old != value:
            changes[name] = [_plain(old), _plain(value)]
            setattr(obj, name, value)
    return changes


def _clean(res_columns: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    for name, value in data.items():
        col = res_columns.get(name)
        if value is None and col is not None and not col.nullable:
            raise Invalid(f"{name} cannot be empty", details={"field": name})
    return {k: v for k, v in data.items() if k in res_columns}


def _save_lines(ctx: Ctx, res: Resource, obj: Any, data: dict[str, Any]) -> dict[str, list[Any]]:
    """Synchronise line items by id: matching ids are updated, new ones added, missing ones removed."""
    current: dict[str, list[Any]] = {}
    for key, model in res.lines.items():
        fk = res.line_fk[key]
        existing = {line.id: line for line in lines_of(ctx, res, key, [obj.id])}
        incoming = data.get(key)
        if incoming is None:
            current[key] = list(existing.values())
            continue
        columns = {c.name: c for c in model.__table__.columns}
        kept = []
        for position, raw in enumerate(incoming):
            line_id = raw.get("id")
            line = existing.pop(line_id, None) if line_id else None
            if line is None:
                line = model(organization_id=ctx.org.id, **{fk: obj.id})
                for col in columns.values():  # defaults are needed by hooks before flush
                    if col.default is not None and col.default.is_scalar:
                        setattr(line, col.name, col.default.arg)
                ctx.db.add(line)
            _assign(line, _clean(columns, {k: v for k, v in raw.items() if k != "id"}) | {"position": position})
            check_references(ctx, line)
            kept.append(line)
        for line in existing.values():
            ctx.db.delete(line)
        current[key] = kept
    return current


def _lines_changed(ctx: Ctx, lines: dict[str, list[Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, items in lines.items():
        dirty = sum(1 for i in items if i in ctx.db.new or ctx.db.is_modified(i))
        if dirty:
            out[key] = {"lines": len(items), "changed": dirty}
    return out


def create(ctx: Ctx, res: Resource, payload: BaseModel | dict[str, Any], **forced: Any) -> Any:
    ctx.require(f"{res.area}.{res.write}")
    if isinstance(payload, dict):
        payload = res.create_model.model_validate(payload)
    data = payload.model_dump(exclude_unset=True)
    obj = res.model(organization_id=ctx.org.id, created_by_id=ctx.user.id)
    obj.id = data.pop("id", None) or uuid.uuid4()
    if ctx.db.scalar(select(res.model.id).where(res.model.id == obj.id)):
        raise Conflict("A record with this id already exists", code="duplicate_id")
    if res.project_scoped:
        obj.project_id = ctx.project_id
    for col in res.columns.values():
        if col.default is not None and col.name != "id":
            arg = col.default.arg
            setattr(obj, col.name, arg if col.default.is_scalar else arg(None) if col.default.is_callable else arg)
    _assign(obj, _clean(res.columns, data) | forced)
    check_references(ctx, obj)
    if res.prefix and "number" in res.columns:
        obj.number = next_number(ctx, res.prefix)
    ctx.db.add(obj)
    if res.lines:
        ctx.db.flush()
    lines = _save_lines(ctx, res, obj, data)
    if res.before_save:
        res.before_save(ctx, obj, lines, True)
    ctx.db.flush()
    if res.after_save:
        res.after_save(ctx, obj, lines, True)
        ctx.db.flush()
    record(ctx, "created", obj)
    _notify_people(ctx, obj, None)
    return obj


def change(ctx: Ctx, res: Resource, record_id: uuid.UUID, payload: BaseModel | dict[str, Any]) -> Any:
    ctx = effective(ctx, res, record_id)
    ctx.require(f"{res.area}.{res.write}")
    if isinstance(payload, dict):
        payload = res.update_model.model_validate(payload)
    data = payload.model_dump(exclude_unset=True)
    expected = data.pop("version")
    obj = fetch(ctx, res, record_id, lock=True)
    if obj.version != expected:
        raise Conflict("This record was changed by someone else since you opened it", code="version_conflict",
                       details={"current": dump(ctx, res, [obj])[0], "your_version": expected})
    state = getattr(obj, "status", None)
    if not _editable(res, state):
        raise Conflict(f"This record is {state} and can no longer be edited", code="locked")
    before = {c: getattr(obj, c) for c in res.columns}
    changes: dict[str, Any] = _assign(obj, _clean(res.columns, data))
    check_references(ctx, obj, set(changes))
    lines = _save_lines(ctx, res, obj, data)
    changes |= _lines_changed(ctx, lines)
    if res.before_save:
        res.before_save(ctx, obj, lines, False)
    # Touch the parent so a line-only edit still advances its version.
    obj.updated_at = dt.datetime.now(dt.UTC)
    ctx.db.flush()
    if res.after_save:
        res.after_save(ctx, obj, lines, False)
        ctx.db.flush()
    if changes:
        record(ctx, "updated", obj, changes)
        _notify_people(ctx, obj, before)
    return obj


_INBOUND: dict[str, list[tuple[Any, Any]]] = {}


def inbound_references(table: str) -> list[tuple[Any, Any]]:
    if not _INBOUND:
        for model in MODELS.values():
            for col in model.__table__.columns:
                if col.info.get("ref"):
                    _INBOUND.setdefault(col.info["ref"], []).append((model, col.name))
    return _INBOUND.get(table, [])


def _line_parent(model: type) -> tuple[Any, str] | None:
    for res in REGISTRY.values():
        for key, line in res.lines.items():
            if line is model:
                return res.model, res.line_fk[key]
    return None


def remove(ctx: Ctx, res: Resource, record_id: uuid.UUID) -> None:
    """Soft delete. Refused while other live records depend on it."""
    ctx.require(f"{res.area}.{res.write}")
    obj = fetch(ctx, res, record_id, lock=True)
    if not _editable(res, getattr(obj, "status", None)):
        raise Conflict(f"This record is {obj.status} and cannot be deleted", code="locked")
    used: dict[str, int] = {}
    for model, column in inbound_references(res.name):
        if model in res.lines.values():
            continue
        query = select(func.count()).select_from(model).where(getattr(model, column) == obj.id)
        if "deleted_at" in model.__table__.c:
            query = query.where(model.deleted_at.is_(None))
        elif parent := _line_parent(model):
            query = query.join(parent[0], parent[0].id == getattr(model, parent[1])).where(
                parent[0].deleted_at.is_(None))
        if count := ctx.db.scalar(query):
            used[model.__tablename__] = count
    if used:
        raise Conflict("Other records use this one. Remove those links first.", code="in_use", details=used)
    obj.deleted_at = dt.datetime.now(dt.UTC)
    ctx.db.flush()
    if res.after_delete:
        res.after_delete(ctx, obj)
        ctx.db.flush()
    record(ctx, "deleted", obj)


def transition(ctx: Ctx, res: Resource, record_id: uuid.UUID, action: str, data: dict[str, Any],
               version: int | None = None) -> Any:
    step = res.transitions.get(action)
    if step is None:
        raise NotFound("Action")
    ctx = effective(ctx, res, record_id)
    ctx.require(f"{res.area}.{step.action}")
    obj = fetch(ctx, res, record_id, lock=True)
    if version is not None and obj.version != version:
        raise Conflict("This record was changed by someone else since you opened it", code="version_conflict",
                       details={"current": dump(ctx, res, [obj])[0], "your_version": version})
    if obj.status not in step.sources:
        raise Conflict(f"Cannot {action.replace('_', ' ')} a record that is {obj.status}", code="invalid_state",
                       details={"status": obj.status, "allowed_from": step.sources})
    if _sod_blocked(ctx, step, obj):
        raise Forbidden("Separation of duties is on: someone other than the author must decide",
                        code="separation_of_duties")
    unknown = set(data) - set(step.fields)
    if unknown:
        raise Invalid(f"Unexpected input: {', '.join(sorted(unknown))}")
    values = {}
    for name, required in step.fields.items():
        value = data.get(name)
        if value in (None, ""):
            if required and getattr(obj, name, None) in (None, ""):
                raise Invalid(f"{name} is required for this step", details={"field": name})
            continue
        col = res.columns[name]
        holder = create_model("_Step", value=(_python_type(col, out=False), ...))
        values[name] = holder.model_validate({"value": value}).value  # type: ignore[attr-defined]
    changes = _assign(obj, values)
    check_references(ctx, obj, set(changes))
    if step.hook:
        step.hook(ctx, obj, data)
    changes["status"] = [obj.status, step.to]
    obj.status = step.to
    now = dt.datetime.now(dt.UTC)
    if step.is_decision:
        for name, value in {"decided_at": now, "decided_by_id": ctx.user.id}.items():
            if name in res.columns:
                setattr(obj, name, value)
        if step.to == "approved" and "approved_at" in res.columns:
            obj.approved_at = now
    ctx.db.flush()
    record(ctx, action, obj, changes)
    if step.is_decision and obj.created_by_id and obj.created_by_id != ctx.user.id:
        notify(ctx, [obj.created_by_id], f"decision.{step.to}", obj)
    if step.to in ("submitted", "reported", "in_review") and ctx.project:
        notify(ctx, _approvers(ctx, res.area), "approval_requested", obj)
    return obj


# --- side effects --------------------------------------------------------------------------------------------


def label_of(obj: Any) -> str:
    res = REGISTRY.get(obj.__tablename__)
    parts = [getattr(obj, n, None) for n in ("number", "code")] + [getattr(obj, res.title, None) if res else None]
    return " · ".join(dict.fromkeys(str(p) for p in parts if p))[:300] or obj.__tablename__


def record(ctx: Ctx, action: str, obj: Any, changes: dict[str, Any] | None = None) -> None:
    """Audit entry plus webhook outbox rows, in the caller's transaction."""
    project_id = obj.id if obj.__tablename__ == "projects" else getattr(obj, "project_id", None)
    ctx.db.add(AuditLog(
        organization_id=ctx.org.id, project_id=project_id, actor_id=ctx.user.id, action=action,
        entity_type=obj.__tablename__, entity_id=obj.id, label=label_of(obj), changes=changes or {},
        request_id=ctx.request_id))
    emit(ctx, f"{obj.__tablename__}.{action}", obj, project_id)
    ctx.db.flush()


def emit(ctx: Ctx, event: str, obj: Any, project_id: uuid.UUID | None) -> None:
    hooks = ctx.db.scalars(select(Webhook).where(
        Webhook.organization_id == ctx.org.id, Webhook.is_active, Webhook.deleted_at.is_(None)))
    now = dt.datetime.now(dt.UTC)
    for hook in hooks:
        if "*" in hook.events or event in hook.events or f"{obj.__tablename__}.*" in hook.events:
            ctx.db.add(WebhookDelivery(
                organization_id=ctx.org.id, webhook_id=hook.id, event=event, next_attempt_at=now,
                payload={"event": event, "occurred_at": now.isoformat(), "organization_id": str(ctx.org.id),
                         "project_id": str(project_id) if project_id else None, "resource": obj.__tablename__,
                         "id": str(obj.id), "label": label_of(obj), "status": getattr(obj, "status", None)}))


def notify(ctx: Ctx, user_ids: Iterable[uuid.UUID], kind: str, obj: Any, **extra: Any) -> None:
    for user_id in set(user_ids) - {ctx.user.id}:
        ctx.db.add(Notification(
            organization_id=ctx.org.id, user_id=user_id, project_id=getattr(obj, "project_id", None), kind=kind,
            entity_type=obj.__tablename__, entity_id=obj.id,
            data={"label": label_of(obj), "actor": ctx.user.name, **extra}))


_PEOPLE = ("assignee_id", "responsible_id", "reviewer_id", "owner_id", "inspector_id")


def _notify_people(ctx: Ctx, obj: Any, before: dict[str, Any] | None) -> None:
    for name in _PEOPLE:
        value = getattr(obj, name, None)
        if value and (before is None or before.get(name) != value):
            notify(ctx, [value], "assigned", obj)


def _approvers(ctx: Ctx, area: str) -> list[uuid.UUID]:
    """Project members whose effective role can approve in this area."""
    effective = func.coalesce(ProjectMembership.role_id, Membership.role_id)
    return list(ctx.db.scalars(
        select(ProjectMembership.user_id)
        .join(Membership, and_(Membership.user_id == ProjectMembership.user_id,
                               Membership.organization_id == ProjectMembership.organization_id))
        .join(RolePermission, RolePermission.role_id == effective)
        .where(ProjectMembership.project_id == ctx.project_id, ProjectMembership.deleted_at.is_(None),
               Membership.is_active, RolePermission.permission == f"{area}.approve")))


# --- description for clients ---------------------------------------------------------------------------------


LINE_ORDER = ("purchase_order_line_id", "rfq_line_id", "supplier_id", "description", "unit", "quantity")


def reading_order(column: Any) -> int:
    """Shared columns come from a mixin and would otherwise trail the specific ones: say what, then how much."""
    return LINE_ORDER.index(column.name) if column.name in LINE_ORDER else len(LINE_ORDER)


def describe(res: Resource) -> dict[str, Any]:
    def fields(columns: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        for name, col in columns.items():
            if name in BASE_COLUMNS or name in _HIDDEN:
                continue
            info = col.info
            default = col.default.arg if col.default is not None and col.default.is_scalar else None
            out.append({
                "name": name, "kind": info.get("kind", "text"), "readonly": bool(info.get("ro")),
                "required": not col.nullable and col.default is None,
                "choices": info.get("choices"), "ref": info.get("ref"),
                "min": _plain(info.get("min")), "max": _plain(info.get("max")),
                "max_length": info.get("max_length") or getattr(col.type, "length", None),
                "decimals": getattr(col.type, "scale", None), "default": _plain(default),
            })
        return out

    return {
        "name": res.name, "label": res.label, "area": res.area, "scope": "project" if res.project_scoped else "org",
        "title": res.title, "operations": res.operations, "offline": res.offline, "write": f"{res.area}.{res.write}",
        "editable_states": res.editable, "fields": fields(res.columns),
        "lines": {k: fields({c.name: c for c in sorted(m.__table__.columns, key=reading_order)
                             if c.name not in (res.line_fk[k], "position")})
                  for k, m in res.lines.items()},
        "transitions": {n: {"to": t.to, "from": t.sources, "permission": f"{res.area}.{t.action}",
                            "fields": t.fields, "tone": t.tone} for n, t in res.transitions.items()},
    }




def resolve(ctx: Ctx, entity_type: str, entity_id: uuid.UUID) -> Any:
    """Load any project record by type and id, applying the reader's permissions."""
    res = REGISTRY.get(entity_type)
    if res is None or not ctx.can(f"{res.area}.read"):
        raise NotFound("Record")
    return fetch(ctx, res, entity_id)
