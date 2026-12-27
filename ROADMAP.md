# Roadmap

**Done** means that the workflow stores real records, enforces permissions, and has tests. **Partly** lists what is
missing. Updated 27 December 2026.

| Phase | State | Missing |
|---|---|---|
| 0 Foundation and repository | Done | |
| 1 Identity, organizations, permissions | Partly | Single sign-on |
| 2 Projects and portfolio | Done | |
| 3 Planning and scheduling | Partly | Resource levelling, several calendars per project |
| 4 Quantities and estimating | Partly | Quantities taken from models |
| 5 Budget and cost control | Done | |
| 6 Procurement and materials | Partly | Warehouse stock between projects, supplier portal |
| 7 Contracts, changes, claims | Done | |
| 8 Site and progress | Done | |
| 9 Workforce and equipment | Done | Payroll is outside the product |
| 10 Documents and collaboration | Partly | E-mail into the system, drawing mark-up, text recognition for scans |
| 11 Quality and safety | Done | |
| 12 Handover and assets | Done | |
| 13 Intelligence, risk, change impact | Done | Learning from past projects needs real data first |
| 14 Assistant | Partly | Verification with a real model, search by meaning |
| 15 BIM and interoperability | Partly | IFC viewer and links to model elements ([design](docs/INTEROPERABILITY.md)) |
| 16 Offline and mobile | Done | Background synchronization |
| 17 Commercial readiness | Partly | Plan limits exist but there is no billing provider. Everything is free |
| 18 Release | Partly | Public deployment, external security review, trial on a real project |

## Next, in order

1. Trial with one contractor on one project, and fix what it shows
2. External security review
3. IFC viewer with element links
4. Several calendars per project; single sign-on
5. Dark mode: evaluated and postponed. Colours are already variables, but chart and status colours need their own checked set

## Needs a decision or an account from the owner

| Item | Blocked until |
|---|---|
| Public deployment | A host, a domain and approval |
| E-mail | An SMTP account |
| Alerts that reach someone | An address or chat for Alertmanager |
| Assistant with a language model | A provider and approval of its data terms |
| Billing | A payment provider, prices and terms |
| Merge into `main` and first release | Approval |
