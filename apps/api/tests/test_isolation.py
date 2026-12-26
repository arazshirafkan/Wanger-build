"""Cross-tenant access must be impossible: through the API, through references, and in the database itself."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from wanger.core.db import new_session, set_tenant
from wanger.core.resource import REGISTRY
from wanger.main import app
from wanger.models import TENANT_TABLES, LedgerEntry, Project, Supplier, Task


@pytest.fixture(scope="module")
def two():
    from .conftest import World
    a, b = World(), World()
    return a, b


@pytest.mark.parametrize("role", ["owner", "project_manager"])
@pytest.mark.parametrize("half", [0, 1])
def test_every_project_route_refuses_outsiders(two, role, half):
    """Walk the whole OpenAPI document: no operation may answer a member of another organization."""
    a, b = two
    who = b.owner if role == "owner" else b.join(role)
    fill = {"org_id": a.owner.org, "project_id": a.owner.project}
    checked = 0
    for path, methods in list(app.openapi()["paths"].items())[half::2]:
        if "{org_id}" not in path:
            continue
        url = path
        for name in [p.split("}")[0] for p in path.split("{")[1:]]:
            url = url.replace("{" + name + "}", str(fill.get(name, uuid.uuid4())))
        for method in methods:
            r = who.http.request(method.upper(), url, json={})
            assert r.status_code in (404, 422), f"{method} {path} -> {r.status_code}"
            assert a.owner.org not in r.text and "Org " not in r.text
            checked += 1
    assert checked > 175


def test_valid_bodies_are_refused_too(two):
    """422 above could hide a missing check, so repeat with well-formed requests."""
    a, b = two
    path = f"/orgs/{a.owner.org}/projects/{a.owner.project}"
    b.owner.call("POST", f"{path}/tasks", {"title": "intrusion"}, 404)
    b.owner.call("POST", f"/orgs/{a.owner.org}/suppliers", {"name": "intrusion"}, 404)
    b.owner.call("GET", f"{path}/overview", expect=404)
    b.owner.call("POST", f"{path}/impact", {"kind": "activity_delay", "record_id": str(uuid.uuid4()), "days": 1}, 404)
    # Their own organization id combined with someone else's project id.
    b.owner.call("GET", f"/orgs/{b.owner.org}/projects/{a.owner.project}/overview", expect=404)
    task = a.owner.new("tasks", title="secret")
    b.owner.p("GET", f"/tasks/{task['id']}", expect=404)
    b.owner.p("PATCH", f"/tasks/{task['id']}", {"version": 1, "title": "x"}, 404)
    b.owner.p("DELETE", f"/tasks/{task['id']}", expect=404)
    b.owner.p("POST", f"/tasks/{task['id']}/actions/complete", {}, 404)


def test_records_cannot_point_at_another_organization(two):
    a, b = two
    foreign = b.owner.new_org("suppliers", name="Foreign Ltd")["id"]
    a.owner.new("purchase_orders", 422, title="x", supplier_id=foreign, order_date="2026-03-02", currency="EUR")
    a.owner.new("tasks", 422, title="x", assignee_id=b.owner.user_id)
    activity = b.owner.new("activities", code="A", name="A")["id"]
    a.owner.new("tasks", 422, title="x", activity_id=activity)
    a.owner.p("PUT", "/team", {"user_id": b.owner.user_id}, 422)


def test_records_cannot_point_at_another_project(two):
    a = two[0].owner
    activity = a.new("activities", code="ISO", name="here")["id"]
    first, a.project = a.project, a.o("POST", "/projects", {
        "code": uuid.uuid4().hex[:6], "name": "Other", "currency": "EUR", "start_date": "2026-01-05"}, 201)["record"]["id"]
    a.new("tasks", 422, title="x", activity_id=activity)
    a.p("GET", f"/activities/{activity}", expect=404)
    a.project = first


def test_projects_are_private_inside_an_organization(world):
    engineer = world.join("engineer", on_project=False)
    assert engineer.o("GET", "/projects")["total"] == 0
    engineer.o("GET", f"/projects/{world.owner.project}", expect=404)
    pm = world.join("project_manager", on_project=False)
    pm.o("PATCH", f"/projects/{world.owner.project}", {"version": 1, "name": "hijack"}, 404)
    pm.o("POST", f"/projects/{world.owner.project}/actions/activate", {}, 404)
    engineer.project = world.owner.project
    engineer.p("GET", "/overview", expect=404)
    assert engineer.o("GET", "/portfolio")["total"] == 0
    world.owner.p("PUT", "/team", {"user_id": engineer.user_id})
    engineer.p("GET", "/overview")
    assert engineer.o("GET", "/projects")["total"] == 1


def test_files_are_private(two):
    a, b = two
    doc = a.owner.new("documents", number="F-1", title="Plan")["id"]
    rev = a.owner.p("POST", f"/documents/{doc}/revisions", expect=201, files={"file": ("a.txt", b"private")},
                    data={"label": "A"})["id"]
    url = f"/orgs/{a.owner.org}/projects/{a.owner.project}/document_revisions/{rev}/file"
    assert a.owner.call("GET", url).content == b"private"
    b.owner.call("GET", url, expect=404)
    b.owner.p("GET", f"/document_revisions/{rev}/file", expect=404)
    assert TestClient(app).get("/api/v1" + url).status_code == 401


# --- the database on its own ---------------------------------------------------------------------------------


def test_every_tenant_table_has_forced_row_security(db):
    rows = {r[0]: (r[1], r[2]) for r in db.execute(text(
        "select relname, relrowsecurity, relforcerowsecurity from pg_class where relkind = 'r'"))}
    assert [t for t in TENANT_TABLES if rows[t] != (True, True)] == []


def test_queries_without_a_tenant_filter_return_nothing_foreign(two):
    a, b = two
    a.owner.new_org("suppliers", name="Mine")
    with new_session() as s:
        assert s.scalars(select(Supplier)).all() == []  # no tenant chosen
        assert s.scalars(select(Project)).all() == []
        set_tenant(s, uuid.UUID(b.owner.org))
        assert {str(x.organization_id) for x in s.scalars(select(Project))} == {b.owner.org}
        s.commit()  # context must survive into the next transaction of the same session
        assert {str(x.organization_id) for x in s.scalars(select(Project))} == {b.owner.org}


def test_tenant_context_does_not_leak_through_the_connection_pool(two):
    a, _ = two
    for _ in range(30):
        with new_session() as s:
            set_tenant(s, uuid.UUID(a.owner.org))
            assert s.scalars(select(Project)).first()
        with new_session() as s:
            assert s.scalars(select(Project)).first() is None


def test_database_refuses_cross_tenant_writes_and_references(two):
    a, b = two
    with new_session() as s:
        set_tenant(s, uuid.UUID(a.owner.org))
        s.add(Supplier(organization_id=uuid.UUID(b.owner.org), name="x", kind="supplier", status="prospective"))
        with pytest.raises(DBAPIError, match="row-level security"):
            s.flush()
    with new_session() as s:
        set_tenant(s, uuid.UUID(a.owner.org))
        s.add(Task(organization_id=uuid.UUID(a.owner.org), project_id=uuid.UUID(b.owner.project), title="x",
                   priority="normal", status="todo"))
        with pytest.raises(IntegrityError, match="foreign key"):
            s.flush()


def test_ledger_and_audit_log_cannot_be_rewritten(world, db):
    world.owner.new("tasks", title="x")
    for table in ("audit_logs", "ledger_entries"):
        for sql in (f"truncate {table} cascade",) + ((f"delete from {table}", f"update {table} set created_at = now()")
                                                     if table == "audit_logs" else ()):
            with pytest.raises(DBAPIError, match="append-only"):
                db.execute(text(sql))
            db.rollback()
    assert LedgerEntry.__tablename__ in TENANT_TABLES


# --- permissions ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("role,can,cannot", [
    ("engineer", ["tasks", "rfis", "defects"], ["budgets", "purchase_orders", "contracts", "estimates"]),
    ("inspector", ["inspections", "defects", "rfis"], ["tasks", "daily_reports", "budgets", "incidents"]),
    ("site_manager", ["daily_reports", "incidents", "tasks"], ["budgets", "purchase_orders", "change_orders"]),
    ("viewer", [], ["tasks", "rfis", "daily_reports", "budgets", "inspections"]),
])
def test_role_matrix(world, role, can, cannot):
    person = world.join(role)
    bodies = {"tasks": {"title": "x"}, "rfis": {"subject": "x", "question": "?"}, "defects": {"title": "x"},
              "inspections": {"title": "x"}, "incidents": {"title": "x", "occurred_at": "2026-03-02T08:00:00Z",
                                                           "description": "x"},
              "daily_reports": {"report_date": "2026-03-02", "summary": "x"}, "budgets": {"name": "x"}}
    for resource in can:
        person.new(resource, **bodies[resource])
    for resource in cannot:
        body = bodies.get(resource)
        if body:
            person.new(resource, 403, **body)
        else:
            person.p("GET", f"/{resource}", expect=403)


def test_cost_figures_do_not_leak_to_roles_without_cost_access(world):
    engineer = world.join("engineer")
    overview = engineer.p("GET", "/overview")
    assert "cost" not in overview and overview["health"]["cost"] is None
    for path in ("/cost-report", "/ledger", "/budgets", "/invoices", "/cost-report/export"):
        engineer.p("GET", path, expect=403)
    assert not any(i["category"] == "budget" for i in engineer.p("GET", "/insights"))


def test_project_role_replaces_organization_role(world):
    person = world.join("viewer")
    person.new("tasks", 403, title="x")
    world.owner.p("PUT", "/team", {"user_id": person.user_id, "role_id": world.roles["project_manager"]})
    person.new("tasks", title="x")
    person.o("POST", "/projects", {"code": "Z", "name": "Z", "currency": "EUR", "start_date": "2026-01-01"}, 403)


def test_project_role_never_grants_organization_administration(world):
    person = world.join("viewer")
    world.owner.p("PUT", "/team", {"user_id": person.user_id, "role_id": world.roles["owner"]})
    assert not [x for x in person.p("GET", "/access")["permissions"] if x.startswith("org.") and x != "org.read"]
    person.o("GET", "/audit", expect=403)


def test_separation_of_duties(world):
    org = world.owner.o("GET")
    world.owner.o("PATCH", "", {"version": org["version"], "separation_of_duties": True})
    pm = world.join("project_manager")
    e = pm.new("expenses", description="x", expense_date="2026-03-02", amount="10", currency="EUR")
    pm.act("expenses", e["id"], "submit")
    assert "approve" not in pm.p("GET", f"/expenses/{e['id']}")["actions"]
    assert pm.act("expenses", e["id"], "approve", expect=403)["error"]["code"] == "separation_of_duties"
    world.owner.act("expenses", e["id"], "approve")


def test_editing_a_colleagues_draft_does_not_allow_approving_it(world):
    org = world.owner.o("GET")
    world.owner.o("PATCH", "", {"version": org["version"], "separation_of_duties": True})
    pm, other = world.join("project_manager"), world.join("project_manager")
    e = pm.new("expenses", description="x", expense_date="2026-03-02", amount="10", currency="EUR")
    e = other.p("PATCH", f"/expenses/{e['id']}", {"version": e["version"], "amount": "9000"})["record"]
    pm.act("expenses", e["id"], "submit")
    assert other.act("expenses", e["id"], "approve", expect=403)["error"]["code"] == "separation_of_duties"
    assert not [x for x in other.p("GET", "/overview")["approvals"] if x["id"] == e["id"]]
    assert [x for x in world.owner.p("GET", "/overview")["approvals"] if x["id"] == e["id"]]


def test_the_approver_of_an_invoice_cannot_also_pay_it(world):
    org = world.owner.o("GET")
    world.owner.o("PATCH", "", {"version": org["version"], "separation_of_duties": True})
    pm, clerk = world.join("project_manager"), world.join("project_manager")
    supplier = pm.new_org("suppliers", name="S")["id"]
    inv = pm.new("invoices", supplier_id=supplier, invoice_date="2026-03-02", currency="EUR",
                 lines=[{"description": "x", "amount": "100"}])
    pm.act("invoices", inv["id"], "submit")
    clerk.act("invoices", inv["id"], "approve")
    pay = {"invoice_id": inv["id"], "paid_on": "2026-03-03", "amount": "100", "method": "transfer"}
    assert clerk.new("payments", 403, **pay)["error"]["code"] == "separation_of_duties"
    world.owner.new("payments", **pay)


def test_every_register_requires_its_read_permission(world):
    nobody = world.owner.o("POST", "/roles", {"name": "Nothing", "permissions": ["project.read"]}, 201)["id"]
    person = world.join("viewer")
    world.owner.p("PUT", "/team", {"user_id": person.user_id, "role_id": nobody})
    for name, res in REGISTRY.items():
        if res.project_scoped and res.area != "project":
            person.p("GET", f"/{name}", expect=403)
