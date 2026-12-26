# Security architecture

This describes the controls that exist. The system has **not** had an independent security assessment, and no
compliance or certification is claimed. Report problems as described in [SECURITY.md](../SECURITY.md).

| Threat | Control |
|---|---|
| Reading another customer's data | Row-level security, composite keys and permission checks. See [TENANT_ISOLATION.md](TENANT_ISOLATION.md) |
| Stolen database | Passwords use argon2id. Session, API, invitation and reset tokens are stored only as hashes. Webhook secrets are encrypted with `WANGER_SECRET_KEY` |
| Password guessing | Limits per address and per account, equal timing for unknown accounts, common passwords refused |
| Cross-site requests | `SameSite=Lax` HttpOnly cookie, a required custom header, and an origin allowlist |
| Script injection | React escaping, no HTML from users, a Content-Security-Policy without inline script or `eval` |
| Malicious files | Allowlist of types, content signature check, size limit, archive expansion limit; HTML and SVG refused; downloads go through an authorized request |
| Spreadsheet formula injection | Exported cells that start like a formula are neutralised |
| Server-side request forgery | Webhooks must be https to public addresses; the checked address is the one connected to; no redirects |
| Self-approval | Separation of duties is on by default. The author of a record cannot decide on it |
| Formula abuse | A small parser with limits, never `eval` |
| Hidden instructions in documents | The assistant has no tools and cannot change records |
| Tampering with history | The ledger and audit log reject updates and deletes |
| Secrets in Git | `.env` is ignored; gitleaks scans the full history in CI |
| Vulnerable packages | `pip-audit` and `npm audit` in CI; locked versions |

Production start-up refuses a weak secret key and a public address without https. The API reports itself not ready when
its database role could bypass row-level security. Containers run as ordinary users.

## Known limits

- No multi-factor authentication and no single sign-on.
- Uploaded files are not scanned for viruses. Put a scanner in front if files come from untrusted parties.
- Files are not encrypted by the application; use encrypted disks or bucket encryption.
- Browser storage holds recently viewed data and the offline queue. Signing out clears it; a lost, unlocked device does not.
- A database superuser can still remove the triggers that protect the history.
- Sessions can be listed and ended by their owner, but administrators cannot end other people's sessions; removing the
  membership stops access immediately.
