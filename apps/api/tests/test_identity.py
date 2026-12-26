import datetime as dt

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from wanger.main import app
from wanger.models import OutboundEmail, UserSession

from .conftest import BASE, Api


def _mail_token(db, email, subject):
    db.rollback()
    body = db.scalars(select(OutboundEmail.body).where(
        OutboundEmail.recipient == email, OutboundEmail.subject == subject)
        .order_by(OutboundEmail.created_at.desc())).first()
    return body.split("#")[1].split()[0]


def test_session_cookie_is_protected(world):
    r = world.owner.http.post(BASE + "/auth/login", json={
        "email": world.owner.email, "password": world.owner.password})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


def test_wrong_password_and_unknown_user_look_the_same(world):
    answers = [world.owner.call("POST", "/auth/login", {"email": e, "password": "wrong-password-1"}, 401)["error"]
               for e in (world.owner.email, "nobody@example.com")]
    assert answers[0]["message"] == answers[1]["message"]


def test_weak_passwords_are_refused():
    c = TestClient(app, headers={"X-Wanger-Client": "t"})
    for password in ("short", "password123", "aaaaaaaaaaaa", "somebody@example.com"):
        r = c.post(BASE + "/auth/register", json={"email": "somebody@example.com", "name": "S", "password": password})
        assert r.status_code == 422, password


