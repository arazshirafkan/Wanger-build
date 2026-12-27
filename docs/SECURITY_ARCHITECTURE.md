# Security architecture

This describes the controls that exist. The system has **not** had an independent security assessment, and no
compliance or certification is claimed. Report problems as described in [SECURITY.md](../SECURITY.md).

| Threat | Control |
|---|---|
| Reading another customer's data | Row-level security, composite keys and permission checks. See [TENANT_ISOLATION.md](TENANT_ISOLATION.md) |
| Stolen database | Passwords use argon2id. Session, API, invitation and reset tokens are stored only as hashes. Webhook secrets are encrypted with `WANGER_SECRET_KEY` |
| Password guessing | Limits per address and per account, equal timing for unknown accounts, common passwords refused |
| Stolen password | Two-step verification with an authenticator app and ten single-use recovery codes. An organization can require it. Security changes are announced by e-mail |
| Cross-site requests | `SameSite=Lax` HttpOnly cookie, a required custom header, and an origin allowlist |
| Script injection | React escaping, no HTML from users, a Content-Security-Policy without inline script or `eval` |
| Malicious files | Allowlist of types, content signature check, size limit, archive expansion limit; HTML and SVG refused; downloads go through an authorized request. Optional scan with ClamAV; if the scanner does not answer, uploads are refused |
| Spreadsheet formula injection | Exported cells that start like a formula are neutralised |
| Server-side request forgery | Webhooks must be https to public addresses; the checked address is the one connected to; no redirects |
| Self-approval | An organization can require that nobody decides on records they wrote or changed, or pays an invoice they approved. **Off by default**: a person working alone could approve nothing |
| Formula abuse | A small parser with limits, never `eval` |
| Hidden instructions in documents | The assistant has no tools and cannot change records |
| Tampering with history | The ledger, audit log and security events reject changes by the application |
| Secrets in Git | `.env` is ignored; gitleaks scans the full history in CI |
| Vulnerable packages | `pip-audit`, `npm audit` and a scan of both images (grype) in CI; locked versions and base images pinned by digest |
| Mail read on the way | Encrypted connection to the mail server, whose certificate is checked |
| Lost or stolen backups | Backups can be encrypted (AES-256) |

Production start-up refuses a weak secret key and a public address without https. The API reports itself not ready when
its database role could bypass row-level security. Containers run as ordinary users.

## Known limits

- No single sign-on, passkeys or hardware keys.
- The virus scanner is off unless the operator turns it on, and it knows only known threats.
- Creating an account with an address that already has one says so. Attempts are limited, but someone can learn whether an
  address is registered. Sign-in and password reset do not reveal it.
- No permissions on single documents, only on all documents of a project.
- Who has the database password of the application can read every organization. See [TENANT_ISOLATION.md](TENANT_ISOLATION.md).
- Files are not encrypted by the application; use encrypted disks or bucket encryption.
- Browser storage holds recently viewed data and the offline queue. Signing out clears it; a lost, unlocked device does not.
- A database superuser can still remove the triggers that protect the history.
- Sessions can be listed and ended by their owner, but administrators cannot end other people's sessions; removing the
  membership stops access immediately.
