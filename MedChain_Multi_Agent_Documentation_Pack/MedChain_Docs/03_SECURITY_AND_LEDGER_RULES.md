# MedChain — Security, Privacy, and Ledger Integrity Rules

**Audience:** All coding agents and reviewers  
**Priority:** Mandatory constraints; do not weaken these to make a demo appear functional.

## 1. Security posture

This project is a local educational simulation using synthetic data. It is not approved for real patient data or clinical use. Do not describe it as production-secure, legally compliant, or certified.

## 2. Data protection rules

- Use fictional patient names, contact information, dates, clinical notes, and provider identities.
- Mark the UI and seeded records as synthetic/demo data.
- Do not import real patient data.
- Do not store clinical documents or personally identifying details in ledger blocks.
- Keep patient profile and record access behind backend authorization.
- Redact tokens, passwords, signing keys, and clinical payloads from logs.
- Use TLS when deployed beyond localhost; local development may use HTTP only on a trusted isolated network.
- Configure CORS narrowly; do not use wildcard origins with credentials.
- Use environment variables for secrets and configuration.
- Never commit `.env`, private keys, or access tokens.

## 3. Authentication and authorization

Implement a small, explicit demo role model:
- `patient`
- `doctor`
- `lab_technician`
- `hospital_admin`
- `auditor`
- `researcher`

Enforce authorization in backend dependencies/services, not merely by hiding frontend controls. Define permissions for read, create, amend, import, verify, issue/revoke QR, and inspect audit events. Default deny. Patient ownership must be checked on every request. In this synthetic demo, authenticated doctors and hospital admins may access any seeded patient; patient accounts may access only their assigned patient; all other roles are denied patient record access. Every protected action remains audited.

For the demo, a seeded login or development identity provider is acceptable only if clearly isolated behind `DEMO_MODE=true`. Never use a hard-coded production password. Passwords must be stored using a suitable password-hashing algorithm if password authentication is implemented.

## 4. QR bearer-token controls

QR code contents:
- A URL containing a high-entropy random opaque token only.
- No medical details, patient name, email, phone, password, password hash, or direct database ID if avoidable.

Token storage and validation:
1. Generate with a cryptographically secure random generator.
2. Hash the token (e.g. SHA-256) before database storage.
3. Store patient scope, allowed scopes, issue time, expiry, revocation state, and optional use limit.
4. Compare hashes safely and reject unknown, expired, revoked, exhausted, or out-of-scope tokens.
5. Use short expiry appropriate to the demonstration.
6. Support immediate revocation.
7. Rate-limit validation attempts.
8. Never write raw tokens to application logs, analytics, browser local storage, or error traces.
9. Use a reachable host in QR URLs; `localhost` on a laptop is not reachable from a separate phone.

A scanned QR is not proof of the scanner's identity. If the demonstration allows access solely by QR possession, state that limitation in the UI and documentation.

## 5. Dual-ledger rules

### Medical ledger
Record events such as:
- `PATIENT_REGISTERED`
- `LEGACY_RECORD_IMPORTED`
- `CONSULTATION_CREATED`
- `DIAGNOSIS_ADDED`
- `LAB_REPORT_ADDED`
- `PRESCRIPTION_CREATED`
- `TREATMENT_UPDATED`
- `MEDICAL_RECORD_AMENDED`
- `MEDICAL_RECORD_CORRECTED`
- `DOCUMENT_REVOKED`

### Audit ledger
Record events such as:
- `RECORD_READ`
- `RECORD_CREATED`
- `RECORD_UPDATED`
- `ACCESS_DENIED`
- `QR_ISSUED`
- `QR_REVOKED`
- `INTEGRITY_VERIFICATION`

Each patient has separate medical and audit chains. Each chain has monotonically increasing indexes and previous-hash references. A patient registration operation initializes both chains. Define a clear common registration event reference while retaining distinct chain identities.

## 6. Hashing and signatures

