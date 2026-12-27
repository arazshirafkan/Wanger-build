# Scheduling engine

`services/cpm.py` is a pure function: activities, links, a calendar, the project start and the data date go in; dates,
float, drivers and warnings come out.

- Durations are whole working days. Weekends and holidays come from the organization.
- Links: finish-to-start, start-to-start, finish-to-finish, start-to-finish, each with positive or negative lag.
- *Not before* delays the start. A *deadline* never moves work; it reduces float, below zero if it is missed.
- Work that has not started cannot be placed before the data date. Finished work keeps its actual dates.
- Remaining duration comes from the entered days, or else from approved progress.
- Critical means total float of zero or less. The *driver* is the predecessor that sets the start.
- A loop is refused and named: `A → B → C → A`.

Warnings: missing predecessor or successor, out-of-sequence progress, missed deadline, actual start without a data date.

Every change to an activity or link recalculates the project in the same transaction, under a lock per project.
Baselines are copies; later changes never alter them.

**What-if.** The change impact report runs the same engine on a copy, so its answer matches what would really happen.

## Import and export

Microsoft Project XML and P6 XER: see [INTEROPERABILITY.md](INTEROPERABILITY.md).

CSV or Excel, up to 50,000 rows. Required columns: `code`, `name`. Optional: `duration_days`, `milestone` (`yes`), `predecessors`,
`not_before`, `deadline`, `wbs_code`. Dates are `YYYY-MM-DD`.

Predecessors: `A10; A20 SS+3; A30 FF-2`. Put a space before the link type. All rows are imported or none, and problems
are listed by row. Existing activities are never changed. The export has the same columns followed by calculated dates.

## Limits

One calendar per organization. No resource levelling, no hours, no splitting of activities.
