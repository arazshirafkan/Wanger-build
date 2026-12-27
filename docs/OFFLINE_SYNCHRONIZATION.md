# Offline synchronization

## What works without a connection

Creating and changing daily reports, progress, tasks, observations, inspections, defects, incidents, activities and
goods receipts, with photographs; and reading what was opened recently. Money, contracts and approvals of documents
need a connection. The app must have been opened once online.

## How it works

Each change becomes an operation with an id created on the device, kept in IndexedDB. Operations for a record are sent in
order; one tab at a time does the sending. The server applies each id once, so a repeat after a lost answer is harmless.

| Answer | Meaning | What the user sees |
|---|---|---|
| applied | Stored | It leaves the list |
| conflict | Someone changed the record first | Both versions, and a choice: use mine or keep theirs |
| rejected | It cannot succeed | The reason, and the choice to discard |

Nothing is overwritten silently and nothing leaves the list without an answer. Later changes to the same record wait for
the decision. Losing the connection or a server error means trying again with growing pauses.

## Rules

- `version` decides conflicts, not clocks. Device time is stored for information only.
- Permissions are checked when the change arrives, not when it was written.
- A queue belongs to one person on one device. Signing out deletes it, after a warning if it is not empty.

## Limits

Synchronization runs while the app is open; there is no background sync. Browsers may clear storage under pressure.
The queue is not encrypted on the device; use the lock and encryption of the device itself.
Very large photographs use the device's storage quota.
