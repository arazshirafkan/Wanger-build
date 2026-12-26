"""REST endpoints for every registered resource."""

import uuid
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, create_model

from ..core import resource as engine
from ..core.errors import Invalid
from ..core.resource import REGISTRY, Resource
from ..services import exports
from ..services.labels import label, tr, words
from .deps import OrgCtx, ProjectCtx, reply
from .projects import Format, Language, download, reader


class ActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int | None = Field(None, description="When given, the action fails if the record has changed")
    data: dict[str, Any] = Field(default_factory=dict)


FILTERS = ("Any field works as a filter: `?status=open,answered`, `?due_date__lte=2026-01-31`, `?assignee_id=null`. "
           "Also `q` (search), `sort` (`-field` for descending), `page` and `page_size` (at most 200).")


MAX_ROWS, MAX_PDF_ROWS = 50_000, 5_000


def build(res: Resource) -> APIRouter:
    ctx_type: Any = ProjectCtx if res.project_scoped else OrgCtx
    base = "/orgs/{org_id}" + ("/projects/{project_id}" if res.project_scoped else "") + f"/{res.name}"
    router = APIRouter(tags=[res.label])
    cls = res.model.__name__
    page = create_model(f"{cls}Page", items=(list[res.out_model], ...), total=(int, ...), page=(int, ...),  # type: ignore[name-defined]
                        page_size=(int, ...), refs=(dict[str, str], ...))
    single = create_model(f"{cls}Detail", record=(res.out_model, ...), refs=(dict[str, str], ...),
                          can_edit=(bool, ...), can_delete=(bool, ...), actions=(list[str], ...))
    create_in, update_in = res.create_model, res.update_model

    def list_records(ctx: ctx_type, request: Request):
        return reply(engine.listing(ctx, res, dict(request.query_params)))

    def export_records(ctx: ctx_type, request: Request, format: Format = "xlsx", language: Language = None):
        lang = reader(ctx, language)
        skip = ("format", "language", "page", "page_size")
        params = {k: v for k, v in request.query_params.items() if k not in skip}
        fields = [f for f in engine.describe(res)["fields"] if f["kind"] != "json" and f["name"] != "current_revision_id"]
        rows: list[list[Any]] = []
        number = 1
        most = MAX_PDF_ROWS if format == "pdf" else MAX_ROWS
        while True:
            chunk = engine.listing(ctx, res, params | {"page": str(number), "page_size": "1000"}, largest_page=1000)
            if chunk["total"] > most:
                raise Invalid(f"{chunk['total']} records match, and this format holds {most}. Narrow the filter, or "
                              "choose Excel instead of PDF.", code="too_many_rows")
            for item in chunk["items"]:
                rows.append([_cell(f, item[f["name"]], chunk["refs"], lang) for f in fields])
            if number * 1000 >= chunk["total"]:
                break
            number += 1
        header = [label(lang, f["name"]) for f in fields]
        title = tr(lang, words(res.name))
        where = f"{ctx.project.code} {ctx.project.name}" if ctx.project else ctx.org.name
        body = exports.render(format, title, where, header, rows, [1] * len(header), language=lang)
        return download(body, res.name, format)

    def get_record(record_id: uuid.UUID, ctx: ctx_type):
        ctx.require(f"{res.area}.read")
        return reply(engine.detail(ctx, res, engine.fetch(ctx, res, record_id)))

    def create_record(body: create_in, ctx: ctx_type):  # type: ignore[valid-type]
        obj = engine.create(ctx, res, body)
        ctx.db.commit()
        ctx.db.refresh(obj)
        return reply(engine.detail(ctx, res, obj), 201)

    def update_record(record_id: uuid.UUID, body: update_in, ctx: ctx_type):  # type: ignore[valid-type]
        obj = engine.change(ctx, res, record_id, body)
        ctx.db.commit()
        ctx.db.refresh(obj)
        return reply(engine.detail(ctx, res, obj))

    def delete_record(record_id: uuid.UUID, ctx: ctx_type):
        engine.remove(ctx, res, record_id)
        ctx.db.commit()

    def run_action(record_id: uuid.UUID, action: str, body: ActionIn, ctx: ctx_type):
        obj = engine.transition(ctx, res, record_id, action, body.data, body.version)
        ctx.db.commit()
        ctx.db.refresh(obj)
        return reply(engine.detail(ctx, res, obj))

    def add(path: str, fn: Any, method: str, summary: str, model: Any = None, status: int = 200, note: str = "") -> None:
        router.add_api_route(base + path, fn, methods=[method], summary=summary, status_code=status, description=note,
                             operation_id=f"{fn.__name__}_{res.name}",
                             responses={status: {"model": model}} if model else None)

    add("", list_records, "GET", f"List: {res.label}", page, note=FILTERS)
    add("/export", export_records, "GET", f"Export: {res.label}")
    add("/{record_id}", get_record, "GET", f"Get: {res.label}", single)
    if "create" in res.operations:
        add("", create_record, "POST", f"Create: {res.label}", single, 201)
    if "update" in res.operations:
        add("/{record_id}", update_record, "PATCH", f"Update: {res.label}", single)
    if "delete" in res.operations:
        add("/{record_id}", delete_record, "DELETE", f"Delete: {res.label}", status=204)
    if res.transitions:
        add("/{record_id}/actions/{action}", run_action, "POST", f"Workflow: {res.label}", single,
            note="Actions: " + ", ".join(f"`{n}` ({'/'.join(t.sources)} → {t.to})" for n, t in res.transitions.items()))
    return router


def _cell(field: dict[str, Any], value: Any, refs: dict[str, str], language: str) -> Any:
    from decimal import Decimal
    if value is None:
        return None
    if field["kind"] == "ref":
        return refs.get(value, "")
    if field["kind"] in ("money", "quantity", "percent", "number"):
        return Decimal(value)
    if field["kind"] == "tags":
        return ", ".join(value)
    if field["choices"] and value in field["choices"] and "ton_us" not in field["choices"]:
        return label(language, value)
    if isinstance(value, bool):
        return tr(language, "Yes" if value else "No")
    return value


def routers() -> list[APIRouter]:
    return [build(r) for r in REGISTRY.values()]
