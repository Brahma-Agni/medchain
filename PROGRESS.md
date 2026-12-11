# MedChain Progress

**Current phase:** Phase 10 — encrypted patient intake and profile versioning
**Status:** Phase 10 complete; live application walkthrough and acceptance checks passed
**Current workspace state:** Existing patient timeline, record versioning, QR bearer reads, ledgers, and tamper demo are preserved. New patient profile CRUD, CSV/JSON bulk intake, AES-256-GCM document encryption, keyed record commitments, and explicit legacy migration are implemented. Final evidence and known limits are recorded in [PROJECT_STATUS.md](PROJECT_STATUS.md).

## Phase 0 — complete

- Read all five design documents and reconciled the Phase 1 contract.
- No critical Phase 1 conflicts found.
- Added `ARCHITECTURE.md`, `IMPLEMENTATION_PLAN.md`, `AGENTS.md`, and initial ADRs.

## Phase 1 — complete

- [x] FastAPI liveness and MongoDB readiness endpoints.
- [x] React/Vite/TypeScript shell with a live API readiness check.
- [x] Docker Compose for API, web, and MongoDB with persistent storage and health checks.
- [x] `.env.example` and startup/check instructions.
- [x] Run the Phase 1 exit gate; record exact commands and outcomes.

## Phase 1 verification evidence

- `docker compose --env-file .env.example config --quiet` — passed.
- `API_PORT=18000 WEB_PORT=15173 VITE_API_BASE_URL=http://localhost:18000 docker compose --env-file .env.example up --build -d` — built and started the API, web, and MongoDB services. MongoDB and API became healthy.
- `API_PORT=18000 WEB_PORT=15173 VITE_API_BASE_URL=http://localhost:18000 WEB_ORIGIN=http://localhost:15173 docker compose --env-file .env.example up -d --no-build` — recreated API with matching CORS origin for the browser check.
- `API_BASE_URL=http://localhost:18000 WEB_URL=http://localhost:15173 WEB_ORIGIN=http://localhost:15173 ./scripts/smoke.sh` — passed liveness, MongoDB-backed readiness, CORS, and web-shell checks.
- Browser at `http://localhost:15173` showed `API reachable` after a live readiness request.
- A4: `npm run build` passed; `npm audit` reported zero vulnerabilities; frontend Docker image build passed.
- A1: `python3 -m compileall -q backend/app`, focused TestClient assertions, backend Docker image build, and Python 3.12 app import passed.

The host already had port 8000 occupied, so the integration run used ports 18000 and 15173. Compose still defaults to 8000 and 5173 and binds both to localhost.

## Phase 2 — complete

- [x] Canonical UTC/millisecond JSON, SHA-256 record and block hashes, and Ed25519 signing/verification.
- [x] Patient-specific medical and audit genesis blocks with a shared registration event.
- [x] Append and verify chains, signatures, record hashes, and signed external checkpoints.
- [x] Phase 2 exit gate: test suite covers genesis, valid chain, altered payload, broken link, invalid signature, missing checkpoint, and record mismatch.

## Phase 2 verification evidence

- `docker compose --profile tests --env-file .env.example run --build --rm backend-tests` — passed, 15 tests total.
- `python3 -m compileall -q backend/app backend/tests` — passed.
- [ADR 0003](adr/0003-ledger-block-and-checkpoint-format.md) records the canonical block, signature, and checkpoint contracts.

## Phase 3 — complete

- [x] MongoDB collections and unique indexes for patients, records, both ledgers, heads, idempotency receipts, and checkpoints.
- [x] Mongo transactions and compare-and-swap head updates for atomic record/ledger writes.
- [x] Idempotency receipts and conflict detection for retryable operations.
- [x] Integration tests cover 24 concurrent appends, rollback on partial failure, and persistence across client reconnection.
- [x] Live container restart check: ledger verification returned `VALID` before and after restarting MongoDB.
- [x] Exported an external checkpoint from the API container; verified restrictive `0600` file permissions.

## Phase 2/3 final integration checks

- `docker compose --env-file .env.example config --quiet` — passed.
- `python3 -m compileall -q backend/app backend/tests` — passed.
- `API_BASE_URL=http://localhost:18000 WEB_URL=http://localhost:15173 WEB_ORIGIN=http://localhost:15173 ./scripts/smoke.sh` — passed.
- `docker compose ps` — API and MongoDB healthy; web running. Host ports 18000 and 15173 are used because 8000 is occupied.
- The test profile ran all 15 tests successfully.

## Phase 4 — complete

