import io
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from wanger.core.errors import AppError
from wanger.services import exports


@pytest.fixture
def a(world):
    world.owner.est = world.owner.new("estimates", name="Tender", currency="EUR", overhead_percent="10",
                                      contingency_percent="5", tax_percent="20")["id"]
    return world.owner


def line(a, **kw):
    return a.new("estimate_lines", **{"estimate_id": a.est, "code": "01", "description": "Concrete", "unit": "m3"} | kw)


def test_quantity_from_measurement_sheet(a):
    x = line(a, waste_percent="5", material_rate="100", labour_rate="20.50", measurements=[
        {"description": "Slab", "length": "10", "width": "5", "height": "0.2"},
        {"description": "Columns", "count": "4", "length": "0.4", "width": "0.4", "height": "3"},
        {"description": "Void", "length": "1", "width": "1", "height": "0.2", "is_deduction": True}])
    assert x["quantity_source"] == "measurement"
    assert D(x["net_quantity"]) == D("11.72") and D(x["gross_quantity"]) == D("12.306")
    assert D(x["unit_rate"]) == D("120.50") and D(x["amount"]) == D("1482.87")


def test_totals_cascade_and_follow_every_edit(a):
    x = line(a, entered_quantity="10", material_rate="100")
    e = a.get("estimates", a.est)
    assert [D(e[k]) for k in ("direct_cost", "overhead_amount", "contingency_amount", "tax_amount", "total")] == \
        [1000, 100, 55, 231, 1386]
    a.p("PATCH", f"/estimate_lines/{x['id']}", {"version": x["version"], "entered_quantity": "20"})
    assert D(a.get("estimates", a.est)["direct_cost"]) == 2000
    a.p("DELETE", f"/estimate_lines/{x['id']}", expect=204)
    assert D(a.get("estimates", a.est)["total"]) == 0


def test_formula_quantity_is_inspectable(a):
    x = line(a, formula="L*W*T", variables={"L": 12.5, "W": "4", "T": "0.15"}, material_rate="1")
    assert x["quantity_source"] == "formula" and D(x["net_quantity"]) == D("7.5")
    assert x["formula"] == "L*W*T"
    line(a, expect=422, formula="L*Q", variables={"L": 1})
    p = a.p("POST", "/formula", {"formula": "L*Q", "variables": {"L": 2}})
    assert p == {"variables": ["L", "Q"], "missing": ["Q"], "result": None}


def test_too_precise_input_is_an_error_not_a_rounding(a):
    line(a, expect=422, entered_quantity="1.1234567")


def test_catalog_items_must_match_unit_and_currency(a):
    item = a.new_org("catalog_items", code="C30", description="Concrete", unit="m3", material_rate="90",
                     currency="EUR", source="Quote 12", priced_on="2026-01-10")["id"]
    assert D(line(a, catalog_item_id=item, entered_quantity="2")["amount"]) == 180
    line(a, expect=422, catalog_item_id=item, unit="m2")


def test_revision_history_and_comparison(a):
    line(a, code="A", entered_quantity="10", material_rate="10")
    line(a, code="B", entered_quantity="1", material_rate="5")
    a.act("estimates", a.est, "submit", "approve")
    line(a, expect=409, code="C")
    rev = a.p("POST", f"/estimates/{a.est}/revise", expect=201)["id"]
    a.p("POST", f"/estimates/{a.est}/revise", expect=409)
    rows = {x["code"]: x for x in a.p("GET", f"/estimate_lines?estimate_id={rev}")["items"]}
    x = rows["A"]
    a.p("PATCH", f"/estimate_lines/{x['id']}", {"version": x["version"], "entered_quantity": "12", "material_rate": "11"})
    a.p("DELETE", f"/estimate_lines/{rows['B']['id']}", expect=204)
    c = {r["code"]: r for r in a.p("GET", f"/estimates/{a.est}/compare/{rev}")["rows"]}
    assert c["B"]["state"] == "removed" and D(c["A"]["change"]) == 32
    assert (D(c["A"]["quantity_effect"]), D(c["A"]["rate_effect"])) == (20, 12)
    a.act("estimates", rev, "submit", "approve")
    assert a.get("estimates", a.est)["status"] == "superseded"


def test_budget_from_estimate(a):
    line(a, code="A", section="Structure", entered_quantity="10", material_rate="10")
    line(a, code="B", section="Finishes", entered_quantity="1", material_rate="50")
    a.p("POST", f"/estimates/{a.est}/budget", {}, 409)
    a.act("estimates", a.est, "submit", "approve")
    a.p("POST", f"/estimates/{a.est}/budget", {}, 201)
    r = a.p("GET", "/cost-report")
    assert D(r["totals"]["original"]) == D(a.get("estimates", a.est)["total"])
    assert {x["name"] for x in r["rows"]} == {"Structure", "Finishes", "Overheads", "Contingency", "Taxes"}


def test_import_is_all_or_nothing(a):
    def send(content, expect):
        return a.p("POST", f"/estimates/{a.est}/import", expect=expect, files={"file": ("boq.csv", content)})

    bad = send(b"code,description,unit,quantity\n1,Wall,m2,5\n2,Slab,furlong,x\n", 422)
    assert {(e["row"]) for e in bad["error"]["details"]["rows"]} == {3}
    assert a.p("GET", f"/estimate_lines?estimate_id={a.est}")["total"] == 0
    send("code,description,unit,quantity,material_rate\n1,دیوار آجری,m2,\"1,200.5\",10\n2,Slab,m3,3,5\n".encode(), 201)
    assert D(a.get("estimates", a.est)["direct_cost"]) == 12020


def test_exports(a):
    line(a, code="A", description="دیوار آجری", entered_quantity="3", material_rate="7")
    line(a, code="B", description="=HYPERLINK(\"http://x\")", entered_quantity="1", material_rate="1")
    url = f"/estimates/{a.est}/export?format="
    sheet = load_workbook(io.BytesIO(a.p("GET", url + "xlsx").content)).active
    assert sheet["C2"].value == "دیوار آجری" and sheet["I2"].value == 21
    assert sheet["C3"].value.startswith("'=")
    assert "دیوار آجری" in a.p("GET", url + "csv").content.decode("utf-8-sig")
    pdf = PdfReader(io.BytesIO(a.p("GET", url + "pdf").content))
    assert "Tender" in pdf.pages[0].extract_text()


@pytest.mark.parametrize(("text", "ok"), [("1,5", False), ("1,500", False), ("1,500.25", True), ("1,000,000", True),
                                          ("12.5", True)])
def test_import_never_guesses_what_a_comma_means(text, ok):
    data = f'code,description,unit,quantity\nA,Item,m3,"{text}"\n'.encode()
    if ok:
        assert exports.read_boq(io.BytesIO(data), "x.csv")[0]["quantity"] == D(text.replace(",", ""))
    else:
        with pytest.raises(AppError):
            exports.read_boq(io.BytesIO(data), "x.csv")
