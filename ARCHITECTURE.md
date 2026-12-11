# MedChain Architecture

**Status:** Earlier MedChain phases plus Phase 10 patient intake and application-level encryption implemented. No `PROJECT_SPEC.json` is present.

## Purpose and limits

MedChain is a local educational simulation using synthetic data. It demonstrates patient-centric record retrieval, encrypted patient documents, two independent patient-scoped ledgers, integrity checks, QR access, and audit history. It is not a production healthcare system, does not use real patient data, and does not implement distributed consensus.

## Runtime shape

```mermaid
flowchart LR
  Browser[React + Vite workflows] -->|REST /api/v1 + readiness| API[FastAPI]
  API -->|encrypted profiles and records| DB[(MongoDB)]
  API -->|AES key versions from environment| Keys[Local key configuration]
```

Docker Compose runs `api`, `web`, and `mongo`. MongoDB data lives in a named volume and runs as a one-member replica set for transactional writes. The browser calls the API at a configurable URL, defaulting to `http://localhost:8000`; the API connects to MongoDB at `mongodb://mongo:27017` inside Compose.

## Repository layout

```text
backend/
  app/main.py                 # FastAPI app and health endpoints
  app/api.py                  # Patient, ledger, import, and access routes
  app/core/config.py          # Environment-backed settings
  app/crypto/                 # Canonical JSON, SHA-256, AES-GCM, keyed commitments, Ed25519 keys
  app/domain/ledgers/          # Block format, checkpoints, verification
  app/domain/seed.py           # Deterministic fictional dataset
  app/domain/migration.py      # CSV/JSON/FHIR-shaped medical-record imports
  app/domain/patient_import.py # Preview and idempotent CSV/JSON patient imports
  app/domain/security.py       # Roles, sessions, scoped QR tokens
  app/repositories/            # Transactional MongoDB ledger adapter
  requirements.txt
  Dockerfile
frontend/
  src/                        # React + TypeScript shell
  package.json
  Dockerfile
docker-compose.yml
.env.example
ARCHITECTURE.md
IMPLEMENTATION_PLAN.md
AGENTS.md
PROGRESS.md
adr/
```

The React frontend contains patient directory/create/edit, bulk import, timeline, QR, ledger, legacy migration, integrity-lab, and versioned record create/amend workflows over the API contracts. Doctors and hospital admins can read/update synthetic patient profiles and create/amend records after authentication. Patients can read their own records only. Other roles are denied patient record access. New QR credentials are scoped bearer tokens for profile and record reads; a valid QR link opens a direct-access page without a second login. Tokens are hashed in storage, short-lived, one-use by default, revocable, rate-limited, and audited. The UI removes the URL fragment before validation and identifies that QR possession grants access without identifying the scanner.

## Health contract

- `GET /health` is a liveness endpoint and returns a small JSON status without revealing configuration or secrets.
- `GET /health/ready` pings MongoDB and returns HTTP 503 when the database is unavailable.
- The web shell fetches `/health/ready` from the API base URL and displays reachable/unreachable state.

## Configuration and security boundary

- Backend settings come from environment variables; `.env.example` contains placeholders only.
- The repository encrypts full profile and medical-record documents with AES-256-GCM before MongoDB writes. Encryption key IDs and the retained decryption key map are environment-backed and stay outside the database.
- New record ledger references use a domain-separated HMAC-SHA-256 commitment over canonical plaintext. Block hashes and signatures continue to use the frozen SHA-256/Ed25519 format. Legacy SHA-256 record commitments are verified against the decrypted original document after explicit migration.
- Profile edits create encrypted immutable versions and signed patient events. Admin CSV/JSON imports support preview, row validation, duplicate detection, idempotency, and persistent job reports. XLSX is not enabled.
- CORS allows only the configured web origin, only `GET`, `POST`, and `PUT`, with credentials disabled. `PUT` supports the versioned patient profile update route.
- Application and health responses/logs must not include credentials, connection strings, patient content, or tokens.
- Phase 1 began without patient endpoints or authentication. Phases 4–6 added patient APIs, demo authentication, QR bearer tokens, migration, and audit events. Phases 7–8 add real frontend workflows, all-patient QR acceptance coverage, and reversible demo-only tampering.
- Use synthetic/demo labeling from the first UI screen onward.
- Record amendments create a new immutable version linked to its predecessor; they do not rewrite data included in historical record hashes. See [ADR 0006](adr/0006-versioned-record-operations.md).
- Encryption envelopes, privacy-preserving commitments, profile history, patient import, and explicit migration are captured in [ADR 0009](adr/0009-encrypted-patient-data-and-imports.md).

## Initial contracts frozen for Phase 1

- API: FastAPI service, JSON health response, `/health` and `/health/ready` paths.
- Database: MongoDB service named `mongo`; API performs a real ping for readiness.
- Web: React, Vite, TypeScript; configurable `VITE_API_BASE_URL`.
- Runtime: Docker Compose services `api`, `web`, `mongo`; named persistent Mongo volume; host ports bind to loopback by default.
- Port defaults: API `8000`, web `5173`, MongoDB `27017` (database port need not be published to the host).
- Synthetic-only scope; no secrets committed; no permissive credentialed CORS.

## Phase 2 and 3 contracts

See [ADR 0003](adr/0003-ledger-block-and-checkpoint-format.md) for canonical JSON, block/signature payloads, genesis identity, and checkpoint format. MongoDB runs as a one-member replica set so record writes, medical and audit appends, ledger-head advancement, and idempotency receipts can commit in one transaction. The signed checkpoint export directory is mounted from `./checkpoints`, outside MongoDB's named volume; signing private material is supplied through environment configuration and is never persisted in MongoDB. Phases 4–6 add API services for synthetic records, migration, authorization and QR access.

## Operating limits

See the design pack in `MedChain_Multi_Agent_Documentation_Pack/MedChain_Docs/`. Encryption applies to sensitive patient documents, not database metadata or the host volume. The local key configuration must be backed up independently. Legacy migration requires an operator backup and explicit invocation. QR scans from another device require reachable app and API URLs configured for deployment; localhost is not routable from a separate phone. This simulation is not approved for real patient data or clinical use.

## Patient access policy (ADR 0007)

Ordinary patient details and records require a valid signed-in session. Doctors and hospital admins can access any synthetic patient; a patient account is restricted to its assigned patient ID. Other roles are denied patient-profile and record access. Newly issued QR credentials are the exception: the high-entropy opaque token itself authorizes only patient-profile and record reads for its encoded patient. It is single-use by default, short-lived, revocable, and validated with rate limiting; possession does not establish the scanner's identity. QR reads and denials are audited, and raw tokens are never stored or logged. See [ADR 0008](adr/0008-qr-bearer-record-access.md).
