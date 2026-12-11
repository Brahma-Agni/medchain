# ADR 0003: Ledger block and checkpoint format

- **Status:** Accepted
- **Date:** 2026-12-10

## Context

Phase 2 requires reproducible block serialization, chain identity, signature binding, patient-specific genesis blocks, and externally verifiable checkpoints. The source contract describes required fields but leaves exact encodings and genesis indexes open.

## Decision

- A chain is identified by `(patient_id, ledger_type)` where `ledger_type` is `medical` or `audit`.
- Each patient registration creates two index-0 blocks with the same `event_id` and `event_type=PATIENT_REGISTERED`; ledger type makes their chain identities and hashes distinct. Genesis `previous_hash` is 64 zeroes.
- Timestamps are timezone-aware UTC serialized as ISO-8601 with millisecond precision and a trailing `Z`, matching MongoDB BSON datetime precision.
- Canonical JSON uses recursively normalized string keys, sorted keys, UTF-8, no ASCII escaping, compact separators, and rejects non-finite numbers and unsupported types.
- Block hash is SHA-256 over every block field except `current_hash` and `signature`. Ed25519 signing binds `current_hash`, `patient_id`, `ledger_type`, `index`, and `key_id`.
- Record hashes cover canonical record content excluding MongoDB's `_id`.
- A checkpoint signs a versioned manifest containing checkpoint ID, patient ID, creation time, key ID, and both chain heads (index and hash). Its signature covers the canonical manifest excluding `signature`.
- MongoDB transactions protect record, medical block, audit block, head, and idempotency changes. Local Compose therefore runs a one-member replica set. Signed checkpoint files are exported outside MongoDB to `./checkpoints` and are not stored in the DB volume alone.

## Consequences

Indexes begin at 0 for both genesis blocks. Chain serialization is stable and versionable. MongoDB transactions become part of the local runtime setup. A missing external checkpoint is reported as incomplete; database-only checkpoint rows are not treated as an external trust anchor.
