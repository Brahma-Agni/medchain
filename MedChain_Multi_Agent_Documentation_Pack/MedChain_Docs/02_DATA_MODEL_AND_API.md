# MedChain — Data Model and API Contract

**Status:** Initial implementation contract. Treat this file as the shared interface agreement between backend, database, frontend, and QA agents.

## 1. Data design rules

1. Use synthetic records exclusively.
2. Store clinical documents off-chain in MongoDB.
3. Store hashes and references—not clinical payloads—in ledger blocks.
4. Use UTC ISO-8601 timestamps.
5. Use stable IDs (UUID/ULID or documented string IDs).
6. Validate requests and responses with Pydantic.
7. Keep patient identity/profile data separate from ledger verification artifacts.
8. Never silently overwrite a medical record; corrections create a new version and a ledger amendment event.

## 2. MongoDB collections

| Collection | Purpose | Important indexes |
|---|---|---|
| `patients` | Synthetic patient demographics and summary | unique `patient_id` |
| `doctors` | Synthetic clinicians | unique `doctor_id` |
| `organizations` | Synthetic hospitals/clinics/labs | unique `organization_id` |
| `medical_records` | Consultations, diagnoses, labs, prescriptions, history | `patient_id`, `occurred_at`, `record_id` unique |
| `medical_blocks` | Patient medical-ledger blocks | unique `(patient_id, index)`, `(patient_id, event_id)` |
| `audit_blocks` | Patient audit-ledger blocks | unique `(patient_id, index)`, `(patient_id, event_id)` |
| `integrity_checkpoints` | Signed snapshots of both ledger heads | `(patient_id, created_at)` |
| `access_tokens` | Hashed opaque QR credentials | unique `token_hash`, expiry index |
| `legacy_imports` | Import batches, source metadata, outcomes | unique `import_id` |
| `users` | Demo users and role assignments | unique `user_id`, username |
| `security_events` | Security events not yet represented in patient audit chain | time index |

Use MongoDB schema validation where practical. Avoid putting full medical content into `security_events`.

## 3. Core document shapes

The following are logical examples, not rigid MongoDB serialization. Add `created_at`/`updated_at` where useful.

### Patient

```json
{
  "patient_id": "PAT-1001",
  "display_name": "Aarav Mehta",
  "date_of_birth": "1988-04-12",
  "sex": "not_specified",
  "contact": {"email": "aarav.mehta@medchain.test", "phone": "+91-90000-00001"},
  "allergies": ["synthetic example: penicillin"],
  "conditions": ["synthetic example: hypertension"],
  "status": "active"
}
```

### Medical record

```json
{
  "record_id": "REC-1001-0001",
  "patient_id": "PAT-1001",
  "record_type": "consultation",
  "occurred_at": "2026-01-15T09:30:00Z",
  "provider_id": "DOC-01",
  "organization_id": "HOSP-01",
  "summary": "Synthetic demonstration consultation",
  "payload": {"reason": "routine follow-up", "notes": "fictional content"},
  "version": 1,
  "supersedes_record_id": null,
  "status": "active"
}
```

### Ledger block

```json
{
  "block_id": "BLK-...",
  "patient_id": "PAT-1001",
  "ledger_type": "medical",
  "index": 1,
  "event_id": "EVT-...",
  "event_type": "CONSULTATION_CREATED",
  "record_id": "REC-1001-0001",
  "record_hash": "sha256:...",
  "timestamp": "2026-01-15T09:30:00Z",
  "previous_hash": "sha256:...",
  "current_hash": "sha256:...",
  "signature": "base64:...",
  "key_id": "medchain-demo-key-01"
}
```

### QR access token

```json
{
  "token_id": "QRT-...",
  "token_hash": "sha256:...",
  "patient_id": "PAT-1001",
  "scopes": ["patient:read", "records:read"],
  "created_at": "2026-01-15T09:00:00Z",
  "expires_at": "2026-01-15T10:00:00Z",
  "revoked_at": null,
  "max_uses": 1,
  "uses": 0
}
```

Do not store the raw token. Return it once at issuance so it can be encoded into the QR; never log it.

## 4. Synthetic seed dataset

Create eight coherent patient profiles. Each patient should have:
- unique ID (`PAT-1001` through `PAT-1008`)
- fictional name, date of birth, and contact details using `.test` email domains
- allergies and conditions clearly labelled synthetic
- assigned fictional doctor and organization
- a coherent timeline with approximately 2–4 consultations, 1–3 lab reports, and 1–3 prescriptions as appropriate
- both initialized ledgers and at least one checkpoint

