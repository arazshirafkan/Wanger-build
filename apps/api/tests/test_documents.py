"""Transmittals keep proof of what was sent, and approved revisions never change."""


def document(a, number, approve=True, label="A"):
    doc = a.new("documents", number=number, title=number)["id"]
    rev = a.p("POST", f"/documents/{doc}/revisions", expect=201, files={"file": ("a.txt", number.encode())},
              data={"label": label})["id"]
    if approve:
        a.act("document_revisions", rev, "approve")
    return doc, rev


def test_transmittal_freezes_the_revision_it_sent(world):
    a = world.owner
    doc, rev = document(a, "D-1")
    draft, waiting = document(a, "D-2", approve=False)
    tr = a.new("transmittals", subject="Issue for construction", recipient="Site office", purpose="construction",
               items=[{"document_id": doc}, {"document_id": draft}])
    a.act("transmittals", tr["id"], "send", expect=422)  # D-2 is not approved
    a.p("PATCH", f"/transmittals/{tr['id']}", {"version": tr["version"], "items": [{"document_id": doc}]})
    a.act("transmittals", tr["id"], "send")
    sent = a.get("transmittals", tr["id"])
    assert sent["sent_at"] and sent["items"][0]["revision_id"] == rev and len(sent["items"][0]["sha256"]) == 64
    a.p("PATCH", f"/transmittals/{tr['id']}", {"version": sent["version"], "recipient": "Someone else"}, 409)
    newer = a.p("POST", f"/documents/{doc}/revisions", expect=201, files={"file": ("a.txt", b"new")},
                data={"label": "B"})["id"]
    a.act("document_revisions", newer, "approve")
    assert a.get("transmittals", tr["id"])["items"][0]["revision_label"] == "A"
    a.act("transmittals", tr["id"], "acknowledge", expect=422)
    a.act("transmittals", tr["id"], "acknowledge", acknowledged_by="Sam", acknowledged_on="2026-03-05")
    assert a.get("transmittals", tr["id"])["status"] == "acknowledged"
    ask = a.new("transmittals", subject="For approval", recipient="Client", purpose="approval",
                items=[{"document_id": draft}])
    a.act("transmittals", ask["id"], "send")
    assert a.get("transmittals", ask["id"])["items"][0]["revision_id"] == waiting
    twice = a.new("transmittals", subject="Twice", recipient="Client", items=[{"document_id": doc}] * 2)
    a.act("transmittals", twice["id"], "send", expect=422)


def test_revisions_are_immutable(world):
    a = world.owner
    doc, rev = document(a, "D-1")
    for method, body in (("PATCH", {"version": 1, "label": "Z"}), ("DELETE", None)):
        r = a.http.request(method, f"/api/v1/orgs/{a.org}/projects/{a.project}/document_revisions/{rev}", json=body)
        assert r.status_code == 405
    a.act("document_revisions", rev, "reject", expect=409)
    a.p("POST", f"/documents/{doc}/revisions", expect=409, files={"file": ("a.txt", b"other")}, data={"label": "A"})
