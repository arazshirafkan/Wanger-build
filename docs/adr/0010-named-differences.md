# 10. Schedule files are previewed, and differences named

Status: accepted

**Situation.** Microsoft Project and P6 know things that this engine does not: hours, several calendars, level of effort,
fixed dates. Importing "successfully" with other dates would destroy trust.

**Decision.** The reader returns the plan and a list of warnings for everything that differs. The user sees both before
anything is stored. A file that is too large is refused as a whole.

**Cost.** Some files show many warnings. Support for several calendars would remove the most common one.
