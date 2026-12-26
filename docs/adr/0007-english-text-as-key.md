# 7. English text as the translation key

Status: accepted

**Situation.** Labels come from the interface, from field declarations and from rules in the API.

**Decision.** Use the English sentence itself as the key and collect the keys by script. Tests require a complete
translation.

**Cost.** Correcting an English typo means updating the translation files. Words with two meanings need different
wording.