- [x] Deterministic seed for 8 fictional patients, 4 clinicians, 3 organizations, and 32 chronological synthetic records.
- [x] Each patient has initialized medical/audit genesis blocks and signed external checkpoints; rerunning the seed does not duplicate records.
- [x] Authenticated directory, profile, record, timeline, bundle, ledger, checkpoint, and verification APIs with pagination/filtering.
- [x] Directory responses omit contact details; patient-scoped routes enforce access at the backend.

## Phase 5 — complete

- [x] CSV and JSON migration plus a constrained FHIR-shaped Bundle adapter for Encounter, Observation, and MedicationRequest.
- [x] Explicit synthetic-only marker, 1 MB size limit, strict field/time validation, patient ID checks, deterministic duplicate/rejection counts, and source/user provenance.
- [x] Imported records append `LEGACY_RECORD_IMPORTED` medical and `LEGACY_IMPORT` audit events and refresh signed checkpoints.

## Phase 6 — complete

- [x] Six demo roles, salted PBKDF2 password hashes, opaque eight-hour sessions stored as hashes, role checks, and patient scope.
- [x] Role-scoped consent with immediate revocation and expiry enforcement.
- [x] High-entropy QR bearer tokens stored only as hashes, one-use by default, expiry capped at one hour, consent binding, revocation, and Mongo-backed validation/login rate limits.
- [x] Sensitive patient reads, verification, consent, QR, imports, and denied attempts create audit evidence; raw credentials and clinical payloads are not logged.
- [x] API tests reject cross-patient access, missing consent, expired/revoked/reused tokens, and unauthorized roles.

## Phase 4–6 verification

- `docker compose -p medchain-verify --profile tests run --build --rm backend-tests` — 26 passed on an isolated MongoDB replica set.
- Live API workflow: seed returned 8 patients/32 records; directory returned 8 profiles without contact fields; a consented QR returned 4 records, rejected reuse, migration imported one record, consent revocation invalidated its bound QR, and patient verification returned `VALID`.
- `docker compose config --quiet` and `python3 -m compileall -q backend/app backend/tests` — passed.
- Phase 1 smoke check — passed against the running app; API and MongoDB are healthy, web is running on port 15173.
- Tests use a separate Compose project/database volume so the app's database volume is not modified by the suite.

## Phase 7 — complete

- [x] Role-aware login and dashboard; synthetic patient directory, patient profile, chronological timeline, and role-scoped consent grant/revocation.
- [x] QR issue/render, camera scan, pasted URL/token validation, public scoped access view, and credential revocation/history. Raw session and QR tokens are kept in memory only.
- [x] Medical/audit ledger explorer, checkpoint and access history, separate integrity verification, synthetic-only migration UI with row report, and controlled integrity lab.
- [x] UI uses the typed API client and real API responses; QR decoder is lazy-loaded. No bundled patient fixture data or external font requests.

## Phase 8 — complete

- [x] Full backend/unit/integration/security suite: 29 passed in 14.33s on isolated MongoDB (one upstream Starlette deprecation warning).
- [x] Eight-patient QR acceptance: eight distinct one-use credentials each returned four records for their own patient and `VALID` verification.
- [x] Tamper acceptance: seeded record alteration returned `INVALID`; second alteration was rejected; reset restored the source record and returned `VALID`.
- [x] Frontend production build passed; `npm audit --audit-level=high` reported zero vulnerabilities.
- [x] Live Docker Compose stack rebuilt on Node 24; API and MongoDB healthy; browser showed the new sign-in UI and API readiness; `scripts/smoke.sh` passed for liveness, readiness, CORS, and web response.
- [x] Local configured admin login passed; idempotent seed returned 8 patients/32 records; directory returned 8 profiles without contact fields.
- [x] Live configured patient login loaded the patient bundle; verification returned `VALID`; QR retrieval was patient-scoped and the single-use token was rejected on reuse.
- [x] README, architecture, API contract, implementation plan, progress report, and [ADR 0005](adr/0005-phase-7-8-workflows-and-demo-integrity.md) updated.

## Phase 9 — complete

