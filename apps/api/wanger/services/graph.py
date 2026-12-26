"""Construction knowledge graph over ordinary foreign keys plus explicit record links."""

import uuid
from typing import Any

from sqlalchemy import or_, select

from ..core.context import Ctx
from ..core.errors import Invalid
from ..core.resource import REGISTRY, _line_parent, inbound_references, label_of, record, resolve
from ..models import RecordLink

LIMIT = 50
SKIP = {"users", "organizations", "projects"}


def _node(obj: Any) -> dict[str, Any]:
    return {"type": obj.__tablename__, "id": obj.id, "label": label_of(obj), "status": getattr(obj, "status", None)}


def _visible(ctx: Ctx, table: str) -> bool:
    res = REGISTRY.get(table)
    return bool(res and res.project_scoped and ctx.can(f"{res.area}.read"))


def neighbours(ctx: Ctx, entity_type: str, entity_id: uuid.UUID) -> dict[str, Any]:
    """Records this one points to, records pointing at it, and explicit links, filtered by permission."""
    obj = resolve(ctx, entity_type, entity_id)
    res = REGISTRY[entity_type]
    edges: list[dict[str, Any]] = []

    def follow(source: Any) -> None:
        for col in type(source).__table__.columns:
            target, value = col.info.get("ref"), getattr(source, col.name)
            if not target or value is None or target in SKIP or value == obj.id:
                continue
            other = REGISTRY.get(target)
            if other is None or not ctx.can(f"{other.area}.read"):
                continue
            found = ctx.db.get(other.model, value)
            if found is not None and found.deleted_at is None:
                edges.append({"direction": "out", "relation": col.name.removesuffix("_id"), "node": _node(found)})

    follow(obj)
    for key, model in res.lines.items():
        fk = getattr(model, res.line_fk[key])
        for line in ctx.db.scalars(select(model).where(fk == obj.id).limit(200)):
            follow(line)
    for model, column in inbound_references(entity_type):
        table, fk = model.__tablename__, getattr(model, column)
        parent = _line_parent(model)
        if parent:
            owner, line_fk = parent
            if owner is res.model or not _visible(ctx, owner.__tablename__):
                continue
            query = select(owner).where(owner.deleted_at.is_(None), owner.project_id == ctx.project_id,
                                        owner.id.in_(select(getattr(model, line_fk)).where(fk == obj.id)))
        elif _visible(ctx, table):
            query = select(model).where(fk == obj.id, model.deleted_at.is_(None), model.project_id == ctx.project_id)
        else:
            continue
        edges += [{"direction": "in", "relation": column.removesuffix("_id"), "node": _node(o)}
                  for o in ctx.db.scalars(query.limit(LIMIT))]
    for link in ctx.db.scalars(select(RecordLink).where(
            RecordLink.project_id == ctx.project_id, RecordLink.deleted_at.is_(None),
            or_((RecordLink.source_type == entity_type) & (RecordLink.source_id == entity_id),
                (RecordLink.target_type == entity_type) & (RecordLink.target_id == entity_id)))):
        outgoing = link.source_id == entity_id
        kind, other_id = (link.target_type, link.target_id) if outgoing else (link.source_type, link.source_id)
        if _visible(ctx, kind):
            found = ctx.db.get(REGISTRY[kind].model, other_id)
            if found is not None and found.deleted_at is None:
                edges.append({"direction": "out" if outgoing else "in", "relation": link.relation, "link_id": link.id,
                              "note": link.note, "node": _node(found)})
    unique = {(e["direction"], e["relation"], e["node"]["id"]): e for e in edges}
    return {"node": _node(obj), "edges": list(unique.values())}


def add_link(ctx: Ctx, data: dict[str, Any]) -> RecordLink:
    source = resolve(ctx, data["source_type"], data["source_id"])
    target = resolve(ctx, data["target_type"], data["target_id"])
    if source.id == target.id:
        raise Invalid("A record cannot be linked to itself")
    ctx.require(f"{REGISTRY[data['source_type']].area}.write")
    existing = ctx.db.scalar(select(RecordLink).where(
        RecordLink.source_id == source.id, RecordLink.target_id == target.id,
        RecordLink.relation == data["relation"]))
    link = existing or RecordLink(id=uuid.uuid4(), organization_id=ctx.org.id, project_id=ctx.project_id,
                                  created_by_id=ctx.user.id, **data)
    link.deleted_at = None
    ctx.db.add(link)
    ctx.db.flush()
    record(ctx, "linked", source, {data["relation"]: [None, label_of(target)]})
    return link