- Use SHA-256 for hashes.
- Use Ed25519 for digital signatures.
- Canonicalize payloads deterministically before hashing: stable key order, fixed separators, UTF-8 encoding, explicit handling of nulls and timestamps.
- Define exactly which fields are included in the block hash.
- Exclude `current_hash` and `signature` from the hash input to avoid circularity.
- Sign a documented payload that binds the block hash, patient ID, ledger type, index, and key ID.
- Verify signature against a trusted public key mapped by `key_id`.
- Keep private signing keys outside MongoDB and version control.
- Include key IDs in blocks and support a documented key-rotation path, even if the demo uses one key.
- Never silently recalculate or rewrite historical hashes after a record changes.

## 7. Atomic append and concurrency

Two requests must not create blocks with the same `(patient_id, ledger_type, index)` or append to the same prior head concurrently. Use MongoDB transactions when supported by the configured deployment, or an atomic compare-and-swap/sequence mechanism. Document the chosen strategy and test concurrent appends.

For a medical write, define the consistency boundary across:
1. medical record persistence,
2. medical ledger append,
3. audit event append.

If a multi-document transaction is unavailable, use a durable outbox/retry strategy and surface incomplete operations. Do not report success if the record was saved but the corresponding ledger event failed.

## 8. Audit completeness and failure handling

Centralize audit event creation in service/middleware boundaries so a route cannot accidentally omit it. Audit:
- successful record reads and writes,
- denied access,
- QR issue/revoke,
- role-based access decisions,
- migration actions,
- integrity verification,
- security-sensitive administrative actions.

Do not recursively audit the act of writing the audit block itself. Make failure visible and monitorable. An audit ledger stored only in the same mutable database is tamper-evident but not independently immutable; use signed external checkpoint exports to strengthen the demonstration.

## 9. Integrity checkpoint

A checkpoint manifest should bind:
- patient ID
- medical ledger head hash and sequence
- audit ledger head hash and sequence
- creation timestamp
- signing key ID and signature

Export checkpoints to a location outside the MongoDB database (for local demo, a protected `checkpoints/` directory or downloadable signed file is sufficient). Verification must compare the database chains to a retained checkpoint. Explain that a checkpoint that is stored only alongside the database can be altered by the same administrator.

## 10. Verification outcomes

Use explicit statuses:
- `VALID`: all checked links, hashes, signatures, record hashes, and checkpoint comparisons pass.
- `INVALID`: a mismatch or invalid signature is detected.
- `INCOMPLETE`: required checkpoint/key/record is missing or verification cannot finish.
- `NOT_CHECKED`: no verification has been run.

Never show a green verified badge if verification failed or was not performed. Return details identifying the failed block/index and check category without disclosing clinical payloads.

## 11. Tampering demonstration

The demo-only tamper feature may alter a copy or a clearly marked seeded block/document. It must:
- require explicit demo mode,
- identify the target patient and object,
- warn that it intentionally corrupts demo data,
- avoid silently repairing the object,
- run verification afterward and show the mismatch,
- provide a controlled reset/reseed path.

Do not expose a tamper endpoint in normal mode or allow arbitrary patient data modification through it.

## 12. Security acceptance checklist

- [ ] QR contains only opaque token URL.
- [ ] Database stores token hash, not raw token.
- [ ] Expired and revoked QR tokens are rejected; unauthenticated QR validation is rejected.
- [ ] Patient account A cannot retrieve Patient B; doctor/admin access requires a valid authenticated session.
- [ ] Unauthorized reads and writes are rejected and audited.
- [ ] Secrets and medical payloads are absent from logs.
- [ ] Medical data is not embedded in ledger blocks.
- [ ] Hash and signature verification detect altered blocks.
- [ ] Record hash verification detects altered documents.
- [ ] External checkpoint mismatch is detected.
- [ ] Concurrent appends preserve unique ordering.
- [ ] Tamper controls are disabled unless demo mode is enabled.
