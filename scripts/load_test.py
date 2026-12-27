"""Many people at once, and large registers, against a disposable Compose installation.

    uv run --project apps/api python scripts/load_test.py --url http://localhost:8080 --invoices 60000 --documents 20000

Creates a sample organization through the public API. The extra invoices and documents are copies of the sample ones, made
in the database, because creating them one by one would take an hour. Then it measures large registers, a growing number of
simultaneous users, and what happens when many people change or pay the same thing in the same moment.
Needs WANGER_RATE_LIMIT_ENABLED=false.
"""

import argparse
import statistics
import subprocess
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import httpx
from seed_demo import seed

COPY = """
create temp table one as select id from invoices where project_id = '{p}' and status = 'approved' and direction = 'payable' limit 1;
create temp table new as select gen_random_uuid() id, n from generate_series(1, {invoices}) n;
insert into invoices select r.* from invoices i join one on one.id = i.id, new, lateral jsonb_populate_record(i, jsonb_build_object(
  'id', new.id, 'number', 'LOAD-' || n, 'invoice_date', date '2026-01-01' + (n % 330), 'due_date', date '2026-02-01' + (n % 330),
  'purchase_order_id', null, 'paid_amount', 0)) r;
insert into invoice_lines select r.* from invoice_lines l join one on one.id = l.invoice_id, new, lateral jsonb_populate_record(l,
  jsonb_build_object('id', gen_random_uuid(), 'invoice_id', new.id, 'purchase_order_line_id', null)) r;
insert into documents select r.* from (select * from documents where project_id = '{p}' limit 1) x join documents d on d.id = x.id,
  generate_series(1, {documents}) n, lateral jsonb_populate_record(d, jsonb_build_object('id', gen_random_uuid(), 'number', 'LOAD-' || n)) r;
analyze;
"""


def milliseconds(work) -> float:
    started = time.perf_counter()
    work()
    return (time.perf_counter() - started) * 1000