- [x] Added synthetic-only create and versioned amendment APIs with doctor role scopes, transactional medical/audit events, refreshed signed checkpoints, and concurrency protection against branching amendments.
- [x] Added five local patient demo identities for PAT-1001 through PAT-1005 and doctor UI controls for reading, creating, and amending records.
- [x] Patient-authorized 24-hour doctor consent was granted separately for each of the five synthetic patients with only `records:read`, `records:create`, and `records:amend`; each grant was recorded in the audit ledger.
- [x] Manual browser walkthrough read all five patient timelines, created a synthetic PAT-1001 consultation, then amended it. Version 1 remains visible as superseded by version 2.
- [x] `python3 -m compileall -q backend/app`, `npm run build`, and `docker compose config --quiet` passed; `docker compose up -d --build` completed and `curl -fsS http://localhost:18000/health/ready` returned `{"status":"ready"}`.
- [x] No automated test suite was run for Phase 9.

## Environment

- Docker is installed. Python 3.10.12, Node 24.18.0, npm 11.16.0, and Docker Compose v5.1.3 are available on the host. The command `python` is absent; `python3` is available. Container builds and startup succeeded.
- Git is installed, but this workspace is not a Git repository.

## Owners

- A0: architecture, integration, phase gate, progress report.
- A1: backend API and backend container.
- A2: ledger/cryptography contracts and security review.
- A3: synthetic data, MongoDB persistence, migration adapters, runtime integration.
- A5: authentication/authorization and consent design/review.
- A4: frontend workflows and QR scanner.
- A6/A0: phase integration, acceptance tests, demo readiness, and documentation.

## Operating limits

- Use synthetic fixture data only; the app is not for clinical use.
- Camera scanning requires the user to grant browser camera permission; the browser camera path was compiled but not exercised during this run. Pasting the URL/token remains available.
- Local camera scanning works on localhost with browser camera permission. A separate phone requires a trusted reachable `MEDCHAIN_PUBLIC_BASE_URL`, matching CORS origin, and HTTPS outside localhost.
- The tamper backup is an application-level temporary copy in the same MongoDB database; it demonstrates detection and can restore the named record, but it is not an independent backup.
- Docker is installed. Python 3.10.12, Node 24.18.0, npm 11.16.0, and Docker Compose v5.1.3 are available on the host. Git is installed, but this workspace has no Git metadata.

## Current access policy

- Doctors and hospital admins can read/update synthetic patient profiles and create/amend synthetic records; patient accounts can read only their own. Admins can bulk import synthetic patient profiles.
- The prior consent grant flow is retired. New QR credentials are short-lived bearer links restricted to one patient's profile and record reads, as described in [ADR 0008](adr/0008-qr-bearer-record-access.md).
- AES keys are configured outside MongoDB. Existing plaintext data is not rewritten on startup; use the documented backup and explicit migration workflow.

## Phase 10 — encrypted patient intake and profile versioning

- [x] AES-256-GCM persistence encryption for complete patient profiles and medical-record documents; key-version metadata, environment keyring, and authenticated associated data.
- [x] Privacy-preserving HMAC-SHA-256 commitments for new record events; legacy plaintext records remain verifiable after in-place encryption migration.
- [x] Individual patient create/read/update and immutable encrypted profile history with signed patient events.
- [x] Admin CSV/JSON patient import preview, row validation, duplicate handling, idempotency, persisted job reports, and audit events. XLSX is not enabled.
- [x] Explicit synthetic-only plaintext migration command with dry-run, batched writes, result report, and post-migration ledger verification. Migration is not automatic.
- [x] Frontend directory create/edit, profile history, bulk-import preview/results, and integration with existing record/timeline/QR views.
- [x] Backend integration suite: 39 passed on isolated MongoDB, including AES-GCM tampering, key rotation, encrypted-at-rest inspection, profile/record versions, CSV/JSON imports, idempotent retry, legacy hash verification, and `PUT` CORS preflight.
- [x] Frontend production build and Compose configuration validation passed.
- [x] Live browser walkthrough: seeded 8 patients/32 records, created a new patient, created and amended a record, edited the profile and viewed both profile versions, and previewed/imported a CSV row while correctly identifying a duplicate.
- [x] Live QR UI created a short-lived bearer QR. API acceptance retrieved the matching patient profile and 2 record versions with `VALID` integrity; second use returned 401.
- [x] Direct MongoDB inspection confirmed patient profiles and full record content are stored in encrypted fields with no plaintext display name, summary, or payload in those source documents.
- [x] `docker compose --env-file .env.example config --quiet`, Python compilation, frontend build, Phase 1 smoke script, and browser `PUT` CORS preflight passed. The browser walkthrough found and led to fixing the missing `PUT` CORS method.
- [x] Full Phase 10 evidence and limitations are recorded in [PROJECT_STATUS.md](PROJECT_STATUS.md).

See [ADR 0009](adr/0009-encrypted-patient-data-and-imports.md). Do not use real patient data.
