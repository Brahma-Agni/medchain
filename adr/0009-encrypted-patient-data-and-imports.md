# ADR 0009: Encrypted patient data and ingestion workflows

- **Status:** Accepted
- **Date:** 2026-12-11

## Context

The earlier simulation persisted patient profiles and medical-record content as plaintext in MongoDB. It also had no individual patient creation, patient profile editing, or patient bulk-import workflow. The attached implementation request requires encryption before persistence while preserving the existing patient-scoped ledgers, record versions, timeline, and bearer-QR contract.

## Decision

1. Encrypt the full patient profile and full medical-record document at the repository persistence boundary using AES-256-GCM. Each write gets a fresh 12-byte nonce. Associated data binds ciphertext to patient ID, document ID, version, and content type. MongoDB stores the algorithm, key ID, nonce, and authenticated ciphertext; patient/record identifiers and limited query metadata remain available for relationships and indexes.
2. Keep encryption keys outside MongoDB in environment-backed `MEDCHAIN_ENCRYPTION_KEYS_JSON`; `MEDCHAIN_ENCRYPTION_KEY_ID` selects the write key. The key map can retain older IDs for decrypt and commitment verification. A missing key or failed GCM authentication denies reads.
3. Use a domain-separated HMAC-SHA-256 commitment for new record ledger references. This avoids publishing an unkeyed hash of guessable clinical text. Ledger blocks continue to use the existing SHA-256 format and Ed25519 signatures in ADR 0003.
4. Preserve old SHA-256 record commitments. Migration encrypts the complete original record without changing its logical fields, so verification decrypts and recomputes the historical canonical record hash. Migration is explicit, reports counts/errors, and verifies all patient ledgers after application; it is not run automatically at API startup.
5. Store patient-profile versions as encrypted immutable documents. Patient updates create new versions and signed patient-scoped ledger events.
6. Add admin/doctor patient creation and editing, plus admin-only CSV/JSON patient preview/import. Imported rows are synthetic-only, size-limited, validated, duplicate-detected, audited, and processed idempotently with a persisted job report. The existing medical-record CSV/JSON/FHIR importer remains a separate workflow.
7. Keep QR access restricted to the existing profile-and-record read policy in ADR 0008. Returning an integrity status does not grant the bearer access to ledger blocks or write operations.
8. Extend the narrow CORS method allow-list with `PUT` for profile updates. Keep the single configured origin and `allow_credentials=False` unchanged.

## Consequences

- Existing deployments must configure a 32-byte AES key before protected routes are used. Operators must keep encryption and signing keys secure, backed up, and separate from MongoDB data. Losing an encryption key makes associated profiles and records unreadable.
- Existing databases remain readable through a legacy path until an operator inspects and runs the documented migration after taking a separate backup.
- AES-GCM provides authenticated application-level document encryption. It does not encrypt MongoDB metadata, logs, the database volume, or the host. This project remains synthetic-only and is not a production healthcare service.
- CSV and JSON patient import are supported. XLSX is not enabled because the project does not include a spreadsheet parser dependency.
