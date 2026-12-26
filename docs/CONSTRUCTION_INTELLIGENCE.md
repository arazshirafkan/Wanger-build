# Construction intelligence

Insights are fixed rules over live records. They are **not** machine learning, and nothing is called a prediction.

Each insight has a title, severity, method, evidence with links, assumptions, the age of its data, the effect in days
when one can be calculated, and a suggested action. If you cannot see a record, you do not get insights built on it.

| Rule | Fires when |
|---|---|
| Late delivery | A delivery is expected after the activity that needs it starts |
| Material not arranged | Work starts within 14 days and the rest of its ordered material has no delivery date |
| Over budget | The forecast of a budget line exceeds its revised budget |
| Finish after target | The calculated finish is later than the target |
| Stale schedule | The project is active and its data date is missing or more than 14 days old |
| Obligation at risk | A contract date is earlier than the forecast of its activity, or has passed |
| Unanswered questions | An RFI is overdue, or an RFI or submittal is open and its activity starts within 14 days |
| Open quality issues | An open defect is critical or overdue |
| Uncontrolled hazards | A hazard is not assessed, or its remaining risk is 10 or more out of 25 |
| Resource conflicts | A person or machine is allocated beyond 100 %, or an assigned person's certificate has expired |
| Invoice mismatch | An order is invoiced beyond what was received |
| Pending changes | A change order waits for a decision |
| Missing reports | No daily report was submitted for more than 3 working days |

Health per theme is the worst open insight: critical is red, high is amber, otherwise green. There is no hidden weighting
and no overall score.

**Change impact** covers delayed activities, delayed deliveries, change orders, document revisions, supplier changes and
material changes. It reads only.

**Connected records** follows real references between records, plus links people add.

**Supplier performance** shows counts and rates with their sample size; it does not rank suppliers with a single score.

To add a rule, write a generator with `@rule(permissions)` in `services/intelligence.py`, with a test for a case where it
fires and one where it must not.
