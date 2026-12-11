# MedChain — Implementation Roadmap and Multi-Agent Orchestration

## 1. Delivery strategy

Build a tested vertical slice first, then extend. The coordinator/architect agent owns architecture, interfaces, integration, and final acceptance. Specialist agents work in bounded areas and must not independently redefine shared contracts.

**Recommended orchestration mode:** one orchestrator plus specialist agents, with sequential integration gates. Parallelize only work that has stable interfaces and does not edit the same files.

## 2. Agent roster and responsibilities

| Agent | Role | Owns | Must not |
|---|---|---|---|
| A0 | Orchestrator / Principal Architect | task breakdown, decisions, integration, release gate | delegate architecture decisions without review |
| A1 | Backend/API Engineer | FastAPI routers, Pydantic schemas, application services | implement cryptography independently |
| A2 | Ledger/Cryptography Engineer | canonicalization, SHA-256, Ed25519, chain append/verify, checkpoints | store clinical payloads in blocks |
| A3 | Data/Seed/Migration Engineer | Mongo repositories, indexes, deterministic seed, CSV/JSON/FHIR-shaped adapters | use real patient data or change ledger contract |
| A4 | Frontend Engineer | React screens, API client, QR scanner, timeline, ledger views | hard-code fake API results as final behavior |
| A5 | Security Engineer | threat review, authz, QR token controls, audit completeness | rely on frontend-only access restrictions |
| A6 | QA / Test Engineer | unit, integration, security, E2E tests, acceptance evidence | mark unexecuted tests as passed |

For a coding environment with fewer agents, combine A1+A3 and A5+A6, but retain A0 as the final integrator.

## 3. Shared source of truth

Before coding, all agents must read:
1. `PROJECT_SPEC.json` (if supplied in repository; original project specification)
2. `01_ARCHITECTURE.md`
3. `02_DATA_MODEL_AND_API.md`
4. `03_SECURITY_AND_LEDGER_RULES.md`
5. this file

If this pack conflicts with the original project specification, stop and report the conflict to A0. Do not silently choose. A0 records the resolution in an Architecture Decision Record (ADR).

## 4. Eight implementation phases and gates

### Phase 0 — Repository reconnaissance and design freeze
**Lead:** A0; contributors: all agents  
Tasks:
- Inspect repository and existing code before editing.
- Confirm language/runtime versions and existing conventions.
- Create a component diagram, dependency map, repository tree, and initial ADRs.
- Confirm API schemas and ledger block schema with A1/A2/A3.
- Record assumptions and unresolved questions.

**Exit gate:** architecture and contracts approved; no implementation work begins with unresolved critical interface conflicts.

### Phase 1 — Runnable skeleton
**Lead:** A1; support: A4, A3  
Tasks:
- Create FastAPI application with health endpoint.
- Create React/Vite/TypeScript application with basic navigation.
- Add MongoDB service and persistent volume in Docker Compose.
- Add settings, `.env.example`, health checks, CORS configuration.
- Add CI or repeatable lint/test commands.

**Exit gate:** `docker compose up --build` starts services; frontend reaches API health endpoint; MongoDB connectivity test passes.

### Phase 2 — Ledger and cryptography core
**Lead:** A2; review: A5, QA  
Tasks:
- Implement canonical JSON serialization.
- Implement SHA-256 record and block hashes.
- Implement Ed25519 signing and verification.
- Implement patient-specific medical and audit genesis blocks.
- Implement append, ordering, chain verification, record-hash verification.
- Implement signed checkpoint export/import.

**Exit gate:** unit tests cover genesis, valid chain, altered payload, broken link, invalid signature, missing checkpoint, and record mismatch.

### Phase 3 — Persistence and concurrency
**Lead:** A3; support: A1, A2  
Tasks:
- Create MongoDB repositories and indexes.
- Persist patients, records, both ledgers, checkpoints.
- Implement atomic append/concurrency strategy.
- Implement idempotency for retryable write operations.
- Add persistence/restart tests.

**Exit gate:** data survives container restart; concurrent append test preserves unique indexes and valid chain order.

