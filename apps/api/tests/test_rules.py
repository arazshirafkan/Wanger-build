"""Every intelligence rule: a case in which it must speak, and close cases in which it must stay silent."""

import datetime as dt
import itertools
from decimal import Decimal as D
from pathlib import Path

import pytest

from wanger.services.rules import RULES

from .conftest import World
from .test_finance import order, setup_budget

TODAY = dt.datetime.now(dt.UTC).date()


def day(n):
    return (TODAY + dt.timedelta(days=n)).isoformat()


@pytest.fixture
def a():
    """A running project that started two weeks ago, in an organization that works every day."""
    w = World(start_date=day(-14))
    org = w.owner.o("GET")
    w.owner.o("PATCH", "", {"version": org["version"], "weekend_days": []})
    w.owner.o("POST", f"/projects/{w.owner.project}/actions/activate", {})
    w.owner.p("PUT", "/schedule/data-date", {"data_date": day(0)})
    w.owner.supplier = w.owner.new_org("suppliers", name="Steel Co")["id"]
    w.owner.world = w
    return w.owner


def found(a, prefix):
    out = [i for i in a.p("GET", "/insights") if i["key"].split(":")[0] == prefix]
    for i in out:  # what every insight owes its reader
        assert i["method"] and i["action"] and i["evidence"] is not None and i["severity"] and i["confidence"]
    return out


def activity(a, code, days, **kw):
    return a.new("activities", code=code, name=code, duration_days=days, **kw)


def link(a, before, after):
    a.new("activity_dependencies", predecessor_id=before["id"], successor_id=after["id"])


def progress(a, act, percent, as_of, approve=True, **kw):
    p = a.new("progress_reports", activity_id=act["id"], as_of=as_of, percent_complete=str(percent), **kw)
    if approve:
        a.act("progress_reports", p["id"], "approve")
    return p


def steel(a, act, **kw):
    return order(a, a.supplier, [{"description": "Beams", "unit": "t", "quantity": "10", "unit_price": "5",
                                  "activity_id": act and act["id"]}], order_date=day(-10), **kw)


def deliver(a, po, expected, promised=None):
    return a.new("deliveries", purchase_order_id=po["id"], expected_date=expected, promised_date=promised or expected)


def test_late_delivery(a):
    act = activity(a, "A", 5, not_before=day(4))
    d = deliver(a, steel(a, act), day(3))
    assert not found(a, "late_delivery")
    v = a.get("deliveries", d["id"])["version"]
    v = a.p("PATCH", f"/deliveries/{d['id']}", {"version": v, "expected_date": day(6)})["record"]["version"]
    assert found(a, "late_delivery")[0]["impact_days"] == 3
    # A date in the past that nobody confirmed means "not before tomorrow", not "arrived".
    b = activity(a, "B", 9)
    deliver(a, steel(a, b), day(-5))
    late = next(i for i in found(a, "late_delivery") if i["params"]["activity"] == "B")
    assert late["severity"] in ("critical", "medium")


def test_material_not_arranged(a):
    po = steel(a, activity(a, "A", 5, not_before=day(5)))
    steel(a, activity(a, "FAR", 5, not_before=day(60)))
    assert [i["params"]["activity"] for i in found(a, "material_not_arranged")] == ["A"]
    deliver(a, po, day(3))
    assert not found(a, "material_not_arranged")


def test_over_budget(a):
    line = setup_budget(a, C="1000")["C"]
    item = {"description": "x", "unit": "ea", "quantity": "1", "budget_line_id": line}
    order(a, a.supplier, [item | {"unit_price": "1000"}])
    assert not found(a, "over_budget")
    order(a, a.supplier, [item | {"unit_price": "60"}])
    hit = found(a, "over_budget")[0]
    assert (hit["severity"], D(hit["impact_amount"])) == ("high", 60)


def test_finish_after_target(a):
    activity(a, "A", 5)
    p = a.o("GET", f"/projects/{a.project}")["record"]
    p = a.o("PATCH", f"/projects/{a.project}", {"version": p["version"], "target_finish": day(4)})["record"]
    assert not found(a, "finish_after_target")
    a.o("PATCH", f"/projects/{a.project}", {"version": p["version"], "target_finish": day(2)})
    hit = found(a, "finish_after_target")[0]
    assert hit["impact_days"] == 2 and hit["evidence"][0]["label"].startswith("A")


