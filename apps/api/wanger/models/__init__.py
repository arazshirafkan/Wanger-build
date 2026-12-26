from ..core.fields import Base, finalize
from .commercial import *  # noqa: F403
from .identity import *  # noqa: F403
from .operations import *  # noqa: F403
from .projects import *  # noqa: F403
from .system import *  # noqa: F403

finalize(Base)

MODELS = {m.class_.__tablename__: m.class_ for m in Base.registry.mappers}
# Reachable before an organization is chosen (sign-in, switching, invitations). They have their own policies, which
# add "my own membership" or "the holder of this token" to the usual rule; see migration 0003.
IDENTITY_TABLES = {"memberships", "roles", "role_permissions", "invitations", "api_tokens"}
TENANT_TABLES = sorted(
    t.name for t in Base.metadata.tables.values() if "organization_id" in t.c and t.name not in IDENTITY_TABLES
)
APPEND_ONLY_TABLES = ("ledger_entries", "audit_logs")