def test_csrf_header_and_origin_are_enforced(world):
    c = TestClient(app, cookies=dict(world.owner.http.cookies))
    path = f"{BASE}/orgs/{world.owner.org}/suppliers"
    assert c.post(path, json={"name": "X"}, cookies=None).status_code in (401, 403)
    h = world.owner.http
    assert h.post(path, json={"name": "X"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert h.post(path, json={"name": "X"}, headers={"Origin": "http://localhost:5173"}).status_code == 201
    del h.headers["X-Wanger-Client"]
    assert h.post(path, json={"name": "X"}).json()["error"]["code"] == "csrf"


def test_logout_and_expiry_end_the_session(world, db):
    a = world.owner
    raw = a.http.cookies["wanger_session"]
    a.call("POST", "/auth/logout", expect=204)
    a.http.cookies.set("wanger_session", raw, domain="testserver.local", path="/api")
    a.call("GET", "/auth/me", expect=401)
    b = Api("idle-user@example.com")
    db.execute(update(UserSession).where(UserSession.user_id == b.user_id).values(
        last_seen_at=dt.datetime.now(dt.UTC) - dt.timedelta(days=10)))
    db.commit()
    b.call("GET", "/auth/me", expect=401)


def test_password_reset_is_single_use_and_ends_other_sessions(world, db):
    a = world.owner
    a.call("POST", "/auth/forgot-password", {"email": "nobody-here@example.com"}, 202)
    a.call("POST", "/auth/forgot-password", {"email": a.email}, 202)
    token = _mail_token(db, a.email, "Reset your password")
    a.call("POST", "/auth/reset-password", {"token": token, "password": "a-new-long-password"}, 204)
    a.call("GET", "/auth/me", expect=401)
    a.call("POST", "/auth/reset-password", {"token": token, "password": "another-long-password"}, 422)
    a.call("POST", "/auth/login", {"email": a.email, "password": a.password}, 401)
    a.call("POST", "/auth/login", {"email": a.email, "password": "a-new-long-password"})


def test_email_verification(world, db):
    a = world.owner
    assert not a.call("GET", "/auth/me")["user"]["email_verified"]
    a.call("POST", "/auth/verify-email", {"token": _mail_token(db, a.email, "Confirm your e-mail address")}, 204)
    assert a.call("GET", "/auth/me")["user"]["email_verified"]


def test_invitation_belongs_to_one_address_and_one_use(world):
    link = world.owner.o("POST", "/invitations", {"email": "invited@example.com",
                                                  "role_id": world.roles["engineer"]}, 201)["link"]
    token = link.split("#")[1]
    other = Api("someone-else@example.com")
    other.call("POST", "/auth/invitations/accept", {"token": token}, 403)
    invited = Api("invited@example.com")
    assert invited.call("POST", "/auth/invitations/preview", {"token": token})["role_name"] == "Engineer"
    invited.call("POST", "/auth/invitations/accept", {"token": token})
    invited.call("POST", "/auth/invitations/accept", {"token": token}, 422)
    assert len(invited.call("GET", "/auth/me")["organizations"]) == 1


def test_one_person_can_belong_to_several_organizations(world, make_world):
    second, person = make_world(), world.join("engineer")
    link = second.owner.o("POST", "/invitations", {"email": person.email, "role_id": second.roles["viewer"]}, 201)
    person.call("POST", "/auth/invitations/accept", {"token": link["link"].split("#")[1]})
    roles = {o["role"] for o in person.call("GET", "/auth/me")["organizations"]}
    assert roles == {"engineer", "viewer"}


def test_nobody_can_raise_their_own_rights(world):
    admin = world.join("admin")
    members = {m["user_id"]: m for m in admin.o("GET", "/members")}
    owner_id, admin_id = members[world.owner.user_id]["id"], members[admin.user_id]["id"]
    admin.o("PATCH", f"/members/{admin_id}", {"role_id": world.roles["owner"]}, 403)
    admin.o("PATCH", f"/members/{owner_id}", {"is_active": False}, 403)
    admin.o("POST", "/invitations", {"email": "x@example.com", "role_id": world.roles["owner"]}, 403)
    # A custom role that manages members but holds little else cannot hand out more than it has.
    limited = world.owner.o("POST", "/roles", {"name": "HR", "permissions": ["org.members"]}, 201)["id"]
    hr = world.join("viewer")
    hr_member = next(m for m in world.owner.o("GET", "/members") if m["user_id"] == hr.user_id)["id"]
    world.owner.o("PATCH", f"/members/{hr_member}", {"role_id": limited})
    hr.o("PATCH", f"/members/{hr_member}", {"role_id": world.roles["admin"]}, 403)
    hr.o("POST", "/roles", {"name": "Super", "permissions": ["cost.approve"]}, 403)


def test_the_last_owner_cannot_leave(world):
    me = next(m for m in world.owner.o("GET", "/members") if m["user_id"] == world.owner.user_id)["id"]
    assert world.owner.o("PATCH", f"/members/{me}", {"is_active": False}, 409)["error"]["code"] == "last_owner"
    world.owner.o("PATCH", f"/members/{me}", {"role_id": world.roles["viewer"]}, 409)


def test_deactivated_member_loses_access_at_once(world):
    e = world.join("engineer")
    e.p("GET", "/overview")
    member = next(m for m in world.owner.o("GET", "/members") if m["user_id"] == e.user_id)["id"]
    world.owner.o("PATCH", f"/members/{member}", {"is_active": False})
    e.p("GET", "/overview", expect=404)


def test_regional_profile(world):
    a = world.owner
    org = a.o("GET")
    assert org["country"] is None and org["timezone"] == "UTC"
    a.o("PATCH", "", {"version": org["version"], "timezone": "Mars/Base"}, 422)
    a.o("PATCH", "", {"version": org["version"], "weekend_days": [0, 1, 2, 3, 4, 5, 6]}, 422)
    new = a.o("PATCH", "", {"version": org["version"], "country": "IR", "timezone": "Asia/Tehran",
                            "calendar": "persian", "weekend_days": [4], "currency": "IRR"})
    assert new["weekend_days"] == [4]
    a.o("PATCH", "", {"version": org["version"], "country": "DE"}, 409)


def test_api_tokens(world):
    a = world.owner
    made = a.o("POST", "/api-tokens", {"name": "BI export"}, 201)
    c = TestClient(app, headers={"Authorization": f"Bearer {made['token']}"})
    base = f"{BASE}/orgs/{a.org}"
    assert c.get(f"{base}/projects").status_code == 200
    assert c.post(f"{base}/suppliers", json={"name": "X"}).status_code == 403  # read-only
    assert c.get(f"{base}/api-tokens").status_code == 403  # tokens cannot manage tokens
    assert c.get(f"{BASE}/auth/me").status_code == 403
    a.o("DELETE", f"/api-tokens/{made['id']}", expect=204)
    assert c.get(f"{base}/projects").status_code == 401


def test_rate_limit_on_sign_in(world, settings):
    settings.rate_limit_enabled = True
    settings.auth_attempts_per_minute = 3
    codes = [world.owner.http.post(BASE + "/auth/login", json={"email": "target@example.com", "password": "x" * 12}
                                   ).status_code for _ in range(5)]
    assert codes[:3] == [401] * 3 and codes[-1] == 429
