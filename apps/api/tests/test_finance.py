from decimal import Decimal as D

import pytest

from .conftest import World


def setup_budget(a, **lines):
    b = a.new("budgets", name="Control budget")
    out = {c: a.new("budget_lines", budget_id=b["id"], code=c, name=c, original_amount=v)["id"]
           for c, v in lines.items()}
    a.act("budgets", b["id"], "submit", "approve")
    return out


def order(a, supplier, lines, **kw):
    po = a.new("purchase_orders", **{"title": "Order", "supplier_id": supplier, "order_date": "2026-03-02",
                                     "currency": "EUR", "lines": lines} | kw)
    a.act("purchase_orders", po["id"], "submit", "approve", "issue")
    return a.get("purchase_orders", po["id"])


def report(a, code=None):
    r = a.p("GET", "/cost-report")
    row = r["totals"] if code is None else next(x for x in r["rows"] if x["code"] == code)
    return {k: D(v) for k, v in row.items() if k in r["totals"]}


@pytest.fixture
def a(world):
    world.owner.supplier = world.owner.new_org("suppliers", name="Steel Co")["id"]
    return world.owner


def test_order_delivery_invoice_and_payment_are_four_different_things(a):
    line = setup_budget(a, STEEL="10000")["STEEL"]
    po = order(a, a.supplier, [{"description": "Rebar", "unit": "t", "quantity": "10", "unit_price": "800",
                                "tax_percent": "10", "budget_line_id": line}])
    pol = po["lines"][0]["id"]
    r = report(a, "STEEL")
    assert (r["committed"], r["received"], r["actual"], r["paid"]) == (8800, 0, 0, 0)

    grn = a.new("goods_receipts", purchase_order_id=po["id"], received_on="2026-03-10",
                lines=[{"purchase_order_line_id": pol, "accepted_quantity": "6", "rejected_quantity": "1"}])
    assert report(a, "STEEL")["received"] == 0  # a draft receipt has no effect
    a.act("goods_receipts", grn["id"], "post")
    r = report(a, "STEEL")
    assert (r["received"], r["actual"], r["paid"]) == (5280, 0, 0)

    inv = a.new("invoices", supplier_id=a.supplier, purchase_order_id=po["id"], invoice_date="2026-03-12",
                currency="EUR", lines=[{"description": "Rebar", "amount": "4800", "tax_percent": "10",
                                        "purchase_order_line_id": pol}])
    a.act("invoices", inv["id"], "submit", "approve")
    r = report(a, "STEEL")
    assert (r["actual"], r["paid"], r["outstanding"], r["open_commitment"]) == (5280, 0, 5280, 3520)

    a.new("payments", invoice_id=inv["id"], paid_on="2026-03-20", amount="1000")
    r = report(a, "STEEL")
    assert (r["actual"], r["paid"], r["outstanding"]) == (5280, 1000, 4280)
    assert a.p("GET", f"/purchase_orders/{po['id']}/match")[0]["status"] == "awaiting"
    kinds = [x["kind"] for x in a.p("GET", f"/ledger?budget_line_id={line}")["items"]]
    assert sorted(kinds) == ["actual", "commitment", "payment", "receipt"]


def test_receipts_cannot_exceed_the_order_and_returns_reopen_it(a):
    po = order(a, a.supplier, [{"description": "Doors", "unit": "ea", "quantity": "10", "unit_price": "100"}])
    pol = po["lines"][0]["id"]

    def receive(qty, kind="receipt", expect=200, rejected="0"):
        g = a.new("goods_receipts", purchase_order_id=po["id"], received_on="2026-03-10", kind=kind,
                  lines=[{"purchase_order_line_id": pol, "accepted_quantity": qty, "rejected_quantity": rejected}])
        return a.act("goods_receipts", g["id"], "post", expect=expect)

    receive("8", rejected="2")
    assert receive("3", expect=422)["error"]["code"] == "over_receipt"
    receive("9", "return", 422)
    receive("3", "return")
    receive("5")
    line = a.p("GET", f"/purchase_orders/{po['id']}/receivable")[0]
    assert D(line["held"]) == 10 and D(line["open"]) == 0


