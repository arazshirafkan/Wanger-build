"""Central plan limits. Feature code asks ``limit``/``allows`` and never names a plan itself.

The product ships free-first: the default ``open`` plan has no limits. Commercial plans are described here so
a billing provider can later assign them, but nothing is locked today.
"""

from .config import get_settings
from .errors import AppError

PLANS: dict[str, dict[str, int | bool | None]] = {
    "open": {},
    "free": {"projects": 3, "members": 5},
    "professional": {"projects": 15, "members": 25},
    "business": {"projects": 100, "members": 250},
    "enterprise": {},
}


class EntitlementExceeded(AppError):
    status, code = 402, "plan_limit"


def limit(plan: str, key: str) -> int | None:
    value = {**PLANS.get(plan, {}), **get_settings().plan_overrides.get(plan, {})}.get(key)
    return None if value is None or isinstance(value, bool) else value


def allows(plan: str, feature: str) -> bool:
    value = {**PLANS.get(plan, {}), **get_settings().plan_overrides.get(plan, {})}.get(feature, True)
    return value is not False


def require_capacity(plan: str, key: str, used: int) -> None:
    cap = limit(plan, key)
    if cap is not None and used >= cap:
        raise EntitlementExceeded(f"The {plan} plan includes {cap} {key}", details={"limit": cap, "used": used})
