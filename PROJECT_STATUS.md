# MedChain project status

**As of:** 2026-12-11
**Status:** Phase 10 implementation and acceptance walkthrough complete
**Project type:** Local educational simulation; synthetic data only

## Delivery summary

MedChain now supports the requested patient lifecycle through its existing React, FastAPI, MongoDB, and hash-linked ledger architecture:

| Workflow | Delivered behavior |
|---|---|
| Create patient | Doctor or hospital admin creates a synthetic profile. The API validates it, rejects duplicate IDs, and assigns an ID if omitted. Profile data is encrypted before MongoDB persistence; registration and audit events are signed into patient ledgers. |
| Bulk patient intake | Hospital admin previews CSV or JSON, sees valid/duplicate/rejected rows, and imports accepted synthetic profiles with idempotent jobs and persisted reports. XLSX is not enabled. |
| Read patient | Doctors and hospital admins can read synthetic profiles and timelines. A patient account is limited to its assigned patient. Authorized reads decrypt on the API side. |
| Update profile | Doctor or hospital admin creates a new encrypted profile version. Prior versions remain available in profile history; signed patient events are appended. |
| Create and amend record | Doctor or hospital admin creates synthetic records or appends a linked amendment. The prior record version remains in the timeline. Record and ledger writes use the existing persistence transaction boundary. |
| QR retrieval | A QR is a short-lived bearer credential for one patient's profile and records. It is stored hashed, defaults to one use, expires, can be revoked, and does not grant writes or ledger-block access. Successful retrieval decrypts permitted documents and returns an integrity status. |
| Integrity | Existing patient medical/audit chains, SHA-256 block hashes, Ed25519 signatures, signed checkpoints, verification APIs, and reversible synthetic tamper demonstration remain connected. |
| Encryption | Full patient profile and medical-record documents use AES-256-GCM before persistence. New record ledger references use keyed HMAC-SHA-256 commitments. Legacy SHA-256 record commitments remain verifiable after explicit migration. |

## Acceptance evidence

### Automated checks

- `docker compose -p medchain-phase1 --profile tests run --build --rm backend-tests` — **39 passed**, 1 upstream Starlette deprecation warning, 13.27 seconds. The suite covers encryption/authentication failures, encrypted-at-rest storage, profile and record versions, CSV/JSON validation and idempotence, existing ledger/security behavior, and profile-update CORS preflight.
- `npm --prefix frontend run build` — **passed** (`tsc -b` and Vite production build).
- `git diff --check` — **passed**.
- `docker compose --env-file .env.example config --quiet` — **passed**.
- `python3 -m compileall -q backend/app backend/tests` — **passed**.
- `API_BASE_URL=http://localhost:18000 WEB_URL=http://localhost:15173 WEB_ORIGIN=http://localhost:15173 ./scripts/smoke.sh` — **passed** for liveness, MongoDB-backed readiness, CORS, and web response.
- Live browser CORS preflight for `PUT /api/v1/patients/{patient_id}` — **passed** with only the configured origin, `GET`/`POST`/`PUT`, and no credentialed CORS.

The baseline suite before the new Phase 10 changes had 27 passing tests and one failed assertion: that test requested QR `verify` scope. The established QR policy intentionally permits only profile and record reads. The test was corrected to assert the supported read scope while keeping verification status in the read response; QR access still receives no write or ledger-block permissions.

### Live application walkthrough

The browser workflow was run against the actual app at `http://localhost:15173` with the API at `http://localhost:18000`:

1. Signed in as the local hospital-admin demo user; the app reported API readiness.
2. Seeded the fictional set of 8 patients and 32 records.
3. Created `PAT-DEMO-9001` for the fictional patient Kavya Srinivasan, then opened the patient workspace.
4. Created a fictional consultation record and saved an amendment. Both record versions remained visible; the ledger status was `VALID`.
5. Edited the profile and opened history. Profile versions 1 and 2 were visible, and the new profile version was reflected in the patient workspace.
6. Previewed a CSV batch with one new fictional patient and one duplicate. The UI identified both outcomes, imported the new row for Arjun Menon, and retained the duplicate result.
7. Generated and displayed a one-use QR in the UI. The live QR API acceptance retrieved the corresponding profile and both record versions, returned `VALID`, and rejected reuse with HTTP 401.
8. Queried MongoDB metadata without printing patient content. The profile has an encrypted profile field and no stored `display_name`; the record has `encrypted_payload` and no plaintext `summary` or `payload` fields.
9. Checked five patient demo logins: each could read its assigned patient profile and was denied access to another patient's profile. Doctor and admin demo accounts could read across the seeded patient set.

The live profile edit initially revealed that CORS did not include `PUT`; the method has been added narrowly and is covered by an automated preflight test. The browser update then succeeded.

## Running demo instance

An isolated Compose project named `medchain-final` is running for this walkthrough. It uses its own named MongoDB volume, local-only host bindings, and a temporary environment file at `/tmp/medchain-final.env`; the normal project database was not used. The browser tab is left on the MedChain app.

- App: <http://localhost:15173>
- API readiness: <http://localhost:18000/health/ready>
- Demo admin username: `admin-demo`
- Additional accounts: `doctor-demo`, `auditor-demo`, and `patient-demo` (`PAT-1001`) through `patient-demo-1005` (`PAT-1005`).
- Demo passwords are configured in `/tmp/medchain-final.env`; they are intentionally not recorded in this repository.

Use only this synthetic demo. The environment file contains local signing/encryption keys and demo credentials; it is outside the repository and must not be shared or committed. Stopping the containers preserves the isolated named volume. The demo can be stopped with:

```sh
docker compose -p medchain-final --env-file /tmp/medchain-final.env down
```

## Architecture and operating limits

- AES-GCM encrypts documents at the application persistence boundary. Patient IDs and limited query/index metadata remain visible. It does not encrypt MongoDB metadata, logs, the Docker volume, host storage, or backups.
- Encryption and signing keys are environment configuration, not a managed key vault. Losing the encryption key makes its documents unreadable. Key rotation and legacy database migration require operator action.
- `backend/app/migrate_encryption.py` is an explicit synthetic-only dry-run/apply tool; migration is not automatic. Take a protected database backup before applying it.
- The QR token is a bearer credential. Anyone who has the active QR may use its one-use read grant; scanning does not establish the scanner's identity.
- The camera path was not exercised in this walkthrough because it requires a browser camera permission. QR issuance and token validation were covered through the visible UI and live API acceptance.
- XLSX import, decentralized consensus, production identity management, managed key storage, high availability, clinical validation, and regulatory certification are outside this educational simulation.
- Never use real patient data or credentials. This project is not suitable for clinical care or production patient records.

See [README.md](README.md) for setup and user instructions, [ARCHITECTURE.md](ARCHITECTURE.md) for system boundaries, [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) for phase history, [PROGRESS.md](PROGRESS.md) for recorded milestones, and [ADR 0009](adr/0009-encrypted-patient-data-and-imports.md) for the Phase 10 data and encryption decisions.
