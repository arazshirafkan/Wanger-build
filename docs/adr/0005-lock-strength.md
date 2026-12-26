# 5. Lock strength

Status: accepted

**Situation.** SELECT FOR UPDATE on a parent row deadlocked with inserts of its children, whose foreign keys take a
key-share lock.

**Decision.** Use FOR NO KEY UPDATE (with_for_update(key_share=True)) everywhere. Keys are never changed, so it is
sufficient.

**Cost.** Anyone adding a lock must know this rule.
