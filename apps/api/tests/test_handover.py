"""The handover package holds approved documents only, says what is missing, and follows permissions."""

import io
import zipfile

from openpyxl import load_workbook

from .conftest import World


def test_package_contents_and_rights():
    w = World()
    pm, reviewer = w.owner, w.join("admin")
    manual, plan = (pm.new("documents", number=n, title=n) for n in ("M/01", "D-02"))
    for doc, text in ((manual, b"approved manual"), (plan, b"unchecked plan")):
        r = pm.p("POST", f"/documents/{doc['id']}/revisions", expect=201, data={"label": "A"},
                 files={"file": ("x.txt", text)})
        if doc is manual:
            reviewer.act("document_revisions", r.get("record", r)["id"], "approve")
    pm.new("handover_items", title="Manuals", document_id=manual["id"])
    pm.new("assets", tag="P1", name="Pump", manual_id=manual["id"])

    package = zipfile.ZipFile(io.BytesIO(pm.p("GET", "/handover/package").content))
    documents = [n for n in package.namelist() if n.startswith("documents/")]
    assert documents == ["documents/0002 M_01 rev A.txt"] and package.read(documents[0]) == b"approved manual"

    def cells(name):
        sheet = load_workbook(io.BytesIO(package.read(name))).active
        return {c for row in sheet.iter_rows(values_only=True) for c in row if c}

    assert {"D-02", "No approved revision", documents[0]} <= cells("3-documents.xlsx")
    assert {"Pump", "M/01"} <= cells("2-assets.xlsx") and "Manuals" in cells("1-handover-items.xlsx")
    assert pm.o("GET", "/audit")["items"][0]["action"] == "exported"
    World().owner.call("GET", f"/orgs/{pm.org}/projects/{pm.project}/handover/package", expect=404)
