# ADR 0006: Versioned record creation and amendments

**Status:** Accepted

## Context

The demo needs patient-authorized read, create, and update workflows. Historical record content is part of record-hash verification, so overwriting an existing document would invalidate its ledger evidence and erase the value of the history.

## Decision

- Originally this ADR required matching patient consent scopes. That access policy is superseded by [ADR 0007](0007-role-based-patient-access.md): authenticated doctors and hospital admins can read, create, and amend synthetic records for any patient; patients can read their own.
- Creation and amendment accept explicitly synthetic data only. Each record write stores the record and appends its medical and audit ledger events in one MongoDB transaction, then refreshes the signed checkpoint.
- An amendment creates a new record ID with an incremented version and `supersedes_record_id`. The previous record is preserved unchanged. Only the latest version can be amended.
- The UI exposes record creation and amendment to doctor accounts; backend authorization remains authoritative.
- Local demo logins are configured for the first five seeded patients, along with doctor and hospital-admin roles.

## Consequences

- The role-based policy is for this synthetic local demo only; it does not claim to model a production clinical authorization policy.
- A timeline retains earlier versions and indicates which record they supersede.
- Record operations remain a local synthetic-data demonstration; this adds no production clinical workflow or compliance claim.
