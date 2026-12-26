"""Tests run against a real PostgreSQL database as a role without superuser or BYPASSRLS rights."""

import os
import tempfile
import uuid
from itertools import count

import psycopg

_url = os.environ.get("WANGER_TEST_DATABASE_URL", "postgresql+psycopg://wanger:wanger@localhost:5432/wanger_test")
_server, _name = _url.rsplit("/", 1)
_name += "_" + os.environ.get("PYTEST_XDIST_WORKER", "main")  # one database per parallel worker
assert "test" in _name, "refusing to recreate a database that is not a test database"
if os.environ.get("PYTEST_XDIST_WORKER") or "PYTEST_XDIST_TESTRUNUID" not in os.environ:
    with psycopg.connect(f"{_server.replace('+psycopg', '')}/postgres", autocommit=True) as _c:
        _c.execute(f'drop database if exists "{_name}" with (force)')
        _c.execute(f'create database "{_name}"')
_url = f"{_server}/{_name}"
os.environ.update({
    "WANGER_ENVIRONMENT": "test",
    "WANGER_DATABASE_URL": _url,
    "WANGER_RATE_LIMIT_ENABLED": "false",
    "WANGER_STORAGE_PATH": tempfile.mkdtemp(prefix="wanger-files-"),
    "WANGER_AI_PROVIDER": "local",
})

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from alembic import command
from wanger.core.config import get_settings
from wanger.core.db import get_engine, new_session, set_system
from wanger.main import app

BASE = "/api/v1"
_n = count(1)


@pytest.fixture(scope="session", autouse=True)
def database():
    with get_engine().connect() as c:
        row = c.execute(text("select rolsuper, rolbypassrls from pg_roles where rolname = current_user")).one()
        assert row == (False, False), "tests must not run as a role that ignores row-level security"
    command.upgrade(Config("alembic.ini"), "head")
    yield


@pytest.fixture
def db():
    session = new_session()
    set_system(session)
    yield session
    session.close()


@pytest.fixture
def settings():
    s = get_settings()
    saved = dict(s.__dict__)
    yield s
    s.__dict__.update(saved)


class Api:
    """A signed-in browser session bound to one organization and, optionally, one project."""

    def __init__(self, email: str, name: str = "Person"):
        self.http = TestClient(app, headers={"X-Wanger-Client": "test"}, raise_server_exceptions=False)
        self.email, self.password = email, "correct-horse-battery"
        self.me = self.call("POST", "/auth/register", {"email": email, "name": name, "password": self.password}, 201)
        self.user_id = self.me["user"]["id"]
        self.org = self.project = None

    def call(self, method, path, body=None, expect=200, **kw):
        r = self.http.request(method, BASE + path, json=body, **kw)
        assert r.status_code == expect, f"{method} {path}: {r.status_code} {r.text[:800]}"
        return r.json() if r.content and r.headers.get("content-type", "").startswith("application/json") else r

    def o(self, method, path="", body=None, expect=200, **kw):
        return self.call(method, f"/orgs/{self.org}{path}", body, expect, **kw)

    def p(self, method, path="", body=None, expect=200, **kw):
        return self.o(method, f"/projects/{self.project}{path}", body, expect, **kw)

    def new(self, resource, expect=201, **body):
        out = self.p("POST", f"/{resource}", body, expect)
        return out["record"] if expect == 201 else out

    def new_org(self, resource, expect=201, **body):
        out = self.o("POST", f"/{resource}", body, expect)
        return out["record"] if expect == 201 else out

    def act(self, resource, record_id, *actions, expect=200, **data):
        for a in actions:
            out = self.p("POST", f"/{resource}/{record_id}/actions/{a}", {"data": data}, expect)
        return out["record"] if expect == 200 else out

    def get(self, resource, record_id):
        return self.p("GET", f"/{resource}/{record_id}")["record"]


class World:
    """An organization with an owner and one project; ``join`` adds members with a role."""

    def __init__(self, currency="EUR", **project):
        n = next(_n)
        self.owner = Api(f"owner{n}-{uuid.uuid4().hex[:6]}@example.com", f"Owner {n}")
        self.owner.org = self.owner.call("POST", "/orgs", {"name": f"Org {n}", "currency": currency}, 201)["id"]
        self.roles = {r["key"]: r["id"] for r in self.owner.o("GET", "/roles")}
        self.owner.project = self.owner.o("POST", "/projects", {
            "code": "P1", "name": f"Project {n}", "currency": currency, "start_date": "2026-03-02", **project
        }, 201)["record"]["id"]

    def join(self, role, on_project=True):
        n = next(_n)
        person = Api(f"{role}{n}-{uuid.uuid4().hex[:6]}@example.com", f"{role} {n}")
        link = self.owner.o("POST", "/invitations", {"email": person.email, "role_id": self.roles[role]}, 201)["link"]
        person.call("POST", "/auth/invitations/accept", {"token": link.split("#")[1]})
        person.org = self.owner.org
        if on_project:
            self.owner.p("PUT", "/team", {"user_id": person.user_id})
            person.project = self.owner.project
        return person


@pytest.fixture
def world():
    return World()


@pytest.fixture
def make_world():
    return World
