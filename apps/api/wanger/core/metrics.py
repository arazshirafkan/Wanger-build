"""Prometheus metrics at ``/api/v1/metrics``, for a scraper that presents ``WANGER_METRICS_TOKEN``.

Labels are route templates, never ids, so metrics carry no customer data. With several API processes set
``PROMETHEUS_MULTIPROC_DIR`` to an empty, writable directory; otherwise each scrape sees one process.
"""

import os

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from prometheus_client.multiprocess import MultiProcessCollector
from sqlalchemy import text

from .db import get_engine, new_session, set_system

REQUESTS = Counter("wanger_http_requests_total", "Requests", ["method", "route", "status"])
SECONDS = Histogram("wanger_http_request_seconds", "Request duration", ["method", "route"],
                    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30))


def observe(method: str, route: str, status: int, seconds: float) -> None:
    REQUESTS.labels(method, route, status).inc()
    SECONDS.labels(method, route).observe(seconds)


_QUEUES = {
    "webhooks": "select status, count(*), coalesce(extract(epoch from now() - min(created_at)), 0) "
                "from webhook_deliveries where status <> 'delivered' group by status",
    "emails": "select status, count(*), coalesce(extract(epoch from now() - min(created_at)), 0) "
              "from outbound_emails where status <> 'sent' group by status"}


def render() -> bytes:
    """Process counters plus the state of the queues, read from the database at scrape time."""
    live = CollectorRegistry()
    size = Gauge("wanger_queue_size", "Outgoing messages by state", ["queue", "status"], registry=live)
    age = Gauge("wanger_queue_oldest_seconds", "Age of the oldest message", ["queue", "status"], registry=live)
    busy = Gauge("wanger_database_connections_in_use", "Connections checked out in this process", registry=live)
    busy.set(get_engine().pool.checkedout())  # type: ignore[attr-defined]
    with new_session() as db:
        set_system(db)
        for queue, sql in _QUEUES.items():
            found = {r[0]: (r[1], float(r[2])) for r in db.execute(text(sql))}
            for status in ("pending", "failed"):
                count, oldest = found.get(status, (0, 0.0))
                size.labels(queue, status).set(count)
                age.labels(queue, status).set(oldest)
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        shared = CollectorRegistry()
        MultiProcessCollector(shared)
        return generate_latest(shared) + generate_latest(live)
    return generate_latest() + generate_latest(live)
