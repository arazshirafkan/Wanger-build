# Construction intelligence

Insights are fixed rules over live records. They are **not** machine learning, and nothing is called a prediction.

Each insight has a title, severity, method, evidence with links, assumptions, the age of its data, the effect in days or
money when one can be calculated, and a suggested action. It says whether it is *calculated* from records or *indicative*,
which means that it rests on an assumption that may not hold. If you cannot see a record, you do not get insights built on
it.

## The 22 rules

"Soon" means within 14 days. The code is `services/rules.py`. Every rule has a test in `tests/test_rules.py` where it fires
and where it must not, and one test fails if a rule has none.

| Rule | Fires when | Data | When it can be wrong |
|---|---|---|---|
| Late delivery | A delivery is expected after an activity that needs it starts. Days: the schedule recalculated with the activity held back | Deliveries, order lines, schedule | The activity can start with part of the material |
| Material not arranged | Work starts soon and its ordered material has no delivery date | Orders, schedule | The date is agreed but not recorded |
| Over budget | A budget line's forecast exceeds its revised budget; critical from 10 % | Cost report | The estimate to complete is out of date |
| Finish after target | The calculated finish is later than the target | Schedule | Missing links make the finish too early, so silence proves nothing |
| Stale schedule | The project is active and its data date is missing or over 14 days old | Data date | Work is paused |
| Obligation at risk | A contract date is before the forecast of its activity, or has passed | Obligations, schedule | It was met but not marked |
| Unanswered questions | An RFI is overdue, or an RFI or submittal is open and its activity starts soon | RFIs, submittals, schedule | It was answered outside the system |
| Open quality issues | An open defect is critical or overdue | Defects | Cost and days are what someone entered |
| Uncontrolled hazards | A hazard is not assessed, or its remaining risk is 10 or more of 25 | Hazards | The score is a judgement |
| Resource conflicts | A person or machine is allocated beyond 100 %, or a certificate has expired | Assignments, certificates | Only this project is counted |
| Invoice mismatch | An order is invoiced beyond what was received | Orders, receipts, invoices | A receipt is not entered; advance payments |
| Pending changes | A change order waits for a decision | Change orders | |
| Missing reports | No daily report for more than 3 working days | Daily reports, calendar | The site is closed |
| Behind plan | An activity of 5 days or more has used 25 points more of its time than its approved progress shows | Schedule | Progress is not even over time |
| Implausible progress | Progress rises by 30 points or more, faster than three times the plan | Approved progress | A late report catches up |
| Progress without evidence | Approved progress of the last 30 days has no photo, file, inspection or link | Progress, attachments | Evidence is kept elsewhere |
| Unlinked activities | Over a tenth of the activities have no dependency | Schedule | They are truly independent |
| Near critical | A quarter or more of the work left has 1 to 3 days of float | Schedule | Short projects always look like this |
| Cost ahead of progress | A budget line's spent share is 20 points above the progress of its work | Cost, schedule, WBS links | Material bought early |
| Cash shortfall | From some month, payments exceed income. Silent when no income is recorded | Cash flow | Dates of payment are assumed from terms |
| Contract growth | Billed beyond the revised value, or changes add 10 % or more | Contracts, changes, invoices | Submitted changes count as if approved |
| Often late supplier | A supplier with at least 3 dated receipts, under 70 % on time, delivers to work with less slack than its usual delay | Receipts, deliveries, schedule | The supplier has improved |

The limits (14 days, 25 points and so on) are choices, not findings: they were set by judgement and have **not** been
tuned on real projects. The first trial should record which insights people act on and which they dismiss.

Health per theme is the worst open insight: critical is red, high is amber, otherwise green. There is no hidden weighting
and no overall score.

**Change impact** covers delayed activities, delayed deliveries, change orders, document revisions, supplier changes and
material changes. It reads only.

**Connected records** follows real references between records, plus links people add.

**Supplier performance** shows counts and rates with their sample size; it does not rank suppliers with a single score.

To add a rule, write a generator with `@rule(permissions)` in `services/rules.py`, with a test for a case where it fires
and one where it must not.
