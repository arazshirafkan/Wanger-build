# 6. Append-only cost ledger

Status: accepted

**Situation.** People must be able to trust a cost figure and find out why it changed.

**Decision.** Store cost movements as rows that a trigger protects from change. Corrections are mirrored entries at
the original exchange rate.

**Cost.** Reports add up rows instead of reading a stored total, and mistakes stay visible for ever. That is intended.