def test_payment_rules(a):
    inv = a.new("invoices", supplier_id=a.supplier, invoice_date="2026-03-12", currency="EUR",
                lines=[{"description": "Work", "amount": "100"}])
    pay = {"invoice_id": inv["id"], "paid_on": "2026-03-20"}
    a.new("payments", 409, **pay, amount="50")  # not approved yet
    a.act("invoices", inv["id"], "submit", "approve")
    assert a.new("payments", 422, **pay, amount="100.01")["error"]["code"] == "overpayment"
    a.new("payments", 422, **pay, amount="0")
    a.new("payments", 422, **pay, amount="0.001")
    a.new("payments", 422, **pay, amount="-5")
    p = a.new("payments", **pay, amount="60")
    a.new("payments", 422, **pay, amount="60")
    a.act("invoices", inv["id"], "void", expect=409)
    a.act("payments", p["id"], "void")
    assert D(a.get("invoices", inv["id"])["paid_amount"]) == 0
    a.act("invoices", inv["id"], "void")
    r = report(a)
    assert r["actual"] == r["paid"] == 0
    assert a.p("GET", "/ledger")["total"] == 4  # entries were reversed, never removed


def test_split_payments_never_drift_from_cost(a):
    lines = setup_budget(a, X="100", Y="100", Z="100")
    inv = a.new("invoices", supplier_id=a.supplier, invoice_date="2026-03-12", currency="EUR", lines=[
        {"description": c, "amount": "33.33", "tax_percent": "19", "budget_line_id": i} for c, i in lines.items()])
    a.act("invoices", inv["id"], "submit", "approve")
    total = D(a.get("invoices", inv["id"])["total"])
    first = a.new("payments", invoice_id=inv["id"], paid_on="2026-03-20", amount="17.77")
    a.new("payments", invoice_id=inv["id"], paid_on="2026-03-20", amount="40.01")
    a.act("payments", first["id"], "void")
    a.new("payments", invoice_id=inv["id"], paid_on="2026-03-20", amount=str(total - D("40.01")))
    for code in lines:
        r = report(a, code)
        assert r["paid"] == r["actual"] and r["outstanding"] == 0


def test_recoverable_tax_is_not_a_cost(a):
    inv = a.new("invoices", supplier_id=a.supplier, invoice_date="2026-03-12", currency="EUR", tax_recoverable=True,
                lines=[{"description": "x", "amount": "100", "tax_percent": "20"}])
    a.act("invoices", inv["id"], "submit", "approve")
    a.new("payments", invoice_id=inv["id"], paid_on="2026-03-20", amount="120")
    r = report(a)
    assert (r["actual"], r["paid"]) == (100, 100)


def test_foreign_currency_uses_the_dated_rate_and_keeps_it(a):
    e = a.new("expenses", description="Hire", expense_date="2026-03-15", amount="100", currency="USD")
    a.act("expenses", e["id"], "submit")
    err = a.act("expenses", e["id"], "approve", expect=422)["error"]
    assert err["code"] == "exchange_rate_missing"
    for day, rate in (("2026-03-01", "0.90"), ("2026-03-14", "0.92"), ("2026-03-16", "0.99")):
        a.new_org("exchange_rates", base="USD", quote="EUR", rate=rate, effective_on=day, source="Central bank")
    a.act("expenses", e["id"], "approve")
    assert report(a)["actual"] == 92
    a.new_org("exchange_rates", base="USD", quote="EUR", rate="0.50", effective_on="2026-03-15", source="Late entry")
    assert report(a)["actual"] == 92  # history is not revalued
    entry = a.p("GET", "/ledger")["items"][0]
    assert "Central bank" in entry["rate_source"] and "2026-03-14" in entry["rate_source"]
    inverse = a.o("GET", "/exchange?amount=100&source=EUR&target=USD&on=2026-03-02")
    assert "inverse" in inverse["rate_source"] and D(inverse["result"]) == D("111.11")


