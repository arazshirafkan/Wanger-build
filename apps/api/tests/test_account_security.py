"""Second factor, guessing limits, the account's own history, and isolation of the identity tables."""

import time
import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from wanger import admin
from wanger.core import totp
from wanger.core.db import new_session, set_actor, set_tenant
from wanger.core.ratelimit import counter
from wanger.core.security import digest
from wanger.models import (
    IDENTITY_TABLES,
    ApiToken,
    AuditLog,
    Membership,
    Organization,
    OutboundEmail,
    Role,
    SecurityEvent,
    User,
)

from .conftest import Api, World


def turn_on(person: Api) -> tuple[str, list[str]]:
    setup = person.call("POST", "/auth/mfa/setup", {"password": person.password})
    # The previous step leaves the current one free for the next sign-in.
    code = totp.code_at(setup["secret"], int(time.time() // 30) - 1)
    return setup["secret"], person.call("POST", "/auth/mfa/enable", {"code": code})["recovery_codes"]


def sign_in(person: Api, expect=200, **extra):
    person.http.cookies.clear()
    return person.call("POST", "/auth/login", {"email": person.email, "password": person.password, **extra}, expect)


def test_codes_match_the_published_vectors():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # RFC 6238 appendix B, SHA-1
    for moment, code in ((59, "94287082"), (1111111109, "07081804"), (1234567890, "89005924"),
                         (20000000000, "65353130")):
        assert totp.code_at(secret, moment // 30, 8) == code
    now = 1_000_000_000
    step = now // 30
    assert totp.matching_step(secret, totp.code_at(secret, step - 1), 0, now) == step - 1
    assert totp.matching_step(secret, totp.code_at(secret, step - 2), 0, now) is None
    assert totp.matching_step(secret, totp.code_at(secret, step), step, now) is None


def test_second_factor_protects_the_account(world):
    a = world.owner
    other = Api.__new__(Api)
    other.__dict__.update(a.__dict__)
    a.call("POST", "/auth/mfa/setup", {"password": "wrong-password"}, 403)
    setup = a.call("POST", "/auth/mfa/setup", {"password": a.password})
    assert setup["uri"].startswith("otpauth://totp/") and setup["qr"]["path"].startswith("M")
    sign = totp.code_at(setup["secret"], int(time.time() // 30) + 5)
    a.call("POST", "/auth/mfa/enable", {"code": sign}, 422)
    secret, codes = turn_on(a)
    assert a.call("GET", "/auth/me")["user"]["mfa_enabled"] and len(set(codes)) == 10
    assert sign_in(a, 401)["error"]["code"] == "mfa_required"
    assert sign_in(a, 401, code="000000")["error"]["code"] == "bad_code"
    a.call("GET", "/auth/me", expect=401)
    code = totp.code_at(secret, int(time.time() // 30))
    sign_in(a, code=code)
    assert sign_in(a, 401, code=code)["error"]["code"] == "bad_code"  # each code works once
    sign_in(a, code=codes[0].upper())
    sign_in(a, 401, code=codes[0])
    sign_in(a, code=codes[1])
    assert a.call("GET", "/auth/me")["user"]["recovery_codes_left"] == 8
    kinds = [e["kind"] for e in a.call("GET", "/auth/events")]
    assert {"signed_in", "mfa_enabled", "code_failed", "recovery_code_used"} <= set(kinds)
    fresh = a.call("POST", "/auth/mfa/recovery-codes", {"password": a.password, "code": codes[2]})["recovery_codes"]
    a.call("POST", "/auth/mfa/disable", {"password": a.password, "code": codes[3]}, 403)
    a.call("POST", "/auth/mfa/disable", {"password": "wrong-password", "code": fresh[0]}, 403)
    a.call("POST", "/auth/mfa/disable", {"password": a.password, "code": fresh[0]}, 204)
    sign_in(a)


def test_secret_is_not_stored_in_clear(world, db):
    secret, codes = turn_on(world.owner)
    user = db.get(User, uuid.UUID(world.owner.user_id))
    assert secret not in user.totp_secret and codes[0] not in user.recovery_codes


def test_turning_it_on_ends_sessions_opened_with_a_password_alone(world):
    a = world.owner
    second = Api.__new__(Api)
    second.__dict__.update(a.__dict__ | {"http": type(a.http)(a.http.app, headers={"X-Wanger-Client": "test"})})
    sign_in(second)
    turn_on(a)
    second.call("GET", "/auth/me", expect=401)
    a.call("GET", "/auth/me")


def test_organization_can_require_it(world):
    a, member = world.owner, world.join("engineer")
    version = a.o("GET")["version"]
    a.o("PATCH", "", {"version": version, "require_mfa": True}, 422)  # would lock the owner out
    turn_on(a)
    a.o("PATCH", "", {"version": version, "require_mfa": True})
    a.p("GET", "/overview")
    assert member.p("GET", "/overview", expect=403)["error"]["code"] == "mfa_required"
    assert member.call("GET", "/auth/me")["organizations"]  # the account itself stays usable
    turn_on(member)
    member.p("GET", "/overview")
    rows = {r["user_id"]: r["mfa_enabled"] for r in a.o("GET", "/members")}
    assert rows[a.user_id] and rows[member.user_id]
    assert {r["mfa_enabled"] for r in member.o("GET", "/members")} == {None}


def test_guessing_from_many_addresses_is_limited_but_the_owner_can_still_sign_in(world, settings):
    a = world.owner
    counter().__dict__.get("_data", {}).clear()
    settings.rate_limit_enabled, settings.trusted_proxy_hops, settings.auth_failures_per_account = True, 1, 5

    def attempt(ip, password, expect):
        a.http.cookies.clear()
        return a.call("POST", "/auth/login", {"email": a.email, "password": password}, expect,
                      headers={"X-Forwarded-For": ip})

    attempt("198.51.100.7", a.password, 200)  # an address the owner has used
    for n in range(5):
        attempt(f"203.0.113.{n}", "wrong-password", 401)
    attempt("203.0.113.200", a.password, 429)
    attempt("198.51.100.7", a.password, 200)


def test_account_changes_are_announced_in_the_readers_language(world, db):
    a = world.owner
    a.call("PATCH", "/auth/me", {"locale": "fa"})
    a.call("PATCH", "/auth/me", {"locale": "../etc"}, 422)
    a.call("PATCH", "/auth/me", {"timezone": "Mars/Base"}, 422)
    a.call("POST", "/auth/password", {"current_password": a.password, "new_password": "another-long-secret"}, 204)
    mails = db.scalars(select(OutboundEmail).where(OutboundEmail.recipient == a.email)).all()
    assert any(m.subject == "گذرواژه‌ی شما تغییر کرد" for m in mails)
    assert "password_changed" in [e["kind"] for e in a.call("GET", "/auth/events")]


def test_names_cannot_add_mail_headers(world, db):
    org = world.owner.call("POST", "/orgs", {"name": "Evil\r\nBcc: x@example.com"}, 201)
    world.owner.org = org["id"]
    role = next(r["id"] for r in world.owner.o("GET", "/roles") if r["key"] == "viewer")
    world.owner.o("POST", "/invitations", {"email": "target@example.com", "role_id": role}, 201)
    mail = db.scalars(select(OutboundEmail).where(OutboundEmail.recipient == "target@example.com")
                      .order_by(OutboundEmail.created_at.desc())).first()
    assert "\n" not in mail.subject and "\r" not in mail.subject


def test_operator_can_recover_an_account(world, db):
    turn_on(world.owner)
    assert admin.run("reset-mfa", "nobody@example.com") == "No account has that address"
    assert admin.run("reset-mfa", world.owner.email).startswith("Done")
    world.owner.call("GET", "/auth/me", expect=401)
    sign_in(world.owner)
    admin.run("block", world.owner.email)
    sign_in(world.owner, 401)
    admin.run("unblock", world.owner.email)
    sign_in(world.owner)


def test_deactivation_ends_api_tokens_for_good(world, db):
    pm = world.join("admin")
    token = pm.o("POST", "/api-tokens", {"name": "script"}, 201)["token"]
    headers = {"Authorization": f"Bearer {token}"}
    member = next(x["id"] for x in world.owner.o("GET", "/members") if x["user_id"] == pm.user_id)
    pm.http.cookies.clear()
    pm.o("GET", "/projects", headers=headers)
    world.owner.o("PATCH", f"/members/{member}", {"is_active": False})
    pm.o("GET", "/projects", expect=401, headers=headers)
    world.owner.o("PATCH", f"/members/{member}", {"is_active": True})
    pm.o("GET", "/projects", expect=401, headers=headers)


def test_administration_is_audited(world, db):
    a = world.owner
    role = a.o("POST", "/roles", {"name": "Clerk", "permissions": ["project.read"]}, 201)["id"]
    a.o("PUT", f"/roles/{role}", {"name": "Clerk", "permissions": ["project.read", "cost.read"]})
    invited = a.o("POST", "/invitations", {"email": "x@example.com", "role_id": role}, 201)["id"]
    a.o("DELETE", f"/invitations/{invited}", expect=204)
    token = a.o("POST", "/api-tokens", {"name": "t"}, 201)["id"]
    a.o("DELETE", f"/api-tokens/{token}", expect=204)
    world.join("viewer")
    seen = {(r["entity_type"], r["action"]) for r in a.o("GET", "/audit")["items"]}
    assert {("roles", "created"), ("roles", "updated"), ("invitations", "revoked"), ("api_tokens", "revoked"),
            ("memberships", "joined")} <= seen


# --- identity tables in the database ---------------------------------------------------------------------------


def test_identity_tables_have_forced_row_security(db):
    rows = {r[0]: (r[1], r[2]) for r in db.execute(text(
        "select relname, relrowsecurity, relforcerowsecurity from pg_class where relkind = 'r'"))}
    assert {t: rows[t] for t in (*IDENTITY_TABLES, "organizations")} == dict.fromkeys(
        (*IDENTITY_TABLES, "organizations"), (True, True))


def test_identity_rows_are_invisible_without_a_reason():
    a, b = World(), World()
    a.owner.o("POST", "/api-tokens", {"name": "t"}, 201)
    a_org = uuid.UUID(a.owner.org)
    with new_session() as s:
        for model in (Membership, Role, Organization, ApiToken):
            assert s.scalar(select(func.count()).select_from(model)) == 0
        set_actor(s, user_id=uuid.UUID(b.owner.user_id))
        assert [str(o.id) for o in s.scalars(select(Organization))] == [b.owner.org]
        assert {str(x.organization_id) for x in s.scalars(select(Role))} == {b.owner.org}
        set_tenant(s, uuid.UUID(b.owner.org))
        assert s.scalar(select(func.count()).select_from(Membership).where(Membership.organization_id == a_org)) == 0
        role = s.scalars(select(Role)).first()
        s.add(Membership(organization_id=a_org, user_id=uuid.UUID(b.owner.user_id), role_id=role.id))
        with pytest.raises(DBAPIError, match="row-level security"):
            s.flush()
    with new_session() as s:
        set_actor(s, token_hash=digest("wb_guess"))
        assert s.scalar(select(func.count()).select_from(ApiToken)) == 0


def test_security_events_cannot_be_rewritten(world, db):
    assert db.scalar(select(func.count()).select_from(SecurityEvent)) is not None
    sign_in(world.owner)
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text("update security_events set kind = 'x'"))
    db.rollback()
    assert db.scalar(select(func.count()).select_from(AuditLog)) > 0
