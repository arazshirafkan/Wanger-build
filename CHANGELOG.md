# Changelog

Follows [Keep a Changelog](https://keepachangelog.com) and [Semantic Versioning](https://semver.org).

## [Unreleased]

First version, 0.1.0 in development.

### Added
- Organizations, roles, invitations, API tokens and signed webhooks
- Planning with critical path, baselines and import and export; estimating; budgets and a cost ledger; procurement to
  payment; contracts and changes; site reports; documents; RFIs and submittals; quality; safety; handover
- Explained insights, change impact, connected records and a cited assistant
- Offline work with conflict resolution
- English and Persian, right-to-left layout, regional profiles
- Containers, continuous integration, backup and restore scripts, benchmark
- Two-step verification with recovery codes, which an organization can require
- Microsoft Project XML and P6 XER import with a preview of every difference; Microsoft Project XML export; BCF
- Cash flow by month, contract statement with retention, transmittals, nine more insight rules
- Exports and e-mails in the reader's language
- Optional virus scanning and monitoring with alerts; encrypted backups with retention; recovery check; load test

### Fixed
- Imports of more than 5,000 rows were cut without saying so. The limit is now 50,000 and larger files are refused
- A restore lost the default rights on the database schema
- With more simultaneous requests than database connections the API stood still and answered with errors
- Outgoing mail gave up after half a minute when the mail server was down, and accepted any certificate
- Large Excel exports took minutes; cash flow was slow for large ledgers
- The web server kept the old address of a replaced API container
- The offline page said that everything was sent before it had looked; rejected photographs could not be sent again

### Security
- Base images with known vulnerabilities replaced; both images are scanned in CI
- Row-level security also for organizations, memberships, roles, invitations and API tokens
- Pillow is excluded from the server because of an unfixed vulnerability; PDF exports do not use pictures
- The API reports itself not ready when its database role could bypass tenant isolation