def test_currencies_without_minor_units():
    a = World(currency="JPY").owner
    s = a.new_org("suppliers", name="S")["id"]
    po = order(a, s, [{"description": "x", "unit": "ea", "quantity": "3", "unit_price": "33.5"}], currency="JPY")
    assert D(po["total"]) == 101
    inv = a.new("invoices", supplier_id=s, invoice_date="2026-03-12", currency="JPY",
                lines=[{"description": "x", "amount": "100"}])
    a.act("invoices", inv["id"], "submit", "approve")
    a.new("payments", 422, invoice_id=inv["id"], paid_on="2026-03-20", amount="1.5")


def test_budget_changes_only_through_revisions(a):
    line = setup_budget(a, C="1000")["C"]
    rec = a.get("budget_lines", line)
    a.p("PATCH", f"/budget_lines/{line}", {"version": rec["version"], "original_amount": "5000"}, 409)
    a.p("DELETE", f"/budget_lines/{line}", expect=409)
    a.p("PATCH", f"/budget_lines/{line}", {"version": rec["version"], "forecast_to_complete": "1200"})
    r = report(a, "C")
    assert (r["original"], r["forecast"], r["variance"]) == (1000, 1200, -200)
    rev = a.new("budget_revisions", title="More", reason="Scope", lines=[{"budget_line_id": line, "amount": "300"}])
    assert report(a, "C")["revised"] == 1000
    a.act("budget_revisions", rev["id"], "submit", "approve")
    r = report(a, "C")
    assert (r["original"], r["approved_changes"], r["revised"], r["variance"]) == (1000, 300, 1300, 100)


def test_change_order_revises_contract_and_budget_with_a_trail(a):
    line = setup_budget(a, C="1000")["C"]
    con = a.new("contracts", title="Frame", value="5000", currency="EUR", supplier_id=a.supplier)
    a.act("contracts", con["id"], "submit", "activate")
    co = a.new("change_orders", title="Extra stair", reason="Client", currency="EUR", contract_id=con["id"], lines=[
        {"description": "Stair", "amount": "250", "budget_line_id": line},
        {"description": "Omit ramp", "amount": "-50", "budget_line_id": line}])
    assert D(co["amount"]) == 200
    a.act("change_orders", co["id"], "submit")
    assert report(a, "C")["revised"] == 1000  # submitting approves nothing
    a.act("change_orders", co["id"], "approve")
    assert report(a, "C")["revised"] == 1200
    assert D(a.get("contracts", con["id"])["approved_changes"]) == 200
    rev = a.p("GET", "/budget_revisions")["items"][0]
    assert rev["change_order_id"] == co["id"] and co["number"] in rev["reason"]


def test_closing_and_cancelling_orders(a):
    line = setup_budget(a, C="1000")["C"]
    items = [{"description": "x", "unit": "ea", "quantity": "1", "unit_price": "400", "budget_line_id": line}]
    first = order(a, a.supplier, items)
    a.act("purchase_orders", first["id"], "cancel")
    assert report(a, "C")["committed"] == 0
    second = order(a, a.supplier, items)
    inv = a.new("invoices", supplier_id=a.supplier, purchase_order_id=second["id"], invoice_date="2026-03-12",
                currency="EUR", lines=[{"description": "x", "amount": "390", "budget_line_id": line}])
    a.act("invoices", inv["id"], "submit", "approve")
    a.act("purchase_orders", second["id"], "cancel", expect=409)
    a.act("purchase_orders", second["id"], "close")
    r = report(a, "C")
    assert (r["committed"], r["open_commitment"], r["actual"]) == (390, 0, 390)


def test_forecast_uses_exposure_when_the_budget_is_exceeded(a):
    line = setup_budget(a, C="1000")["C"]
    for price in ("700", "600"):
        order(a, a.supplier, [{"description": "x", "unit": "ea", "quantity": "1", "unit_price": price,
                               "budget_line_id": line}])
    row = a.p("GET", "/cost-report")["rows"][0]
    assert row["forecast_method"] == "exposure" and D(row["variance"]) == -300
    insight = next(i for i in a.p("GET", "/insights") if i["key"].startswith("over_budget"))
    assert insight["severity"] == "critical" and D(insight["impact_amount"]) == 300
    assert insight["evidence"][0]["id"] == line and insight["method"]


