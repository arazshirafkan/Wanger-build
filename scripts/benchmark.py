"""Time the busiest requests against a disposable installation.

    uv run --project apps/api python scripts/benchmark.py --url http://localhost:8080

Creates an organization with a schedule and invoices through the public API, then repeats each request. --activities and
--invoices set the size; each request repeats until it has 15 measurements or has used 15 seconds.
Turn rate limiting off first (WANGER_RATE_LIMIT_ENABLED=false). One client at a time: this measures work per request, not capacity.
"""

import argparse
import random
import time
import uuid

import httpx

REPEATS, SECONDS = 15, 15


def main(url: str, activities: int, invoices: int) -> None:
    http = httpx.Client(base_url=f"{url}/api/v1", headers={"X-Wanger-Client": "benchmark"}, timeout=600)

    def call(method: str, path: str, **kw):
        r = http.request(method, path, **kw)
        r.raise_for_status()
        return r.json() if "json" in r.headers.get("content-type", "") else r.content

    call("POST", "/auth/register", json={"email": f"bench-{uuid.uuid4().hex[:8]}@example.com", "name": "Benchmark",
                                         "password": uuid.uuid4().hex})
    org = call("POST", "/orgs", json={"name": "Benchmark", "currency": "EUR", "separation_of_duties": False})["id"]
    p = call("POST", f"/orgs/{org}/projects", json={"code": "B1", "name": "Benchmark", "currency": "EUR",
                                                    "start_date": "2026-01-05", "target_finish": "2027-06-30"})
    base = f"/orgs/{org}/projects/{p['record']['id']}"
    rng = random.Random(1)  # noqa: S311 - reproducible data, not security
    rows = ["code,name,duration_days,predecessors"]
    for n in range(activities):
        before = {rng.randrange(max(0, n - 60), n) for _ in range(min(n, 2))}
        rows.append(f"A{n:05},Activity {n},{rng.randint(1, 8)},{'; '.join(f'A{b:05}' for b in sorted(before))}")
    started = time.perf_counter()
    done = call("POST", f"{base}/schedule/import", files={"file": ("plan.csv", "\n".join(rows).encode())})
    print(f"| Import {activities:,} activities, calculate and store (once) | {(time.perf_counter() - started) * 1000:,.0f} | |")
    assert done["imported"] == activities, done
    supplier = call("POST", f"/orgs/{org}/suppliers", json={"name": "Supplier"})["record"]["id"]
    for n in range(invoices):
        inv = call("POST", f"{base}/invoices", json={
            "supplier_id": supplier, "supplier_reference": f"X{n}", "currency": "EUR", "invoice_date": "2026-02-01",
            "due_date": "2026-03-01", "lines": [{"description": "Work", "amount": str(rng.randint(100, 9000))}]})["record"]
        for action in ("submit", "approve"):
            call("POST", f"{base}/invoices/{inv['id']}/actions/{action}", json={"data": {}})
    first = call("GET", f"{base}/activities?page_size=1")["items"][0]
    version = [first["version"]]

    def edit() -> None:
        out = call("PATCH", f"{base}/activities/{first['id']}",
                   json={"version": version[0], "duration_days": rng.randint(1, 9)})
        version[0] = out["record"]["version"]

    for name, work in {
        "Open the schedule": lambda: call("GET", f"{base}/schedule"),
        "Change one activity and recalculate": edit,
        "List 50 activities": lambda: call("GET", f"{base}/activities?q=Activity&page_size=50"),
        "List 50 invoices": lambda: call("GET", f"{base}/invoices?sort=-total"),
        "Cost report": lambda: call("GET", f"{base}/cost-report"),
        "Project overview": lambda: call("GET", f"{base}/overview"),
        "Insights": lambda: call("GET", f"{base}/insights"),
        "Portfolio": lambda: call("GET", f"/orgs/{org}/portfolio"),
        f"Export {invoices:,} invoices to Excel": lambda: call("GET", f"{base}/invoices/export?format=xlsx"),
    }.items():
        times = []
        until = time.perf_counter() + SECONDS
        while len(times) < REPEATS and (not times or time.perf_counter() < until):
            started = time.perf_counter()
            work()
            times.append((time.perf_counter() - started) * 1000)
        times.sort()
        print(f"| {name} | {times[len(times) // 2]:,.0f} | {times[-1]:,.0f} | {len(times)} |")


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--url", default="http://localhost:8080")
    args.add_argument("--activities", type=int, default=2000)
    args.add_argument("--invoices", type=int, default=300)
    a = args.parse_args()
    main(a.url.rstrip("/"), a.activities, a.invoices)
