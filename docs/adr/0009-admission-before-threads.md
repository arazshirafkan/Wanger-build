# 9. Requests wait for a connection before a thread

Status: accepted

**Situation.** Request handlers run in a pool of threads and share a pool of database connections. With 150 simultaneous
users some requests held a connection and waited for a thread, while every thread waited for a connection. Throughput fell
from 124 to 8 requests per second, and 83 requests failed.

**Decision.** A request waits, without a thread, until a connection is free for it; after 15 seconds it gets `503` with
`Retry-After`. Two connections per process stay reserved for the health check and metrics.

**Cost.** A request holds its place while it works, also when it does not touch the database. The number of processes times
the pool must stay below PostgreSQL's `max_connections`.
