# 4. Queue in PostgreSQL

Status: accepted

**Situation.** Webhooks and e-mail must be sent if, and only if, the change behind them was stored. The specification
suggested a Redis queue.

**Decision.** Write messages in the same transaction and let a worker claim them with SKIP LOCKED. Redis is used only
for rate limiting.

**Cost.** The worker polls, so a message can wait up to three seconds, and very high volumes would need another queue.
