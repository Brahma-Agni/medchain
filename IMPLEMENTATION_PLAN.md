# MedChain Implementation Plan

The detailed phase requirements and exit gates live in `MedChain_Multi_Agent_Documentation_Pack/MedChain_Docs/04_IMPLEMENTATION_AND_AGENT_ORCHESTRATION.md`. This plan tracks execution for this workspace. The appended Phase 10 entry is the latest scope and supersedes older descriptions of patient creation, access, and encryption; previous phases are retained as project history.

## Phase 0 — Reconnaissance and design freeze (complete)

- Inspected all five design-pack documents.
- Confirmed there is no `PROJECT_SPEC.json`, implementation code, Git metadata, or `AGENTS.md` in the initial workspace.
- Recorded the Phase 1 service layout, health contract, configuration boundary, and initial ADRs.
- No critical API or architecture conflicts found for Phase 1.

## Phase 1 — Runnable skeleton (complete)

| Work item | Owner | Depends on | Acceptance |
|---|---|---|---|
| FastAPI app, settings, liveness/readiness endpoints, backend container | A1 Backend | Frozen Phase 1 contracts | Complete; image and focused endpoint/CORS/error checks passed |
| React/Vite/TypeScript shell and API reachability state | A4 Frontend | Frozen health path and URL contract | Complete; production build passed; browser displayed live API reachable |
| Compose services, MongoDB volume/health check, env example, repeatable checks/docs | A3 Runtime integration | Backend/frontend build contracts | Complete; Compose config and service startup passed |
| Integration and phase gate | A0 Orchestrator | All work items | Complete; all services healthy, smoke check passed, browser reached API |

### Phase 1 evidence

- `docker compose --env-file .env.example config --quiet` — passed.
- `docker compose ... up --build -d` — API and web images built; MongoDB, API, and web started; MongoDB/API reported healthy.
- `API_BASE_URL=http://localhost:18000 WEB_URL=http://localhost:15173 WEB_ORIGIN=http://localhost:15173 ./scripts/smoke.sh` — passed against the running stack.
- Browser opened the web app at `http://localhost:15173`; UI showed `API reachable` after its real `GET /health/ready` request.
- `npm run build` — passed (A4 report).
- Backend Python compilation, focused endpoint/CORS/error assertions, Docker image build, and Python 3.12 import — passed (A1 report).
- Runtime ports were mapped to `127.0.0.1` and alternate host ports were used for the live check because default API port 8000 was occupied.

## Phase 2 — Ledger and cryptography core (complete)

| Work item | Owner | Acceptance |
|---|---|---|
| Canonical JSON, SHA-256 record/block hashes, Ed25519 signing and verification | A2 Ledger/Cryptography | Implemented in `backend/app/crypto/` and `backend/app/domain/ledgers/` |
| Patient-scoped medical/audit genesis, append format, chain and record verification | A2 Ledger/Cryptography | Implemented; paired genesis shares one registration event; integrity outcomes distinguish invalid from incomplete |
| Signed checkpoint export/import | A2 Ledger/Cryptography | Versioned Ed25519 manifest; atomic export with restrictive permissions outside the database volume |
| Phase 2 exit gate | A0 Orchestrator | Crypto/ledger tests cover genesis, valid chain, altered payload, broken link, bad signature, missing checkpoint, and record mismatch |

### Phase 2 evidence

- `docker compose --profile tests --env-file .env.example run --build --rm backend-tests` — passed; 15 tests.
- `python3 -m compileall -q backend/app backend/tests` — passed.
- Contract and canonical block/checkpoint formats recorded in [ADR 0003](adr/0003-ledger-block-and-checkpoint-format.md).

## Phase 3 — Persistence and concurrency (complete)

| Work item | Owner | Acceptance |
|---|---|---|
| MongoDB repositories and unique indexes for patients, records, ledgers, heads, receipts, and checkpoints | A3 Runtime/Persistence | Implemented in `backend/app/repositories/mongo_ledger.py` |
| Atomic writes, compare-and-swap heads, and retry idempotency | A3 with A1/A2 support | Records plus medical/audit blocks and idempotency receipts commit in a Mongo transaction |
| Persistence/restart and concurrency gates | A0 Orchestrator | Tests prove concurrent appends preserve a valid chain; live check proves records/checkpoints survive Mongo container restart |

### Phase 3 evidence

- Same Compose test command — passed; integration suite includes 24 concurrent appends, duplicate/reused idempotency keys, rollback, and DB reconnect persistence checks.
- Live Mongo container restart check — patient and record ledger heads verified `VALID` before and after `docker compose restart mongo`.
- External checkpoint directory is separately mounted, and an API-container export was verified with file mode `0600`.
- Final runtime gate: Compose config, Python compilation, Phase 1 smoke checks, and healthy API/Mongo services passed.

