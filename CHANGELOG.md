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

### Security
- Pillow is excluded from the server because of an unfixed vulnerability; PDF exports do not use pictures
- The API reports itself not ready when its database role could bypass tenant isolation