def test_stale_schedule(a):
    act = activity(a, "A", 5)
    assert not found(a, "stale_schedule")
    a.p("PUT", "/schedule/data-date", {"data_date": day(-15)})
    assert found(a, "stale_schedule")[0]["params"]["days"] == 15
    a.p("PATCH", f"/activities/{act['id']}", {"version": act["version"], "actual_start": day(-14),
                                              "actual_finish": day(-10)})
    assert not found(a, "stale_schedule")  # nothing is left to plan


def test_obligation_at_risk(a):
    con = a.new("contracts", title="C", value="1", currency="EUR")["id"]
    act = activity(a, "A", 5)
    a.new("contract_obligations", contract_id=con, title="In time", due_date=day(9), activity_id=act["id"])
    assert not found(a, "obligation_at_risk")
    a.new("contract_obligations", contract_id=con, title="Tight", due_date=day(2), activity_id=act["id"])
    a.new("contract_obligations", contract_id=con, title="Notice", due_date=day(-1))
    hits = {i["params"]["obligation"]: i["severity"] for i in found(a, "obligation_at_risk")}
    assert hits == {"Tight": "critical", "Notice": "high"}


def test_obligation_with_finished_work_still_needs_an_answer(a):
    con = a.new("contracts", title="C", value="1", currency="EUR")["id"]
    act = activity(a, "A", 5, actual_start=day(-14), actual_finish=day(-10))
    a.new("contract_obligations", contract_id=con, title="Handover", due_date=day(-1), activity_id=act["id"])
    assert found(a, "obligation_at_risk")[0]["severity"] == "high"


def test_unanswered_questions(a):
    soon, far = activity(a, "A", 5, not_before=day(5)), activity(a, "B", 5, not_before=day(40))
    a.new("rfis", subject="Later", question="?", activity_id=far["id"], due_date=day(20))
    a.new("rfis", subject="Now", question="?", activity_id=soon["id"])
    for q in a.p("GET", "/rfis?status=draft")["items"]:
        a.act("rfis", q["id"], "open")
    s = a.new("submittals", title="Mix design", activity_id=soon["id"])
    assert [i["params"]["activity"] for i in found(a, "unanswered_rfi")] == ["A"]
    assert found(a, "pending_submittal")[0]["evidence"][0]["id"] == s["id"]


def test_open_quality_issues(a):
    a.new("defects", title="Scratch", severity="minor", due_date=day(3))
    assert not found(a, "open_defect")
    a.new("defects", title="Late", severity="minor", due_date=day(-1))
    a.new("defects", title="Crack", severity="critical")
    assert sorted(i["severity"] for i in found(a, "open_defect")) == ["high", "medium"]


def test_uncontrolled_hazards(a):
    def hazard(title, likelihood, severity):
        body = {"assessed_on": day(-1), "likelihood": 5, "severity": 5, "controls": "x",
                "residual_likelihood": likelihood, "residual_severity": severity}
        a.new("hazards", title=title, assessments=[body] if likelihood else [])
    hazard("Low", 1, 4)
    assert not found(a, "hazard")
    hazard("Edge", 3, 5)
    hazard("Unknown", None, None)
    assert {i["params"]["score"]: i["severity"] for i in found(a, "hazard")} == {15: "critical", None: "high"}


def test_resource_conflicts(a):
    act = activity(a, "A", 9)
    person = a.new_org("people", name="Sam")["id"]
    base = {"person_id": person, "activity_id": act["id"], "start_date": day(1)}
    a.new("assignments", **base, end_date=day(4), allocation_percent="60")
    a.new("assignments", **base | {"start_date": day(5)}, end_date=day(9), allocation_percent="60")
    a.new_org("certifications", person_id=person, name="Lifting", expires_on=day(30))
    assert not found(a, "over_allocated") and not found(a, "expired_certificate")
    a.new("assignments", **base | {"start_date": day(3)}, end_date=day(6), allocation_percent="50")
    a.new_org("certifications", person_id=person, name="First aid", expires_on=day(-1))
    assert found(a, "over_allocated")[0]["params"]["percent"] == "110"
    assert found(a, "expired_certificate")[0]["params"]["certificate"] == "First aid"


