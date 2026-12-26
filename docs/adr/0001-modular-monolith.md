# 1. Modular monolith

Status: accepted

**Situation.** Modules share transactions: receiving goods changes an order, the ledger, the schedule and the history
together.

**Decision.** One API, one database, one worker, with folders as boundaries.

**Cost.** Modules cannot be deployed or scaled separately. If one ever needs to be, its service functions are the
place to cut.