### Phase 4 — Synthetic dataset and patient workflows
**Lead:** A3; support: A1, A4, QA  
Tasks:
- Seed eight synthetic patients, fictional doctors, and hospitals.
- Generate coherent consultations, labs, prescriptions, and historical records.
- Initialize both ledgers and checkpoints.
- Expose patient directory, patient bundle, and timeline APIs.

**Exit gate:** all eight patient bundles are internally consistent; patient-scoped retrieval returns only the requested patient's data.

### Phase 5 — Legacy migration adapters
**Lead:** A3; review: A1, A2  
Tasks:
- Implement CSV and JSON import.
- Implement a constrained FHIR-shaped adapter for documented resource types.
- Validate, deduplicate, map to canonical records, and create provenance metadata.
- Append migration events to medical ledger and audit the import.

**Exit gate:** valid fixtures import; malformed and duplicate rows are handled deterministically; imported records verify.

### Phase 6 — Authentication, consent, QR, and audit
**Lead:** A5; implementation: A1; review: A2  
Tasks:
- Implement demo roles and backend authorization.
- Implement scoped opaque QR token issuance, validation, expiry, and revocation.
- Store only token hashes.
- Ensure access attempts and sensitive actions are audited.
- Add rate limiting and log redaction.

**Exit gate:** cross-patient access, expired token, revoked token, and unauthorized role tests fail safely and produce audit evidence.

### Phase 7 — Frontend workflows
**Lead:** A4; support: A1, A5  
Tasks:
- Build dashboard and patient directory.
- Build QR display and scanner.
- Build complete patient detail and chronological timeline.
- Build medical ledger and audit ledger explorers.
- Build verification status/details.
- Build migration summary and demo-only tamper UI.

**Exit gate:** each workflow uses real backend APIs; no final page relies on hard-coded mock data; scanner works with a reachable URL.

### Phase 8 — Integration, evaluation, and demo readiness
**Lead:** A0; QA: A6; all agents fix defects  
Tasks:
- Run all unit, integration, security, and end-to-end tests.
- Test persistence after restart.
- Demonstrate QR-to-correct-patient retrieval for all eight patients.
- Demonstrate valid verification, controlled tampering, and failed verification.
- Verify audit events and QR revocation.
- Complete README, API docs, architecture docs, and demo script.

**Exit gate:** all acceptance criteria pass or are explicitly listed as known limitations; no fabricated test results.

## 5. Task handoff contract

Every agent task must include:
- goal and scope
- files/modules it may modify
- inputs and dependencies
- required interfaces
- tests to add/run
- acceptance criteria
- files it must not modify
- expected handoff summary

Every handoff reports:
1. files created/changed,
2. behavior implemented,
3. commands/tests executed and actual results,
4. known defects/limitations,
5. API/schema changes (if any),
6. integration notes.

## 6. Parallelization rules

Safe parallel work after contract freeze:
- A2 can implement crypto core while A3 prepares repository interfaces.
- A4 can build static layout/API client types after A1 publishes schemas.
- A5 can perform threat modeling while A1 implements basic routes.
- A6 can write test plans and fixtures while implementation proceeds.

Do not parallelize:
- multiple agents editing the same schema or shared router files,
- frontend integration before API contracts stabilize,
- database ledger persistence before A2 defines block serialization,
- QR UI before token lifecycle contract is approved.

Use separate branches/worktrees if the environment supports them. A0 reviews and merges changes; agents must not overwrite each other's files.

## 7. Definition of done

- All core user journeys work end to end.
- Eight synthetic patient records are seeded.
- Each patient has a distinct QR access credential.
- Scanning a credential retrieves only the matching patient's complete authorized bundle.
- Medical and audit ledgers are separate and independently verifiable.
- SHA-256, Ed25519, record hashes, and external checkpoints are implemented—not simulated by labels.
- Expiry/revocation and role checks are enforced server-side.
- A controlled tamper demonstration is detectable.
- Docker Compose startup and reset are documented.
- Automated tests run and results are reported truthfully.

## 8. Required project status file

Maintain `PROGRESS.md` with:
- current phase and status,
- completed tasks,
- open blockers,
- latest test command/results,
- ADR links,
- next tasks and owners.

Update it after every phase and every integration checkpoint.
