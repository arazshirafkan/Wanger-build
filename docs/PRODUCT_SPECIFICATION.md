# Product specification

Wanger Build is an operating system for construction work: one set of connected records from the first estimate to
handover. It starts where design ends. It does not draw, model, calculate structures or render; it stores, versions and
refers to the output of tools that do.

Current state per phase is in [ROADMAP.md](../ROADMAP.md). This document describes what the product does today.

## Who uses it

| Built-in role | Typical use |
|---|---|
| Owner, administrator | Everything, including members, roles, regional profile and integrations |
| Project manager | Plan, budget, orders, contracts, changes, approvals |
| Site manager | Daily reports, progress, tasks, receipts, inspections, defects, incidents, usually on a phone |
| Quantity surveyor, procurement manager, finance | Estimates; requests, orders and suppliers; ledger, invoices and payments |
| Engineer, quality inspector, safety officer | Documents, RFIs, inspections, hazards and incidents |
| Viewer | Reading only |

Roles are data. An organization can copy and change them. Every permission is `area.action`
(`apps/api/wanger/core/permissions.py`).

## Modules

| Module | What works |
|---|---|
| Projects and portfolio | Projects, phases, stakeholders, team, duplication, portfolio comparison with one reporting currency |
| Planning | Work breakdown, activities, four dependency types with lag, critical path, baselines, data date, tasks; Microsoft Project XML, P6 XER, CSV and Excel files |
| Progress | Percent, quantity or milestone; submitted with evidence; the schedule changes only after approval |
| Estimating | Bills of quantities, measurement sheets, formulas, rate catalogue, revisions and comparison, import and export |
| Cost | Budgets, revisions, append-only ledger, forecast, expenses, invoices, payments, cost report |
| Procurement | Suppliers, materials, requests, RFQs, quotation comparison, orders, deliveries, receipts, returns, three-way match, cash flow by month |
| Contracts | Contracts, obligations, change orders, claims, correspondence, statement with retention |
| Site | Daily reports with labour, equipment and material, observations, photographs, offline work |
| Workforce and equipment | People, certificates, equipment, assignments, timesheets, conflict warnings |
| Documents | Register, revisions with approval, text search, attachments on any record |
| Collaboration | RFIs with official answers, submittals, transmittals, model issues (BCF), comments, notifications, "my work" |
| Quality | Checklists, inspections, defects, non-conformances, corrective actions |
| Safety | Hazards with risk scoring, incidents, corrective actions |
| Handover | Handover items, an asset register, and one ZIP with both lists, a document index with checksums and every approved current document |
| Risk and intelligence | Risk register, 22 explained rules, change impact, connected-records graph |
| Assistant | Cited summaries; see [AI_ARCHITECTURE.md](AI_ARCHITECTURE.md) |

## Rules that hold everywhere

- A figure that was calculated can be opened to see its method, sources and date.
- Nothing is approved by software. Approvals name a person. An organization can require that it is not the person who wrote
  the record.
- Every change is in the history: who, when, old value, new value.
- Sample records never appear in the application. `scripts/seed_demo.py` creates a labelled organization on request.

## Not in the product

IFC viewing, resource levelling, payroll, general-ledger accounting, statutory tax filing,
e-signatures and subscription billing. Those that are planned are in the roadmap.
