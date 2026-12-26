# Market positioning

These are design intentions and hypotheses. No customer research or competitor benchmarking has been carried out, so this
document makes no claim of superiority over any named product.

**For** contractors and developers with a handful to a few hundred projects, in any country, who run work from
spreadsheets, messaging groups and disconnected tools.

**Promise:** one connected set of records, with reasons for every warning.

| Choice | What a user sees | Where to check it |
|---|---|---|
| Explained warnings instead of scores | Each insight lists records, method, assumptions and next step | `services/intelligence.py` |
| Cost stages are never mixed | Budget, commitment, receipt, actual, payment and forecast are separate columns | [FINANCIAL_MODEL.md](FINANCIAL_MODEL.md) |
| Progress needs evidence | A percentage counts only after someone else approves it | `progress_reports` |
| The site has no signal | Reports, defects and progress are written offline and conflicts are shown, not overwritten | [OFFLINE_SYNCHRONIZATION.md](OFFLINE_SYNCHRONIZATION.md) |
| No home country | Currency, calendar, weekend, units, tax and date format are settings | [GLOBALIZATION.md](GLOBALIZATION.md) |
| Your data can leave | Every register exports; REST API, webhooks, open licence, self-hosting | [API_DESIGN.md](API_DESIGN.md) |

**To validate first:** whether site staff will file progress with evidence every day, whether planners accept import
from CSV before XER and MS Project files exist, and what people would pay for. Pricing on the public page says that
the product is free today and names no future price.