def test_invoice_mismatch(a):
    po = order(a, a.supplier, [{"description": "x", "unit": "ea", "quantity": "10", "unit_price": "10"}])
    line = po["lines"][0]["id"]
    receipt = a.new("goods_receipts", purchase_order_id=po["id"], received_on=day(-1),
                    lines=[{"purchase_order_line_id": line, "accepted_quantity": "6"}])
    a.act("goods_receipts", receipt["id"], "post")
    for amount, expected in (("60", 0), ("15", 1)):
        inv = a.new("invoices", supplier_id=a.supplier, purchase_order_id=po["id"], invoice_date=day(-1),
                    currency="EUR", lines=[{"description": "x", "amount": amount, "purchase_order_line_id": line}])
        a.act("invoices", inv["id"], "submit", "approve")
        assert len(found(a, "invoice_mismatch")) == expected
    assert D(found(a, "invoice_mismatch")[0]["impact_amount"]) == 15


def test_pending_changes(a):
    co = a.new("change_orders", title="Stair", reason="Client", currency="EUR", schedule_impact_days=4,
               lines=[{"description": "x", "amount": "10"}])
    assert not found(a, "pending_change")
    a.act("change_orders", co["id"], "submit")
    assert found(a, "pending_change")[0]["impact_days"] == 4
    a.act("change_orders", co["id"], "reject")
    assert not found(a, "pending_change")


def test_missing_reports(a):
    assert found(a, "missing_reports")[0]["params"]["days"] == 14
    r = a.new("daily_reports", report_date=day(-3), summary="x")
    assert found(a, "missing_reports")  # a draft tells nobody anything
    a.act("daily_reports", r["id"], "submit")
    assert not found(a, "missing_reports")


def test_behind_plan(a):
    slow = activity(a, "SLOW", 20, actual_start=day(-10))
    progress(a, slow, 10, day(-1))
    progress(a, activity(a, "FINE", 20, actual_start=day(-10)), 40, day(-1))
    activity(a, "SHORT", 4, actual_start=day(-10))
    hits = found(a, "behind_plan")
    assert [h["evidence"][0]["id"] for h in hits] == [slow["id"]]
    assert hits[0]["params"]["expected"] in ("50", "55")


def test_implausible_progress(a):
    steady, jump = activity(a, "STEADY", 20), activity(a, "JUMP", 50)
    for act, percents in ((steady, (10, 45)), (jump, (10, 60))):
        progress(a, act, percents[0], day(-8))
        progress(a, act, percents[1], day(-4))
    hits = found(a, "implausible_progress")
    assert len(hits) == 1 and hits[0]["params"]["step"] == "50" and "JUMP" in hits[0]["params"]["activity"]


def test_progress_without_evidence(a):
    act = activity(a, "A", 20)
    report = a.new("daily_reports", report_date=day(-3), summary="x")["id"]
    progress(a, act, 5, day(-5), daily_report_id=report)
    photo = progress(a, act, 8, day(-4), approve=False)
    a.p("POST", "/attachments", expect=201, files={"file": ("a.txt", b"measured")},
        data={"entity_type": "progress_reports", "entity_id": photo["id"]})
    a.act("progress_reports", photo["id"], "approve")
    assert not found(a, "progress_without_evidence")
    progress(a, act, 10, day(-2))
    assert found(a, "progress_without_evidence")[0]["params"] == {"count": 1, "total": 3}


def test_unlinked_activities(a):
    acts = [activity(a, f"A{n}", 2) for n in range(5)]
    assert found(a, "unlinked_activities")[0]["params"] == {"count": 5, "total": 5}
    for one, two in itertools.pairwise(acts):
        link(a, one, two)
    assert not found(a, "unlinked_activities")


def test_near_critical(a):
    end = activity(a, "END", 1)
    for code, days in (("MAIN", 10), ("P1", 9), ("P2", 8), ("P3", 3)):
        link(a, activity(a, code, days), end)
    assert not found(a, "near_critical")
    link(a, activity(a, "P4", 7), end)
    assert found(a, "near_critical")[0]["params"]["count"] == 3


