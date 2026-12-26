# Financial model

## Stages of cost

| Stage | Recorded when | Source |
|---|---|---|
| Original budget | The budget is approved | Budget lines |
| Approved changes | A budget revision or change order is approved | Revision lines |
| Commitment | A purchase order is issued | Order lines |
| Receipt | Goods are accepted | Receipt lines at order price |
| Actual | A payable invoice or expense is approved | Invoice lines |
| Payment | A payment is recorded | Payments, spread over the invoice's budget lines |

These are stages of the same money. **They are never added together.**

- Revised budget = original + approved changes
- Open commitment = committed − invoiced against the order, worked out per order and never below zero
- Forecast is chosen per line, and the report names the method:
  1. *manual*: actual + the entered estimate to complete, if someone entered one;
  2. *exposure*: actual + open commitment, if that already exceeds the revised budget;
  3. *budget*: the revised budget.
- Variance = revised budget − forecast

A quiet line therefore forecasts its budget. That is an assumption, not a prediction; enter an estimate to complete
when you know better.

## Ledger

`ledger_entries` is append-only. Cancelling an order or voiding an invoice adds mirrored entries at the original
exchange rate. Closing an order releases what was never invoiced. Each entry has its source, currency, rate, rate
source and project amount.

## Tax

Recoverable tax is not a project cost; non-recoverable tax is. Orders and invoices say which applies. The product does
not decide your tax position.

## Rounding

Decimal arithmetic throughout. Each line is rounded to the currency's places and totals are sums of rounded lines.
Payments post the difference to the running total, so a fully paid invoice equals its actual cost exactly.

## Boundaries

Payables and receivables are tracked per project. This is cost control, not general-ledger bookkeeping: there are no
journals, bank reconciliation or statutory reports.
