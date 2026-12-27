# Globalization

No country is built in. An organization chooses its profile when it is created and can change it later.

| Setting | Notes |
|---|---|
| Currency | ISO 4217. Decimal places follow the currency (0 for JPY, 3 for KWD) |
| Rounding | Half up or half even |
| Time zone | IANA name |
| Calendar for display | Gregorian, Persian, Islamic and others offered by the browser; storage is always ISO dates |
| Weekend and holidays | Any set of days; used by the scheduling engine |
| Units | Metric or imperial defaults; conversion at `/reference/convert` |
| Tax | Named rates that the organization enters. None is supplied |
| Terms | Interface language per person |

**Currencies.** A project has one currency; orders and invoices may use another. Rates are entered with a date and a
source. A conversion uses the latest rate on or before the transaction date and stores the rate and source with the
entry. If there is none, the operation stops; a rate is never guessed. There is no automatic rate feed.

**Languages.** English and Persian are complete, including right-to-left layout, Persian digits and digit input. The
English text is the key.

To add a language: copy `apps/web/src/locales/fa.json`, translate the values, and register it in `src/lib/i18n.ts`.
`npm test` fails for a missing key, a leftover key or a changed placeholder. Run
`uv run --project apps/api python scripts/i18n_keys.py` after changing English text.

E-mails, exports (headings, statuses, dates and digits), notifications and error messages follow the reader's language.

**Limits.** Free text written by users is not translated, and the descriptions of ledger entries are stored in English. No
professional translator has reviewed the Persian. PDF exports include Persian and Arabic letters; other scripts outside Latin have not been tested.