## Phase 4 — Synthetic dataset and patient workflows (complete)

| Work item | Owner | Acceptance |
|---|---|---|
| Deterministic eight-patient fictional seed, doctors, organizations, and coherent record timelines | A3 Data/Persistence | 8 profiles and 32 synthetic records; paired genesis ledgers and checkpoints; repeatable seed |
| Patient, record, timeline, bundle, ledger, checkpoint, and verify APIs | A1 Backend | Patient-scoped retrieval, filtering, pagination, and explicit integrity status |
| Phase 4 gate | A0 Orchestrator | Tests verify all eight chains and confirm timeline retrieval stays within the requested patient |

## Phase 5 — Legacy migration (complete)

| Work item | Owner | Acceptance |
|---|---|---|
| CSV, JSON, and constrained FHIR-shaped import adapters | A3 Migration; review A1/A2 | Synthetic-only, size-limited inputs validated into canonical records with source provenance |
| Deduplication, deterministic row outcomes, and migration ledger/audit events | A3 Migration | Existing/within-batch duplicates are counted; malformed rows rejected; writes are idempotent |
| Phase 5 gate | A0 Orchestrator | Integration fixtures cover valid CSV/JSON/FHIR, malformed rows, duplicates, provenance, and verification |

## Phase 6 — Authentication, QR, and audit (complete; access policy updated by ADR 0007)

| Work item | Owner | Acceptance |
|---|---|---|
| Demo roles, PBKDF2 password hashes, opaque sessions, and backend authorization | A1 Backend; review A2 | Default-deny role checks and patient scope; session tokens stored as hashes |
| Role-based patient access and opaque QR token lifecycle | A1 Backend; review A2 | Hashed tokens, expiry, single-use defaults, revocation, authentication and validation rate limits |
| Security audit and rate limiting | A1 Backend; review A2 | Denials and sensitive reads/actions create security or patient audit evidence; raw tokens/passwords are not logged or stored |
| Phase 6 gate | A0 Orchestrator | Access policy rejects patient cross-scope requests, expired/revoked/reused QR tokens, and unauthorized roles |

### Phase 4–6 evidence

- `docker compose -p medchain-verify --profile tests run --build --rm backend-tests` — 26 passed on an isolated MongoDB replica set.
- Live API workflow seeded 8 patients/32 records, issued and validated a QR token for 4 records, rejected its second use, imported a synthetic legacy record, and returned `VALID` verification.
- `docker compose config --quiet`, `python3 -m compileall -q backend/app backend/tests`, and `API_BASE_URL=http://localhost:18000 WEB_URL=http://localhost:15173 WEB_ORIGIN=http://localhost:15173 ./scripts/smoke.sh` passed against the running app.

## Phase 7 — Frontend workflows (complete)

| Work item | Owner | Acceptance |
|---|---|---|
| Role-aware dashboard, synthetic directory, patient profile, and timeline | A4 Frontend; support A1/A5 | Uses authenticated API responses; backend authorization remains authoritative |
| QR issue/display, camera scan, paste validation, and result view | A4 Frontend | QR contains only opaque token URL; token/session stays in memory; scope, expiry, one-use and revocation are server enforced |
| Medical/audit ledger, checkpoint, verification, migration report, and demo integrity lab | A4 Frontend; support A1/A2/A3 | Separate retrieval and verification status; imports use real endpoint; tamper is explicit and reversible |
| Phase 7 gate | A0 Orchestrator | Production build passes; no hard-coded patient fixtures in UI; UI pages use the typed API client |

## Phase 8 — Integration, evaluation, and demo readiness (complete)

| Work item | Owner | Acceptance |
|---|---|---|
| Full backend/security/integration suite | A6 QA | All 29 tests pass against isolated MongoDB, including concurrency, authorization, QR and tamper cases |
| Eight-patient QR demo acceptance | A6 QA | Each patient gets a distinct one-use credential; validation returns only that patient's records and `VALID` integrity |
| Controlled tamper demonstration | A0/A6 | Admin demo endpoint changes only a seeded synthetic record, reports `INVALID`, then restores it and reports `VALID` |
| Runtime and frontend gate | A0 Orchestrator | Compose config, frontend build/audit, API readiness/CORS/web smoke, and browser walkthrough pass |
| Documentation | A0 Orchestrator | README walkthrough and limitations; architecture, ADR, and progress reflect delivered behavior |

### Phase 7–8 evidence