Use varied, non-diagnostic demo scenarios (e.g. routine follow-up, blood-pressure monitoring, respiratory consultation, post-operative follow-up, anemia monitoring, orthopaedic follow-up, preventive care). These are fictional examples, not clinical advice. Ensure dates, providers, record references, and timeline ordering are internally consistent. Seed generation must be deterministic or accept a fixed seed.

## 5. API conventions

Base path: `/api/v1`  
Content type: JSON  
All timestamps: UTC ISO-8601  
Errors: consistent shape such as `{"error":{"code":"...","message":"..."}}`.

### Patient and record endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/patients` | List synthetic patients |
| `GET` | `/patients/{patient_id}` | Patient profile |
| `GET` | `/patients/{patient_id}/records` | All authorized records; support pagination/filter |
| `GET` | `/patients/{patient_id}/timeline` | Chronological patient history |
| `POST` | `/patients/{patient_id}/records` | Create a synthetic record; doctors/admins only |
| `POST` | `/patients/{patient_id}/records/{record_id}/amend` | Append a new immutable version; doctors/admins only |

### Ledger and integrity endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/patients/{patient_id}/medical-ledger` | Medical blocks |
| `GET` | `/patients/{patient_id}/audit-ledger` | Audit blocks |
| `POST` | `/patients/{patient_id}/verify` | Verify both ledgers and record hashes |
| `GET` | `/patients/{patient_id}/checkpoints` | Checkpoint history |

### QR and access endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/patients/{patient_id}/qr` | Issue scoped temporary credential |
| `GET` | `/patients/{patient_id}/qr` | List credential metadata without token hashes |
| `POST` | `/access/validate` | Validate token and return authorized patient data |
| `POST` | `/patients/{patient_id}/qr/{token_id}/revoke` | Revoke a credential |
| `GET` | `/patients/{patient_id}/access-history` | Authorized audit history |

### Demo and migration endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/demo/patients/{patient_id}/tamper` | Controlled local-only tamper demonstration for a named seeded record |
| `POST` | `/demo/patients/{patient_id}/tamper/reset` | Restore the record altered by the demo tamper control |
| `POST` | `/migration/csv` | Import a CSV batch |
| `POST` | `/migration/json` | Import a JSON batch |
| `POST` | `/migration/fhir` | Import supported FHIR-shaped resources |

Tampering must be disabled outside explicit demo mode and must never be exposed as a normal production operation.

## 6. Example response contracts

### Patient record bundle

```json
{
  "patient": {"patient_id": "PAT-1001", "display_name": "Aarav Mehta"},
  "records": [],
  "timeline": [],
  "verification": {
    "medical_ledger": {"valid": true, "checked_blocks": 8},
    "audit_ledger": {"valid": true, "checked_blocks": 5},
    "record_hashes": {"valid": true, "checked_records": 6}
  }
}
```

The example arrays are empty placeholders only for documenting the contract; actual application responses must contain persisted records and calculated verification results.

## 7. Authorization and response filtering

- Every patient-scoped endpoint checks the authenticated role and patient ownership. Doctors and hospital admins may access any synthetic patient; patients may access only their own patient ID; all other roles are denied.
- Doctors and hospital admins may read, create, and amend synthetic patient records. Patients may read their own records but cannot write records.
- Amendments get a new record ID, increment the version, and point to `supersedes_record_id`; the original document and its ledger hash are preserved.
- Do not return other patients' data when a patient ID is changed in the URL.
- QR validation requires an authenticated doctor, hospital admin, or matching patient account. The QR contains only an opaque token and authorizes full patient-profile and record retrieval; the token alone is insufficient.
- Separate public-safe ledger metadata from privileged patient record data.
- Paginate large record and ledger collections.
- Avoid leaking whether a patient exists when the caller is not authorized.

## 8. Frontend data contract

Frontend pages should consume typed API response models, not mock arrays embedded in components. Required views:
- patient directory
- patient detail and timeline
- QR issue/display and scanner
- medical ledger explorer
- audit ledger explorer
- integrity verification result
- migration import summary
- demo tampering control (visible only in demo mode)

The patient detail view must clearly distinguish **record retrieval** from **integrity verification**. A successful retrieval does not imply that integrity verification succeeded.
