# 2. One engine for registers

Status: accepted

**Situation.** 58 registers need the same validation, permissions, locking, history, export and forms. Writing each
by hand invites gaps.

**Decision.** Registers are declared as data. A single code path handles them, and exceptions are hooks. Forms and
tables are built from the same declaration.

**Cost.** The engine is the most demanding file to read, and an error in it affects every register. It has the
densest tests.
