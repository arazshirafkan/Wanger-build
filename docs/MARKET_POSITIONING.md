# Market positioning

These are design intentions and hypotheses. No customer research or hands-on test of other products has been carried out, so this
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

## Compared with established platforms

From public pages of the vendors, read on 27 December 2026. No product was tested, so this lists only what they say they
have and what is missing here.

| Area | Established platforms | Here |
|---|---|---|
| Models | Procore publishes models from [Revit, Navisworks and AutoCAD](https://support.procore.com/products/procore-bim-plugins) to viewers in the browser and on phones | **Gap.** No viewer; BCF issues and IFC files as documents |
| Schedules | Procore [imports Microsoft Project and P6](https://www.procore.com/blog/procore-scheduling-reaches-general-availability) and builds schedules itself | Same formats and own calculation. **Gap:** resource levelling, several calendars |
| Offline | Procore has [native apps with offline work](https://en-ca.support.procore.com/faq/can-i-use-procores-mobile-application-offline); items such as drawings must be downloaded first | Browser app; writing works offline, conflicts are shown. **Gap:** no app-store app, no background sync |
| Connections to other systems | Marketplaces with ready-made connections, for example to accounting | **Gap.** REST, webhooks and files only |
| Drawing mark-up, text recognition | Common | **Gap** |
| Sign-in with the company's account | Common for larger customers | **Gap** |
| Operation | Hosted service with support | Self-hosted, open source, no support organization |

What could set this product apart is not the length of the list: explained warnings, visible assumptions, cost stages that
are never mixed, evidence before progress, named import differences, and full ownership of data. Whether customers value
that is unproven.

**To validate first:** whether site staff will file progress with evidence every day, which insights people act on, and what
people would pay for. Pricing on the public page says that
the product is free today and names no future price.