- `npm run build` — passed; camera decoder is lazy loaded as its own chunk.
- `npm audit --audit-level=high` — passed; zero vulnerabilities.
- `docker compose -p medchain-verify --profile tests run --build --rm backend-tests` — 29 passed in 14.33s (1 upstream Starlette deprecation warning).
- Eight-patient integration acceptance verified distinct QR tokens, correct patient IDs, four scoped records, and `VALID` per patient.
- Controlled demo tamper API test verified `INVALID`, rejected a second active tamper, restored the source record, and verified `VALID` again.
- `docker compose config --quiet`, Python compilation, live API readiness, CORS and `API_BASE_URL=http://localhost:18000 WEB_URL=http://localhost:15173 WEB_ORIGIN=http://localhost:15173 ./scripts/smoke.sh` passed after the API/frontend rebuild.
- Browser at `http://localhost:15173/` displayed the Phase 7 sign-in UI and API readiness.
- Live local admin login passed; idempotent seed returned 8 patients/32 records and the directory returned 8 profiles without contact fields.
- Live patient login loaded the bundle; API verification returned `VALID`; the patient's QR returned only that patient's records and was rejected on second use.

## Phase 9 — Patient-authorized record operations (implemented)

| Work item | Acceptance |
|---|---|
| Read existing records | Authenticated doctors and hospital admins can read any synthetic patient timeline. Patients can read only their own. |
| Create synthetic records | Doctor and hospital-admin API routes require `records:create`; record and medical/audit ledger events commit together; signed checkpoint refresh follows. |
| Amend synthetic records | Doctor and hospital-admin API routes require `records:amend`; writes a new linked version and preserves the original; only the current version can be amended. |
| Five patient demo identities | Local demo configuration maps patient accounts to `PAT-1001` through `PAT-1005`; each account remains patient-scoped. |
| Phase 9 gate | Passed: Python compilation, frontend production build, Compose configuration, rebuilt local stack, and live readiness check. Manual browser walkthrough used role-based patient access to read five timelines, then created and amended a synthetic PAT-1001 record with its prior version preserved. See [ADR 0006](adr/0006-versioned-record-operations.md) and the updated access policy in [ADR 0007](adr/0007-role-based-patient-access.md). |

## Access policy update (ADR 0007)

The consent grant workflow and endpoints have been retired. Doctors and hospital admins have authenticated access to all synthetic patients; patients can access only their own records. Record reads and writes remain audited.

## Direct QR bearer access (ADR 0008)

New QR links open the patient record directly with no second login. The bearer token is restricted to profile and record reads for one patient, stored hashed, one-use by default in the UI, expires in 15 minutes, can be revoked, and is rate-limited and audited. The browser removes the token fragment before validation. The direct-access page discloses that anyone holding an active QR can use it and that the scanner's identity is unknown. Previously issued tokens without bearer access remain subject to the authenticated policy. This remains a synthetic-data educational simulation.

External phone scans require deployment-provided HTTPS addresses in `MEDCHAIN_PUBLIC_BASE_URL` (web), `VITE_API_BASE_URL` (API), and the matching `WEB_ORIGIN`; the local Compose services remain bound to loopback. See [ADR 0008](adr/0008-qr-bearer-record-access.md).

## Phase 10 — Encrypted patient intake and profile versioning (implemented)

| Work item | Acceptance |
|---|---|
| AES-256-GCM encryption and environment keyring | Profiles and full record documents are encrypted at the MongoDB repository boundary with 12-byte random nonces, authenticated metadata, key IDs, and patient/document/version/type associated data. Old key IDs remain available for decrypt and verification. |
| Privacy-preserving record commitments | New record ledger references use domain-separated HMAC-SHA-256; block SHA-256 and Ed25519 formats are unchanged. Existing SHA-256 record hashes remain verifiable after reversible encryption migration. |
| Patient profile creation and editing | Doctor/admin APIs and directory UI create profiles; updates create encrypted immutable versions and signed medical/audit events. |
| Patient bulk import | Hospital-admin CSV/JSON preview, validation, duplicate detection, idempotent import jobs, row outcomes, audit events, and saved reports. XLSX is not enabled. |
| Existing plaintext data migration | Explicit dry-run/apply CLI, synthetic-only batch processing, report, and post-migration ledger verification. Migration is never automatic; operators must back up first. |
| Existing workflows | Timeline, QR profile/record reads, record create/amend, ledgers, checkpoints, and tamper lab remain connected to encrypted repository reads/writes. |
| Phase 10 gate | Passed: 39 backend tests, frontend production build, Compose/Python checks, live browser patient CRUD/record/import walkthrough, QR retrieval and one-use rejection, ciphertext-at-rest inspection, and the live Phase 1 smoke script. Evidence is recorded in [PROJECT_STATUS.md](PROJECT_STATUS.md). |

See [ADR 0009](adr/0009-encrypted-patient-data-and-imports.md) for the shared storage, key management, commitment, and migration contracts.
