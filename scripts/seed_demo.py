"""Create a clearly labelled demonstration organization through the public API.

    uv run --project apps/api python scripts/seed_demo.py --url http://localhost:8000

Nothing here runs by itself and the application never shows sample records: this script signs up a new account and
works like any other client, so everything it creates has passed the same rules as real data.
"""

import argparse
import datetime as dt
import io
import json
import uuid

import httpx
from pypdf import PdfWriter


class Client:
    def __init__(self, url: str, email: str, name: str, password: str):
        self.http = httpx.Client(base_url=f"{url}/api/v1", headers={"X-Wanger-Client": "seed"}, timeout=60)
        self.email = email
        self.user = self.call("POST", "/auth/register", {"email": email, "name": name, "password": password})["user"]
        self.org = self.project = ""

    def call(self, method: str, path: str, body=None, **kw):
        r = self.http.request(method, path, json=body, **kw)
        if r.status_code >= 400:
            raise SystemExit(f"{method} {path}: {r.status_code} {r.text}\n{json.dumps(body, default=str)[:400]}")
        return r.json() if r.content else None

    def o(self, method: str, path: str, body=None, **kw):
        return self.call(method, f"/orgs/{self.org}{path}", body, **kw)

    def p(self, method: str, path: str, body=None, **kw):
        return self.o(method, f"/projects/{self.project}{path}", body, **kw)

    def new(self, resource: str, **body):
        return self.p("POST", f"/{resource}", body)["record"]

    def act(self, resource: str, record: dict, *actions: str, **data):
        for a in actions:
            record = self.p("POST", f"/{resource}/{record['id']}/actions/{a}", {"data": data})["record"]
        return record