def test_tender_from_request_to_order(a):
    b = a.new_org("suppliers", name="Other Co")["id"]
    a.new_org("exchange_rates", base="GBP", quote="EUR", rate="1.20", effective_on="2026-01-01", source="Bank")
    rfq = a.new("rfqs", title="Windows", lines=[{"description": "W1", "unit": "ea", "quantity": "10"},
                                                {"description": "W2", "unit": "ea", "quantity": "5"}],
                suppliers=[{"supplier_id": a.supplier}, {"supplier_id": b}])
    a.act("rfqs", rfq["id"], "issue")
    l1, l2 = (x["id"] for x in rfq["lines"])
    q1 = a.new("quotations", rfq_id=rfq["id"], supplier_id=a.supplier, quoted_on="2026-03-01", currency="EUR",
               lead_time_days=10, lines=[{"rfq_line_id": l1, "unit_price": "100"}, {"rfq_line_id": l2, "unit_price": "50"}])
    q2 = a.new("quotations", rfq_id=rfq["id"], supplier_id=b, quoted_on="2026-03-01", currency="GBP",
               lines=[{"rfq_line_id": l1, "unit_price": "80"}])
    stranger = a.new_org("suppliers", name="Uninvited")["id"]
    a.new("quotations", 422, rfq_id=rfq["id"], supplier_id=stranger, quoted_on="2026-03-01", currency="EUR", lines=[])
    cmp = a.p("GET", f"/rfqs/{rfq['id']}/comparison")
    assert [D(x["total"]) for x in cmp["bids"]] == [1250, 960]
    assert cmp["lowest_complete"] == q1["id"]  # the cheaper bid is incomplete, so it is not called lowest
    a.act("quotations", q1["id"], "award")
    assert a.get("quotations", q2["id"])["status"] == "declined"
    po = a.p("GET", "/purchase_orders")["items"][0]
    assert po["status"] == "draft" and D(po["total"]) == 1250 and report(a)["committed"] == 0


def test_receivables_do_not_count_as_cost(a):
    inv = a.new("invoices", direction="receivable", supplier_id=a.supplier, invoice_date="2026-03-12", currency="EUR",
                lines=[{"description": "Valuation 1", "amount": "9000"}])
    a.act("invoices", inv["id"], "submit", "approve")
    a.new("payments", invoice_id=inv["id"], paid_on="2026-03-20", amount="9000")
    assert report(a)["actual"] == report(a)["paid"] == 0


# --- retention, contract commitments and cash flow -----------------------------------------------------------


def invoice(a, amount, expect=201, submit=True, **kw):
    body = {"supplier_id": a.supplier, "invoice_date": "2026-03-12", "currency": "EUR",
            "lines": [{"description": "x", "amount": amount}]} | kw
    inv = a.new("invoices", expect, **body)
    if submit and expect == 201:
        a.act("invoices", inv["id"], "submit", "approve")
        return a.get("invoices", inv["id"])
    return inv


def pay(a, inv, amount, expect=201):
    return a.new("payments", expect, invoice_id=inv["id"], paid_on="2026-03-20", amount=amount)