def test_cost_ahead_of_progress(a):
    frame = a.new("work_items", code="1", name="Frame")["id"]
    inner = a.new("work_items", code="1.1", name="Cores", parent_id=frame)["id"]
    act = activity(a, "A", 10, work_item_id=inner)
    b = a.new("budgets", name="B")
    line = a.new("budget_lines", budget_id=b["id"], code="F", name="Frame", original_amount="1000", work_item_id=frame)
    a.act("budgets", b["id"], "submit", "approve")

    def spend(amount):
        e = a.new("expenses", description="x", expense_date=day(-1), amount=amount, currency="EUR",
                  budget_line_id=line["id"])
        a.act("expenses", e["id"], "submit", "approve")
    progress(a, act, 40, day(-2))
    spend("500")
    assert not found(a, "cost_ahead")
    spend("200")
    hit = found(a, "cost_ahead")[0]
    assert (hit["params"]["spent"], hit["params"]["done"]) == ("70", "40")
    assert D(hit["impact_amount"]) == 750  # 700 / 40 % = 1,750


def test_cash_shortfall(a):
    setup_budget(a, C="1000")
    activity(a, "A", 90)
    assert not found(a, "cash_shortfall")  # no income is recorded, so there is nothing to compare with
    main = a.new("contracts", title="Client", kind="main", value="1500", currency="EUR", end_date=day(75))
    a.act("contracts", main["id"], "submit", "activate")
    assert not found(a, "cash_shortfall")
    bill = a.new("invoices", supplier_id=a.supplier, invoice_date=day(-1), due_date=day(0), currency="EUR",
                 lines=[{"description": "Crane", "amount": "2000"}])
    a.act("invoices", bill["id"], "submit", "approve")
    hit = found(a, "cash_shortfall")[0]
    assert hit["severity"] == "high" and D(hit["impact_amount"]) > 0 and hit["assumptions"]


def test_contract_growth(a):
    con = a.new("contracts", title="Sub", value="1000", currency="EUR", supplier_id=a.supplier)
    a.act("contracts", con["id"], "submit", "activate")

    def change(amount):
        co = a.new("change_orders", title="x", reason="x", currency="EUR", contract_id=con["id"],
                   lines=[{"description": "x", "amount": amount}])
        a.act("change_orders", co["id"], "submit", "approve")
    change("90")
    assert not found(a, "contract_growth")
    change("120")
    assert found(a, "contract_growth")[0]["severity"] == "high"
    inv = a.new("invoices", supplier_id=a.supplier, contract_id=con["id"], invoice_date=day(-1), currency="EUR",
                lines=[{"description": "x", "amount": "1300"}])
    a.act("invoices", inv["id"], "submit", "approve")
    assert D(found(a, "contract_overbilled")[0]["impact_amount"]) == 90


def test_often_late_supplier(a):
    for n in range(3):
        po = steel(a, None)
        d = deliver(a, po, day(-20), promised=day(-10 - n))
        r = a.new("goods_receipts", purchase_order_id=po["id"], delivery_id=d["id"], received_on=day(-6 - n),
                  lines=[{"purchase_order_line_id": po["lines"][0]["id"], "accepted_quantity": "10"}])
        if n == 2:
            deliver(a, steel(a, activity(a, "A", 5, not_before=day(12))), day(10))
            assert not found(a, "often_late_supplier")  # two receipts prove nothing
        a.act("goods_receipts", r["id"], "post")
    hit = found(a, "often_late_supplier")[0]
    assert hit["params"] == {"supplier": "Steel Co", "days": 4, "activity": "A"} and not found(a, "late_delivery")


def test_rules_need_their_permissions(a):
    setup_budget(a, C="1000")
    e = a.new("expenses", description="x", expense_date=day(-1), amount="5000", currency="EUR")
    a.act("expenses", e["id"], "submit", "approve")
    assert found(a, "over_budget")
    engineer = a.world.join("engineer")
    assert not {i["category"] for i in engineer.p("GET", "/insights")} & {"budget"}


def test_every_rule_is_covered_here():
    source = Path(__file__).read_text()
    names = {fn.__name__ for _, fn in RULES}
    assert len(names) == 22
    assert [n for n in sorted(names) if f"def test_{n}(" not in source] == []
