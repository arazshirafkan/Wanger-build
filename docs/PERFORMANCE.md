# Performance

Measured on 26 December 2026 with `scripts/benchmark.py` against the Compose containers on one shared machine (4 virtual
CPUs at 2.1 GHz). One client at a time, 15 repeats, times in milliseconds including the network on the same machine.

| Request | Median | Slowest |
|---|---|---|
| Import 2,000 activities, calculate and store (once) | 2,342 | |
| Open the schedule | 174 | 383 |
| Change one activity and recalculate | 470 | 702 |
| List 50 invoices | 16 | 22 |
| Cost report | 15 | 27 |
| Project overview | 214 | 415 |
| Insights | 157 | 389 |
| Portfolio | 161 | 363 |
| Export 300 invoices to Excel | 178 | 386 |

The project had 2,000 activities, about 4,000 links and 300 approved invoices.

**Read this with care.** It shows the work per request, not how many people the system can serve; there has been no load
test. Real projects have more kinds of records.

The first measurement led to two changes: recalculating after an edit fell from 1,442 to 470 ms, and the overview from
596 to 214 ms.

**Interface.** The first page load is about 315 KB of compressed JavaScript in the main file. Charts and most screens load when
opened. Later visits start from the device's cache. Splitting the main file further is a known improvement.