def test_retention_cannot_be_paid_before_it_is_released(a):
    con = a.new("contracts", title="Frame", value="5000", currency="EUR", supplier_id=a.supplier, retention_percent="5")
    a.act("contracts", con["id"], "submit", "activate")
    inv = invoice(a, "1000", contract_id=con["id"], lines=[{"description": "x", "amount": "1000", "tax_percent": "20"}])
    assert (D(inv["retention_percent"]), D(inv["retention_amount"]), D(inv["total"])) == (5, 50, 1200)
    refused = pay(a, inv, "1200", 422)["error"]
    assert refused["code"] == "overpayment" and "50.00 is held as retention" in refused["message"]
    pay(a, inv, "1150")
    pay(a, inv, "0.01", 422)
    a.new("retention_releases", 422, invoice_id=inv["id"], amount="50.01", reason="Completion")
    first = a.new("retention_releases", invoice_id=inv["id"], amount="25", reason="Practical completion")
    pay(a, inv, "25", 422)  # a draft releases nothing
    a.act("retention_releases", first["id"], "submit", "approve")
    second = a.new("retention_releases", invoice_id=inv["id"], amount="25", reason="Defects period over")
    third = a.new("retention_releases", invoice_id=inv["id"], amount="10", reason="Entered twice")
    a.act("retention_releases", second["id"], "submit", "approve")
    a.act("retention_releases", third["id"], "submit")
    a.act("retention_releases", third["id"], "approve", expect=422)
    paid = pay(a, inv, "50")
    a.act("retention_releases", second["id"], "void", expect=409)
    a.act("payments", paid["id"], "void")
    a.act("retention_releases", second["id"], "void")
    s = a.p("GET", f"/contracts/{con['id']}/statement")
    assert [D(s[k]) for k in ("billed", "retention_held", "paid", "payable_now", "to_bill")] == [1000, 25, 1150, 25, 4000]
    r = report(a)
    assert (r["actual"], r["paid"], r["outstanding"]) == (1200, 1150, 50)  # retention stays a cost and a debt


def test_retention_rounds_like_every_other_amount(a):
    inv = invoice(a, "333.33", retention_percent="7.5")
    assert D(inv["retention_amount"]) == D("25.00")
    inv = invoice(a, "0", submit=False, lines=[{"description": "x", "amount": "10.005", "tax_percent": "50"}])
    assert (D(inv["subtotal"]), D(inv["tax_amount"]), D(inv["total"])) == (D("10.01"), D("5.01"), D("15.02"))


def test_a_contract_with_a_budget_line_is_a_commitment(a):
    line = setup_budget(a, S="10000", X="500")
    con = a.new("contracts", title="Facade", value="8000", currency="EUR", supplier_id=a.supplier,
                budget_line_id=line["S"], end_date="2026-12-01")
    assert report(a, "S")["committed"] == 0
    a.act("contracts", con["id"], "submit", "activate")
    assert report(a, "S")["open_commitment"] == 8000
    co = a.new("change_orders", title="Louvres", reason="Client", currency="EUR", contract_id=con["id"],
               schedule_impact_days=10, lines=[{"description": "Louvres", "amount": "600"}])
    a.act("change_orders", co["id"], "submit", "approve")
    invoice(a, "0", contract_id=con["id"], lines=[{"description": "Stage 1", "amount": "3000"},
                                                  {"description": "Extra", "amount": "100", "budget_line_id": line["X"]}])
    s, x = report(a, "S"), report(a, "X")
    assert (s["committed"], s["actual"], s["open_commitment"]) == (8600, 3000, 5600)
    assert (x["actual"], x["open_commitment"]) == (100, 0)
    statement = a.p("GET", f"/contracts/{con['id']}/statement")
    assert statement["revised_end_date"] == "2026-12-11" and D(statement["revised"]) == 8600
    a.act("contracts", con["id"], "complete")
    assert (report(a, "S")["committed"], report(a, "S")["open_commitment"]) == (3000, 0)


def test_contract_rules(a):
    line = setup_budget(a, S="10000")["S"]
    a.new("contracts", 422, title="Client", kind="main", value="1", currency="EUR", budget_line_id=line)
    main = a.new("contracts", title="Client", kind="main", value="1000", currency="EUR")
    sub = a.new("contracts", title="Sub", value="1000", currency="EUR")
    invoice(a, "10", 422, contract_id=main["id"])
    invoice(a, "10", 422, contract_id=sub["id"], direction="receivable")
    invoice(a, "10", 422, contract_id=sub["id"], currency="USD")
    inv = invoice(a, "10", submit=False, contract_id=sub["id"])
    a.act("invoices", inv["id"], "submit")
    a.act("invoices", inv["id"], "approve", expect=409)  # the contract is still a draft