def main(url: str, invoices: int, documents: int, levels: list[int], seconds: float) -> None:
    s = seed(url, f"load-{int(time.time())}@example.com", "demo-password-only")
    cookies = s["client"].http.cookies
    base = f"{url}/api/v1/orgs/{s['org']}/projects/{s['project']}"
    limits = httpx.Limits(max_connections=max(levels) + 40)
    http = httpx.Client(headers={"X-Wanger-Client": "load"}, cookies=cookies, timeout=90, limits=limits)

    def get(path: str) -> httpx.Response:
        r = http.get(base + path)
        r.raise_for_status()
        return r

    if invoices or documents:
        subprocess.run(["docker", "compose", "exec", "-T", "postgres", "psql", "-q", "-U", "postgres", "-d", "wanger", "-v",  # noqa: S607
                        "ON_ERROR_STOP=1", "-1"], input=COPY.format(p=s["project"], invoices=invoices, documents=documents).encode(),
                       check=True, stdout=subprocess.DEVNULL)
        print(f"\nOne user, {get('/invoices?page_size=1').json()['total']:,} invoices and "
              f"{get('/documents?page_size=1').json()['total']:,} documents\n\n| Request | Median ms | Slowest ms |\n|---|---|---|")
        for name, path, times in [
            ("Invoices, first page by amount", "/invoices?sort=-total", 7), ("Invoices, page 500", "/invoices?page=500", 7),
            ("Search invoices", "/invoices?q=LOAD-4711", 7), ("Search documents", "/documents?q=LOAD-999", 7),
            ("Cost report", "/cost-report", 5), ("Cash flow", "/cash-flow", 5), ("Project overview", "/overview", 3),
            ("Insights", "/insights", 3), ("Export up to 50,000 invoices to CSV", "/invoices/export?format=csv&q=LOAD-1", 1),
            ("Export the same to Excel", "/invoices/export?format=xlsx&q=LOAD-1", 1)]:
            took = [milliseconds(lambda path=path: get(path)) for _ in range(times)]
            print(f"| {name} | {statistics.median(took):,.0f} | {max(took):,.0f} |", flush=True)

    pages = ["/invoices", "/activities", "/cost-report", "/documents", "/tasks", "/schedule", "/overview", "/daily_reports", "/rfis"]
    print("\nSimultaneous users without pauses, nine page types and one new task in ten requests\n\n"
          "| Users | Requests per second | Median ms | 95th percentile ms | Errors |\n|---|---|---|---|---|")
    for users in levels:
        took, failed, stop = [], Counter(), time.perf_counter() + seconds
        lock = threading.Lock()

        def person(number: int, stop=stop, took=took, failed=failed, lock=lock) -> None:
            turn = number
            while time.perf_counter() < stop:
                turn += 1
                started = time.perf_counter()
                try:
                    r = http.post(base + "/tasks", json={"title": f"Load {number}-{turn}"}) if turn % 10 == 0 else http.get(
                        base + pages[turn % len(pages)])
                    status = "" if r.status_code < 300 else str(r.status_code)
                except httpx.HTTPError as e:
                    status = type(e).__name__
                with lock:
                    took.append((time.perf_counter() - started) * 1000)
                    if status:
                        failed[status] += 1

        started = time.perf_counter()
        with ThreadPoolExecutor(users) as pool:
            list(pool.map(person, range(users)))
        elapsed = time.perf_counter() - started
        took.sort()
        print(f"| {users} | {len(took) / elapsed:,.0f} | {statistics.median(took):,.0f} | {took[int(len(took) * .95)]:,.0f} | "
              f"{dict(failed) or 0} |", flush=True)

    print("\nThe same thing at the same moment, 30 requests each\n")
    activity = get(f"/activities/{s['activities']['A50']}").json()["record"]
    fire = threading.Barrier(30)

    def together(request) -> Counter:
        def one(n: int) -> int:
            fire.wait()
            return request(n).status_code
        with ThreadPoolExecutor(30) as pool:
            return Counter(pool.map(one, range(30)))

    edits = together(lambda n: http.patch(f"{base}/activities/{activity['id']}", json={"version": activity["version"], "notes": f"by {n}"}))
    now = get(f"/activities/{activity['id']}").json()["record"]
    print(f"- Edit one activity: {dict(edits)}; version went from {activity['version']} to {now['version']}")
    assert edits[200] == 1 and now["version"] == activity["version"] + 1, "an edit was lost"
    bill = next(i for i in get("/invoices?status=approved&direction=payable&page_size=100").json()["items"] if float(i["paid_amount"]) == 0
                or not invoices)
    left = float(bill["total"]) - float(bill["paid_amount"]) - float(bill["retention_amount"])
    pay = together(lambda n: http.post(base + "/payments", json={"invoice_id": bill["id"], "paid_on": bill["invoice_date"], "amount": f"{left:.2f}"}))
    after = get(f"/invoices/{bill['id']}").json()["record"]
    print(f"- Pay the whole of one invoice: {dict(pay)}; paid {after['paid_amount']} of {after['total']}")
    assert pay[201] == 1 and float(after["paid_amount"]) <= float(after["total"]), "an invoice was paid twice"
    numbers = together(lambda n: http.post(base + "/rfis", json={"subject": f"Number {n}", "question": "?"}))
    listed = [r["number"] for r in get("/rfis?page_size=200").json()["items"]]
    print(f"- Create an RFI: {dict(numbers)}; {len(listed)} RFIs, {len(set(listed))} different numbers")
    assert numbers[201] == 30 and len(listed) == len(set(listed)), "a number was used twice"


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--url", default="http://localhost:8080")
    args.add_argument("--invoices", type=int, default=0)
    args.add_argument("--documents", type=int, default=0)
    args.add_argument("--users", default="5,20,60")
    args.add_argument("--seconds", type=float, default=10)
    a = args.parse_args()
    main(a.url.rstrip("/"), a.invoices, a.documents, [int(u) for u in a.users.split(",")], a.seconds)
