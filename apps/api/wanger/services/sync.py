"""Server side of offline work. Each queued operation is applied at most once and always gets an answer.

``applied``  the change is stored (or was already stored by an earlier attempt)
``conflict`` someone else changed the record first; nothing was overwritten, the current record is returned
``rejected`` the operation can never succeed as written, with the reason
"""

import datetime as dt
import hashlib
import json
import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from ..core.context import Ctx
from ..core.errors import AppError
from ..core.resource import REGISTRY, change, create, dump, transition
from ..models import SyncOperation


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation_id: uuid.UUID = Field(description="Generated on the device and reused on every retry")
    resource: str = Field(max_length=60)
    action: Literal["create", "update", "transition"]
    entity_id: uuid.UUID
    payload: dict[str, Any] = Field(default_factory=dict)
    transition: str | None = Field(None, max_length=60)
    base_version: int | None = Field(None, description="Version the device last saw; required for update")
    queued_at: dt.datetime | None = None


def _hash(op: Operation) -> str:
    body = op.model_dump(mode="json", exclude={"operation_id", "queued_at"})
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def _error(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, AppError):
        return {"code": exc.code, "message": exc.message, "details": exc.details}
    if isinstance(exc, ValidationError):
        first = exc.errors()[0]
        return {"code": "invalid", "message": f"{'.'.join(map(str, first['loc']))}: {first['msg']}"}
    return {"code": "conflict", "message": "This duplicates an existing record"}


def apply(ctx: Ctx, op: Operation) -> dict[str, Any]:
    """Apply one operation in its own transaction."""
    db, digest = ctx.db, _hash(op)
    # Two requests carrying the same operation queue up here; the second then sees the first one's result.
    db.execute(text("select pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": f"{ctx.org.id}:{ctx.user.id}:{op.operation_id}"})
    seen = db.scalar(select(SyncOperation).where(
        SyncOperation.organization_id == ctx.org.id, SyncOperation.user_id == ctx.user.id,
        SyncOperation.operation_id == op.operation_id))
    if seen:
        db.rollback()
        if seen.payload_hash != digest:
            return {"operation_id": op.operation_id, "outcome": "rejected", "replayed": True,
                    "error": {"code": "operation_reused", "message": "This operation id was used for other content"}}
        return {"operation_id": op.operation_id, "outcome": seen.outcome, "replayed": True, **seen.result}
    outcome = "applied"
    result: dict[str, Any] = {}
    ctx.cache.clear()
    save = db.begin_nested()
    try:
        res = REGISTRY.get(op.resource)
        if res is None or not res.offline:
            raise AppError("This record type cannot be changed offline", code="not_offline")
        if op.action == "create":
            obj = create(ctx, res, {**op.payload, "id": op.entity_id})
        elif op.action == "update":
            if op.base_version is None:
                raise AppError("base_version is required", code="invalid")
            obj = change(ctx, res, op.entity_id, {**op.payload, "version": op.base_version})
        else:
            obj = transition(ctx, res, op.entity_id, op.transition or "", op.payload, op.base_version)
        result = {"record": dump(ctx, res, [obj])[0]}
        save.commit()
    except (AppError, ValidationError, IntegrityError, StaleDataError) as exc:
        save.rollback()
        db.expire_all()
        error = _error(exc)
        outcome = "conflict" if error["code"] in ("version_conflict", "invalid_state", "locked") else "rejected"
        details = error.get("details")
        result = {"error": error, "record": details.get("current") if isinstance(details, dict) else None}
    result = json.loads(json.dumps(result, default=str))
    db.add(SyncOperation(
        organization_id=ctx.org.id, user_id=ctx.user.id, project_id=ctx.project_id, operation_id=op.operation_id,
        payload_hash=digest, resource=op.resource, action=op.action, entity_id=op.entity_id, outcome=outcome,
        result=result, queued_at=op.queued_at))
    db.commit()
    return {"operation_id": op.operation_id, "outcome": outcome, "replayed": False, **result}
