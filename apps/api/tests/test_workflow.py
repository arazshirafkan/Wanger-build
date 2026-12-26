"""The 16-step acceptance workflow from the product specification, with real roles and stored records."""

import io
from decimal import Decimal as D

from pypdf import PdfWriter

from .conftest import World


def pdf(pages=1):
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(200, 200)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def test_complete_project_workflow():
    w = World(target_finish="2026-04-30")  # 1-2, 4: account, organization, project
    pm, qs, buyer, site, inspector = (w.join(r) for r in (  # 3: members
        "project_manager", "quantity_surveyor", "procurement_manager", "site_manager", "inspector"))
    pm.o("POST", f"/projects/{pm.project}/actions/activate", {})

    root = pm.new("work_items", code="1", name="Structure")  # 5: WBS
    pkg = pm.new("work_items", code="1.1", name="Slab", kind="work_package", parent_id=root["id"])

    found = pm.new("activities", code="A10", name="Foundations", duration_days=10, work_item_id=pkg["id"])  # 6
    slab = pm.new("activities", code="A20", name="Slab", duration_days=5, work_item_id=pkg["id"])
    done = pm.new("activities", code="M1", name="Structure complete", is_milestone=True)
    pm.new("activity_dependencies", predecessor_id=found["id"], successor_id=slab["id"])
    pm.new("activity_dependencies", predecessor_id=slab["id"], successor_id=done["id"])
    pm.new("schedule_baselines", name="Contract programme")
    task = pm.new("tasks", title="Confirm setting-out", assignee_id=site.user_id, activity_id=found["id"])
    assert any(t["id"] == task["id"] for t in site.o("GET", "/my-work"))
    s = pm.p("GET", "/schedule")
    assert s["summary"]["forecast_finish"] == "2026-03-20" and s["summary"]["critical_count"] == 3

    est = qs.new("estimates", name="Budget estimate", currency="EUR", overhead_percent="10")  # 7: BoQ
    qs.new("estimate_lines", estimate_id=est["id"], code="C1", section="Concrete", description="Slab C30", unit="m3",
           material_rate="100", labour_rate="50", measurements=[{"length": "20", "width": "10", "height": "0.25"}])
    qs.act("estimates", est["id"], "submit")
    qs.act("estimates", est["id"], "approve", expect=403)
    pm.act("estimates", est["id"], "approve")

    budget = qs.p("POST", f"/estimates/{est['id']}/budget", {}, 201)["id"]  # 8: budget
    qs.act("budgets", budget, "submit")
    pm.act("budgets", budget, "approve")
    concrete = next(r for r in qs.p("GET", "/cost-report")["rows"] if r["name"] == "Concrete")
    assert D(concrete["original"]) == 7500

    supplier = buyer.new_org("suppliers", name="Ready Mix")  # 9: supplier and order
    buyer.o("POST", f"/suppliers/{supplier['id']}/actions/approve", {})
    po = buyer.new("purchase_orders", title="Concrete", supplier_id=supplier["id"], order_date="2026-03-02",
                   currency="EUR", lines=[{"description": "C30", "unit": "m3", "quantity": "50", "unit_price": "95",
                                           "budget_line_id": concrete["id"], "activity_id": slab["id"]}])
    buyer.act("purchase_orders", po["id"], "submit", "approve", "issue")

    rep = site.new("daily_reports", report_date="2026-03-13", summary="Foundations complete", weather="rain",
                   delays="Pump late", workforce=[{"trade": "Concrete", "headcount": 6, "hours": "8",
                                                   "activity_id": found["id"]}])  # 10: daily report
    site.act("daily_reports", rep["id"], "submit")
    assert any(a["id"] == rep["id"] for a in pm.p("GET", "/overview")["approvals"])
    pm.act("daily_reports", rep["id"], "approve")
    site.p("PATCH", f"/daily_reports/{rep['id']}", {"version": 99, "summary": "x"}, 409)

    drawing = site.new("documents", number="S-101", title="Slab plan", kind="drawing", discipline="Structural")  # 11
    revs = [site.p("POST", f"/documents/{drawing['id']}/revisions", expect=201, data={"label": x},
                   files={"file": ("s101.pdf", pdf())})["id"] for x in "AB"]
    pm.act("document_revisions", revs[0], "approve")
    pm.act("document_revisions", revs[1], "approve")
    assert pm.get("document_revisions", revs[0])["status"] == "superseded"
    assert pm.get("documents", drawing["id"])["current_revision_id"] == revs[1]

    ins = inspector.new("inspections", title="Foundation check", activity_id=found["id"], items=[
        {"requirement": "Cover 40 mm", "is_critical": True}, {"requirement": "Level"}])  # 12: inspection
    inspector.act("inspections", ins["id"], "pass", expect=422, inspected_on="2026-03-13")
    items = [{"id": x["id"], "requirement": x["requirement"], "is_critical": x["is_critical"],
              "result": "fail" if n == 0 else "pass", "remark": "Measured 30 mm" if n == 0 else None}
             for n, x in enumerate(ins["items"])]
    inspector.p("PATCH", f"/inspections/{ins['id']}", {"version": ins["version"], "items": items})
    inspector.act("inspections", ins["id"], "pass", expect=422, inspected_on="2026-03-13")
    inspector.act("inspections", ins["id"], "fail", inspected_on="2026-03-13")
    defect = pm.p("GET", f"/defects?inspection_id={ins['id']}")["items"][0]
    assert defect["severity"] == "critical" and defect["description"] == "Measured 30 mm"

    claim = site.new("progress_reports", activity_id=found["id"], as_of="2026-03-13", percent_complete="100",
                     daily_report_id=rep["id"], inspection_id=ins["id"])  # 13: review progress
    assert D(pm.get("activities", found["id"])["percent_complete"]) == 0  # a claim changes nothing
    pm.act("progress_reports", claim["id"], "approve")
    act = pm.get("activities", found["id"])
    assert D(act["percent_complete"]) == 100 and act["actual_finish"] == "2026-03-13"

    pm.p("PUT", "/schedule/data-date", {"data_date": "2026-03-16"})  # 14: dashboards follow
    over = pm.p("GET", "/overview")
    assert D(over["cost"]["totals"]["committed"]) == 4750
    assert round(float(over["schedule"]["percent_complete"])) == 67
    assert over["open"]["defects"] == 1 and over["site"][0]["labour_hours"] == "48.00"

    risk = pm.new("project_risks", title="Rain", category="schedule", probability=4, impact=3)  # 15: risk
    assert risk["score"] == 12
    keys = {i["key"].split(":")[0] for i in pm.p("GET", "/insights")}
    assert "open_defect" in keys

    w.join("engineer", on_project=False).o("GET", f"/projects/{pm.project}/overview", expect=404)  # 16
    assert len(w.owner.o("GET", "/audit")["items"]) == 50