def pdf(pages: int = 1) -> bytes:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(842, 595)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def seed(url: str, email: str, password: str) -> dict:
    today = dt.date.today()
    start = today - dt.timedelta(days=today.weekday() + 56)

    def day(n: int) -> str:
        return (start + dt.timedelta(days=n)).isoformat()

    local, domain = email.split("@")
    c = Client(url, email, "Demo Owner", password)
    c.org = c.call("POST", "/orgs", {
        "name": "Demo Contractors (sample data)", "currency": "EUR", "timezone": "Europe/Lisbon",
        "measurement_system": "metric", "separation_of_duties": False})["id"]
    c.project = c.o("POST", "/projects", {
        "code": "RVS", "name": "Riverside School Extension", "currency": "EUR", "start_date": day(0),
        "target_finish": day(150), "project_type": "Education", "client_name": "Sample Client", "location": "Site A",
        "description": "Sample project created by scripts/seed_demo.py"})["record"]["id"]
    c.p("POST", "/actions/activate", {})
    roles = {r["key"]: r["id"] for r in c.o("GET", "/roles")}
    site = Client(url, f"{local}+site@{domain}", "Demo Site Manager", password)
    link = c.o("POST", "/invitations", {"email": site.email, "role_id": roles["site_manager"]})["link"]
    site.call("POST", "/auth/invitations/accept", {"token": link.split("#")[1]})
    site.org, site.project = c.org, c.project
    c.p("PUT", "/team", {"user_id": site.user["id"], "responsibility": "Site operations"})

    wbs = {}
    for code, name, parent in [("1", "Substructure", None), ("1.1", "Excavation", "1"), ("1.2", "Foundations", "1"),
                               ("2", "Superstructure", None), ("2.1", "Frame", "2"), ("2.2", "Roof", "2"),
                               ("3", "Envelope and fit-out", None)]:
        wbs[code] = c.new("work_items", code=code, name=name, kind="element" if parent is None else "work_package",
                          parent_id=wbs[parent]["id"] if parent else None)
    acts = {}
    for code, name, days, w in [("A10", "Site set-up", 5, "1"), ("A20", "Bulk excavation", 10, "1.1"),
                                ("A30", "Foundations", 15, "1.2"), ("A40", "Ground slab", 8, "1.2"),
                                ("A50", "Steel frame", 20, "2.1"), ("A60", "Upper floors", 12, "2.1"),
                                ("A70", "Roof structure", 10, "2.2"), ("A80", "Roof covering", 8, "2.2"),
                                ("A90", "External walls", 18, "3"), ("A100", "Windows", 10, "3"),
                                ("A110", "Building services", 25, "3"), ("A120", "Internal finishes", 20, "3")]:
        acts[code] = c.new("activities", code=code, name=name, duration_days=days, work_item_id=wbs[w]["id"])
    acts["M1"] = c.new("activities", code="M1", name="Practical completion", is_milestone=True)
    for a, b, kind, lag in [("A10", "A20", "FS", 0), ("A20", "A30", "FS", 0), ("A30", "A40", "FS", 0),
                            ("A40", "A50", "FS", 3), ("A50", "A60", "SS", 8), ("A50", "A70", "FS", 0),
                            ("A70", "A80", "FS", 0), ("A60", "A90", "FS", 0), ("A90", "A100", "SS", 6),
                            ("A80", "A110", "FS", 0), ("A110", "A120", "SS", 10), ("A100", "A120", "FS", 0),
                            ("A120", "M1", "FS", 0), ("A110", "M1", "FS", 0)]:
        c.new("activity_dependencies", predecessor_id=acts[a]["id"], successor_id=acts[b]["id"], kind=kind,
              lag_days=lag)
    c.new("schedule_baselines", name="Contract programme")

    est = c.new("estimates", name="Tender estimate", currency="EUR", overhead_percent="8", contingency_percent="5",
                basis="Sample quantities and rates for demonstration only")
    for code, section, text, unit, qty, mat, lab, eq, w in [
        ("E10", "Groundworks", "Bulk excavation, disposal off site", "m3", "1450", "0", "6.5", "11.2", "1.1"),
        ("E20", "Concrete", "Reinforced foundations C30/37", "m3", "210", "128", "64", "18", "1.2"),
        ("E30", "Concrete", "Ground slab 200 mm", "m2", "1180", "31", "17", "4", "1.2"),
        ("E40", "Structure", "Structural steel frame, erected", "t", "86", "1850", "620", "240", "2.1"),
        ("E50", "Structure", "Composite upper floors", "m2", "960", "58", "24", "9", "2.1"),
        ("E60", "Envelope", "Standing seam roof", "m2", "1240", "72", "31", "6", "2.2"),
        ("E70", "Envelope", "Aluminium windows", "m2", "310", "410", "85", "12", "3"),
        ("E80", "Services", "Mechanical and electrical services", "m2", "2100", "145", "82", "10", "3")]:
        c.new("estimate_lines", estimate_id=est["id"], code=code, section=section, description=text, unit=unit,
              entered_quantity=qty, material_rate=mat, labour_rate=lab, equipment_rate=eq, waste_percent="3",
              work_item_id=wbs[w]["id"])
    c.act("estimates", est, "submit", "approve")
    budget = {"id": c.p("POST", f"/estimates/{est['id']}/budget", {})["id"]}
    c.act("budgets", budget, "submit", "approve")
    lines = {r["name"]: r["id"] for r in c.p("GET", "/cost-report")["rows"]}

    names = ["Northline Steel (sample)", "Granite Concrete (sample)", "Atlas Structures (sample)"]
    sup = {}
    for n in names:
        sup[n] = c.o("POST", "/suppliers", {"name": n, "kind": "supplier", "currency": "EUR"})["record"]
        c.o("POST", f"/suppliers/{sup[n]['id']}/actions/approve", {})
    rfq = c.new("rfqs", title="Structural steel", due_date=day(30),
                lines=[{"description": "Frame steel S355", "unit": "t", "quantity": "86",
                        "budget_line_id": lines["Structure"], "activity_id": acts["A50"]["id"]},
                       {"description": "Edge protection", "unit": "m", "quantity": "240",
                        "budget_line_id": lines["Structure"]}],
                suppliers=[{"supplier_id": sup[names[0]]["id"]}, {"supplier_id": sup[names[2]]["id"]}])
    rfq = c.act("rfqs", rfq, "issue")
    a, b = (x["id"] for x in rfq["lines"])
    for n, prices, lead in [(names[0], ("2390", "38"), 35), (names[2], ("2310", "44"), 60)]:
        c.new("quotations", rfq_id=rfq["id"], supplier_id=sup[n]["id"], quoted_on=day(25), currency="EUR",
              lead_time_days=lead, lines=[{"rfq_line_id": a, "unit_price": prices[0]},
                                          {"rfq_line_id": b, "unit_price": prices[1]}])
    concrete = c.new("purchase_orders", title="Ready-mixed concrete", supplier_id=sup[names[1]]["id"],
                     order_date=day(12), promised_date=day(35), currency="EUR",
                     lines=[{"description": "C30/37", "unit": "m3", "quantity": "450", "unit_price": "126",
                             "budget_line_id": lines["Concrete"], "activity_id": acts["A30"]["id"]}])
    concrete = c.act("purchase_orders", concrete, "submit", "approve", "issue")
    steel = c.new("purchase_orders", title="Structural steel frame", supplier_id=sup[names[0]]["id"],
                  order_date=day(32), promised_date=day(60), currency="EUR",
                  lines=[{"description": "Frame steel S355", "unit": "t", "quantity": "86", "unit_price": "2390",
                          "budget_line_id": lines["Structure"], "activity_id": acts["A50"]["id"]}])
    steel = c.act("purchase_orders", steel, "submit", "approve", "issue")
    c.new("deliveries", purchase_order_id=steel["id"], promised_date=day(60), expected_date=day(72),
          carrier_reference="SAMPLE-01")
    rec = c.new("goods_receipts", purchase_order_id=concrete["id"], received_on=day(40), delivery_note="DN-118",
                lines=[{"purchase_order_line_id": concrete["lines"][0]["id"], "accepted_quantity": "212"}])
    c.act("goods_receipts", rec, "post")
    inv = c.new("invoices", supplier_id=sup[names[1]]["id"], purchase_order_id=concrete["id"], invoice_date=day(44),
                due_date=day(74), currency="EUR", supplier_reference="GC-2041", lines=[
                    {"description": "C30/37, 212 m3", "amount": "26712", "budget_line_id": lines["Concrete"],
                     "purchase_order_line_id": concrete["lines"][0]["id"]}])
    c.act("invoices", inv, "submit", "approve")
    c.new("payments", invoice_id=inv["id"], paid_on=day(50), amount="15000", method="Bank transfer")

    for n, (code, pct, began, upto) in enumerate([("A10", 100, 0, 4), ("A20", 100, 7, 18), ("A30", 100, 21, 45),
                                                  ("A40", 40, 46, 53)]):
        started = c.p("GET", f"/activities/{acts[code]['id']}")["record"]
        c.p("PATCH", f"/activities/{started['id']}", {"version": started["version"], "actual_start": day(began)})
        rep = site.new("daily_reports", report_date=day(upto), summary=f"Sample report {n + 1}: {code}",
                       weather=["clear", "rain", "cloudy", "wind"][n], weather_hours_lost="2" if n == 1 else None,
                       workforce=[{"trade": "Groundworks", "headcount": 6 + n, "hours": "8",
                                   "activity_id": acts[code]["id"]}])
        site.act("daily_reports", rep, "submit")
        c.act("daily_reports", rep, "approve")
        pr = site.new("progress_reports", activity_id=acts[code]["id"], as_of=day(upto), percent_complete=str(pct),
                      daily_report_id=rep["id"])
        c.act("progress_reports", pr, "approve")
    pending = site.new("daily_reports", report_date=day(55), summary="Sample report: slab preparation",
                       weather="cloudy", workforce=[{"trade": "Concrete", "headcount": 9, "hours": "8"}])
    site.act("daily_reports", pending, "submit")
    c.p("PUT", "/schedule/data-date", {"data_date": day(56)})

    drawing = c.new("documents", number="S-101", title="Foundation plan", kind="drawing", discipline="Structural")
    for label in "AB":
        rev = c.p("POST", f"/documents/{drawing['id']}/revisions", data={"label": label, "change_note": "Sample sheet"},
                  files={"file": ("S-101.pdf", pdf(), "application/pdf")})
        c.p("POST", f"/document_revisions/{rev['id']}/actions/approve", {})
    rfi = c.new("rfis", subject="Slab edge detail at grid C", question="Which upstand height applies at grid C/4?",
                priority="high", assignee_id=c.user["id"], due_date=day(50), drawing_id=drawing["id"],
                activity_id=acts["A40"]["id"])
    c.act("rfis", rfi, "open")
    ins = c.new("inspections", title="Reinforcement check, bay 2", activity_id=acts["A40"]["id"], planned_on=day(54),
                inspector_id=site.user["id"], items=[{"requirement": "Cover 40 mm", "is_critical": True},
                                                      {"requirement": "Spacers fixed"}])
    items = [{**{k: x[k] for k in ("id", "requirement", "is_critical")}, "result": r, "remark": note}
             for x, r, note in zip(ins["items"], ("fail", "pass"), ("Measured 28 mm", None), strict=True)]
    c.p("PATCH", f"/inspections/{ins['id']}", {"version": ins["version"], "items": items})
    c.p("POST", f"/inspections/{ins['id']}/actions/fail", {"data": {"inspected_on": day(54)}})
    c.new("project_risks", title="Late steel delivery", category="procurement", probability=4, impact=4,
          cost_exposure="38000", days_exposure=10, activity_id=acts["A50"]["id"], owner_id=c.user["id"])
    c.new("project_risks", title="High water table", category="other", probability=2, impact=3)
    c.new("tasks", title="Confirm crane lifting plan", assignee_id=c.user["id"], priority="high", due_date=day(58))
    c.new("tasks", title="Order temporary fencing", assignee_id=site.user["id"], due_date=day(60))
    co = c.new("change_orders", title="Additional plant room", reason="Client request (sample)", origin="client",
               currency="EUR", schedule_impact_days=5, activity_id=acts["A110"]["id"],
               lines=[{"description": "Extra services", "budget_line_id": lines["Services"], "amount": "24500"}])
    c.act("change_orders", co, "submit")

    main = c.new("contracts", title="Main contract (sample)", kind="main", value="1450000", currency="EUR",
                 retention_percent="5", end_date=day(170))
    c.act("contracts", main, "submit", "activate")
    bill = c.new("invoices", direction="receivable", supplier_id=sup[names[2]]["id"], contract_id=main["id"],
                 invoice_date=day(48), due_date=day(78), currency="EUR",
                 lines=[{"description": "Valuation 1 (sample)", "amount": "96000", "tax_percent": "20"}])
    c.act("invoices", bill, "submit", "approve")
    c.new("retention_releases", invoice_id=bill["id"], amount="2400", reason="Half at practical completion (sample)")
    sent = c.new("transmittals", subject="Foundation drawings (sample)", recipient="Granite Concrete (sample)",
                 purpose="construction", items=[{"document_id": drawing["id"]}])
    c.act("transmittals", sent, "send")
    c.new("model_issues", title="Duct crosses beam B14 (sample)", kind="clash", priority="high", due_date=day(66))
    return {"email": email, "site_email": site.email, "org": c.org, "project": c.project, "client": c, "rfq": rfq["id"],
            "steel": steel["id"], "estimate": est["id"], "activities": {k: v["id"] for k, v in acts.items()}}


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--url", default="http://localhost:8000")
    args.add_argument("--email", default=f"demo-{uuid.uuid4().hex[:6]}@example.com")
    args.add_argument("--password", default="demo-password-only")
    a = args.parse_args()
    out = seed(a.url, a.email, a.password)
    print(f"Demo organization ready. Sign in as {out['email']} or {out['site_email']} (password: {a.password})")
    print(f"{a.url}/o/{out['org']}/p/{out['project']}")