def test_an_order_invoice_must_say_what_it_bills(a):
    lines = setup_budget(a, C="1000", D="1000")
    po = order(a, a.supplier, [{"description": "x", "unit": "ea", "quantity": "1", "unit_price": "400",
                                "budget_line_id": lines["C"]}])
    pol = po["lines"][0]["id"]
    vague = invoice(a, "400", submit=False, purchase_order_id=po["id"])
    assert a.act("invoices", vague["id"], "submit", expect=422)["error"]["code"] == "unmatched_line"
    moved = invoice(a, "0", submit=False, purchase_order_id=po["id"], lines=[
        {"description": "x", "amount": "400", "purchase_order_line_id": pol, "budget_line_id": lines["D"]}])
    a.act("invoices", moved["id"], "submit", expect=422)
    invoice(a, "0", purchase_order_id=po["id"], lines=[
        {"description": "x", "amount": "400", "purchase_order_line_id": pol},
        {"description": "Crane day", "amount": "90", "budget_line_id": lines["D"]}])
    assert (report(a, "C")["actual"], report(a, "C")["open_commitment"]) == (400, 0)
    assert (report(a, "D")["actual"], report(a, "D")["open_commitment"]) == (90, 0)


def test_cash_flow_adds_up_and_says_what_it_assumes(a):
    line = setup_budget(a, C="1200")["C"]
    a.new_org("exchange_rates", base="USD", quote="EUR", rate="0.5", effective_on="2026-01-01", source="Bank")
    paid = invoice(a, "300", lines=[{"description": "x", "amount": "300", "budget_line_id": line}])
    pay(a, paid, "100")
    invoice(a, "80", currency="USD", due_date="2099-05-10",
            lines=[{"description": "x", "amount": "80", "budget_line_id": line}])
    order(a, a.supplier, [{"description": "x", "unit": "ea", "quantity": "1", "unit_price": "500",
                           "budget_line_id": line}], promised_date="2099-03-15")
    income = invoice(a, "1000", direction="receivable", retention_percent="10")
    pay(a, income, "400")
    flow = a.p("GET", "/cash-flow")
    months = {r["month"][:7]: r for r in flow["months"]}
    assert (D(months["2026-03"]["paid"]), D(months["2026-03"]["received"])) == (100, 400)
    assert D(months["2099-05"]["due_out"]) == 40 and D(months["2099-03"]["planned_out"]) == 500
    total = {k: D(v) for k, v in flow["totals"].items()}
    assert total == {"received": 400, "paid": 100, "due_in": 500, "due_out": 240, "planned_in": 0, "planned_out": 860}
    assert total["paid"] + total["due_out"] + total["planned_out"] == 1200  # exactly the forecast cost
    assert D(flow["position"]) == 300 and D(flow["retention_held"]["receivable"]) == 100
    assert D(flow["months"][-1]["cumulative"]) == 400 + 500 - 1200 and len(flow["assumptions"]) == 4
    invoice(a, "5", direction="receivable", currency="JPY")
    assert a.p("GET", "/cash-flow")["currencies_without_rate"] == ["JPY"]
    for kind in ("csv", "xlsx", "pdf"):
        assert a.p("GET", f"/cash-flow/export?format={kind}").content


def test_the_working_day_follows_the_organizations_time_zone(a, monkeypatch):
    import datetime as dt
    from types import SimpleNamespace

    from wanger.services import finance

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime(2026, 5, 1, 23, 30, tzinfo=dt.UTC).astimezone(tz)

    monkeypatch.setattr(finance.dt, "datetime", Clock)
    day = {z: finance.today(SimpleNamespace(org=SimpleNamespace(timezone=z))) for z in ("Asia/Tehran", "America/Lima")}
    assert day == {"Asia/Tehran": dt.date(2026, 5, 2), "America/Lima": dt.date(2026, 5, 1)}
