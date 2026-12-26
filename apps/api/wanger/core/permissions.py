"""Permission catalogue and built-in roles.

Permissions are ``area.action``. Roles are stored per organization, so customers can add their own;
the built-in ones below are seeded when an organization is created.
"""

AREAS: dict[str, tuple[str, ...]] = {
    "org": ("read", "settings", "members", "audit", "integrations"),
    "project": ("read", "create", "write", "access_all"),
    "planning": ("read", "write", "approve"),
    "estimating": ("read", "write", "approve"),
    "cost": ("read", "write", "approve"),
    "procurement": ("read", "write", "approve"),
    "site": ("read", "write", "approve"),
    "workforce": ("read", "write"),
    "documents": ("read", "write", "approve"),
    "collaboration": ("read", "write", "approve"),
    "quality": ("read", "write", "approve"),
    "safety": ("read", "write", "approve"),
    "contracts": ("read", "write", "approve"),
    "handover": ("read", "write", "approve"),
    "risk": ("read", "write"),
    "ai": ("use",),
}
ALL = frozenset(f"{area}.{action}" for area, actions in AREAS.items() for action in actions)
_READ = {p for p in ALL if p.endswith(".read")}
_OPERATIONAL_READ = _READ - {"estimating.read", "cost.read", "procurement.read", "contracts.read"}


def _p(*items: str) -> set[str]:
    out: set[str] = set()
    for item in items:
        area, _, actions = item.partition(".")
        out |= {f"{area}.{a}" for a in (actions.split("+") if actions else AREAS[area])}
    return out


BUILTIN_ROLES: dict[str, tuple[str, set[str]]] = {
    "owner": ("Owner", set(ALL)),
    "admin": ("Administrator", set(ALL)),
    "project_manager": (
        "Project manager",
        _READ
        | _p("project.create+write", "planning", "estimating", "cost", "procurement", "site", "workforce",
             "documents", "collaboration", "quality", "safety", "contracts", "handover", "risk", "ai"),
    ),
    "quantity_surveyor": (
        "Quantity surveyor",
        _READ | _p("estimating.write", "cost.write", "contracts.write", "collaboration.write", "ai"),
    ),
    "procurement_manager": (
        "Procurement manager",
        _READ | _p("procurement", "collaboration.write", "ai"),
    ),
    "site_manager": (
        "Site manager",
        _OPERATIONAL_READ
        | _p("site.write", "planning.write", "workforce.write", "quality.write", "safety.write",
             "collaboration.write", "documents.write", "ai"),
    ),
    "engineer": (
        "Engineer",
        _OPERATIONAL_READ
        | _p("planning.write", "site.write", "documents.write", "collaboration.write", "quality.write",
             "safety.write", "ai"),
    ),
    "inspector": ("Quality inspector", _OPERATIONAL_READ | _p("quality", "collaboration.write")),
    "safety_officer": ("Safety officer", _OPERATIONAL_READ | _p("safety", "collaboration.write")),
    "finance": ("Finance", _READ | _p("cost", "contracts.write")),
    "viewer": ("Viewer", set(_OPERATIONAL_READ)),
}
