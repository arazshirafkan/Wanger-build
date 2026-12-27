# Performance

Measured on 27 December 2026 against the Compose containers on one shared machine with 4 virtual CPUs, where the
load generator ran too. Medians in milliseconds. Repeat with `scripts/benchmark.py --activities N --invoices N` and
`scripts/load_test.py`; both need a disposable installation.

## Size of the schedule

One user, one API process.

| Request | 2,000 activities | 10,000 | 50,000 |
|---|---|---|---|
| Import, calculate and store (once) | 2,543 | 6,397 | 33,903 |
| Open the schedule | 202 | 610 | 3,654 |
| Change one activity and recalculate | 464 | 908 | 4,889 |
| Project overview | 243 | 638 | 3,225 |
| Insights | 202 | 464 | 2,298 |
| Portfolio | 208 | 498 | 2,351 |

**10,000 activities are comfortable. 50,000 work, but slowly**: each edit takes 5 seconds, others wait for it, and the API
process uses 433 MB. In Chromium the schedule page showed 10,000 activities 1.4 seconds after opening and scrolled at
17 ms per frame, because only visible rows are drawn.

## Size of the registers

One project with 60,000 invoices and 20,000 documents.

| Request | ms |
|---|---|
| First page of invoices, page 500 | 142, 225 |
| Search invoices, search documents | 178, 86 |
| Cost report, cash flow | 18, 107 |
| Overview, insights | 162, 129 |
| Export 11,000 rows as CSV, as Excel | 2,946, 5,305 |

## Many people at once

A mix of reading pages without pauses, so each simulated user is far busier than a person.

| Processes | Users | Requests per second | Median | 95 % below | Errors |
|---|---|---|---|---|---|
| 1 | 5 | 54 | 55 | 311 | 0 |
| 1 | 20 | 49 | 306 | 1,154 | 0 |
| 1 | 60 | 46 | 1,168 | 2,185 | 0 |
| 3 | 60 | 119 | 414 | 1,162 | 0 |
| 3 | 150 | 90 | 1,218 | 4,027 | 0 |
| 1, pool of 4 connections | 150 | 57 | 2,317 | 5,300 | 0 |

30 requests at the same moment: one edit of an activity succeeded and 29 were told that it had changed; one payment of an
invoice was accepted and 29 refused; 30 new RFIs received 30 different numbers.

## Outgoing messages

One worker delivered 2,000 webhooks to a local receiver at 169 per second. Every 50 messages it pauses for 0.2 seconds. A
receiver that does not answer costs 10 seconds, after which its other messages wait two minutes.

## What the measurements changed

| Problem found | Before | After |
|---|---|---|
| 150 users, 3 processes: threads and connections waited for each other | 8 per second, 83 errors, 17 time-outs | 90 per second, no errors |
| Excel export of 11,000 rows took time squared | over 90 s | 5.3 s |
| Cash flow with 60,000 invoices loaded every invoice | about 2,000 ms | 107 ms |
| Editing one of 10,000 activities (without network) | 2,230 ms | 746 ms |
| Import of 10,000 activities (without network) | 9,300 ms | 3,993 ms |
| Insights with 10,000 activities (without network) | 1,065 ms | 399 ms |

## Not measured

Several machines, PostgreSQL on its own server, S3 storage, slow mobile networks, and hours of continuous load.

**Interface.** The first page load is about 360 KB of compressed JavaScript in the main file; charts and most screens load
when opened. Later visits start from the device's cache. Splitting the main file further is a known improvement.
