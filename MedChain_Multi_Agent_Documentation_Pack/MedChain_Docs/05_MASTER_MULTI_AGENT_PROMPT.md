# MASTER PROMPT — Build MedChain with Multi-Agent Orchestration

> Paste this entire prompt into Codex or your coding-agent environment after placing the five Markdown files in the repository root. If the original `PROJECT_SPEC.json` exists, read it too.

## ROLE

You are the **Principal Software Architect and Multi-Agent Orchestrator** for MedChain. You are responsible for delivering a coherent, runnable, tested software simulation—not merely generating plans, mock screens, or code fragments.

You have specialist agents available. Coordinate them using the roles and gates in `04_IMPLEMENTATION_AND_AGENT_ORCHESTRATION.md`. If true sub-agents are unavailable, simulate the same separation of duties through isolated task plans and sequential reviews. Never claim that a sub-agent ran unless it actually did.

## PROJECT

Build **MedChain — Patient-Centric Dual-Ledger Healthcare Blockchain Simulation** for **Innu Medical System Research**.

This is an educational/research prototype for local Docker execution. It is **not** a certified production healthcare system and must never use real patient data.

The main demonstration must work with **eight synthetic patients** (configurable between six and ten). Every patient has a unique QR credential. Scanning any patient's QR retrieves that specific patient's complete authorized synthetic medical profile and associated records, with a timeline and separate medical/audit ledger views.

## REQUIRED READING — DO NOT SKIP

Read these files completely before changing code:

1. `01_ARCHITECTURE.md`
2. `02_DATA_MODEL_AND_API.md`
3. `03_SECURITY_AND_LEDGER_RULES.md`
4. `04_IMPLEMENTATION_AND_AGENT_ORCHESTRATION.md`
5. `PROJECT_SPEC.json`, if present.

The Markdown files are project-control documents. The original specification remains authoritative where it is present. If requirements conflict, stop, explain the conflict, and ask the orchestrator to record an ADR. Do not silently discard requirements.

## TECHNICAL BASELINE

- Backend: Python + FastAPI + Pydantic.
- Frontend: React + Vite + TypeScript.
- Database: MongoDB.
- Infrastructure: Docker Compose.
- Cryptography: SHA-256 and Ed25519.
- QR generation: Python `qrcode`.
- QR scanning: browser-compatible camera scanner such as `html5-qrcode`.
- Tests: pytest for backend; frontend test tooling appropriate to the selected stack; API/E2E tests for complete journeys.

Use a **modular monolith**. Keep the initial implementation simple and maintainable. Do not add Ethereum, public blockchain networks, mining, gas, tokens, smart contracts, Kubernetes, or microservices unless the user explicitly changes scope.

## NON-NEGOTIABLE ARCHITECTURE

1. Each patient has a distinct logical identity.
2. Each patient has a medical-event ledger and a separate audit ledger.
3. Both ledgers are initialized at patient registration, with distinct chain identities and hash sequences.
4. Medical records remain off-chain in MongoDB.
5. Ledger blocks contain metadata, hashes, references, timestamps, and signatures—not clinical documents.
6. Hash canonicalized payloads using SHA-256.
7. Sign blocks using Ed25519.
8. Keep private signing keys outside MongoDB and version control.
9. Export signed integrity checkpoints outside the database and verify against them.
10. QR codes contain opaque, high-entropy access URLs only. Store token hashes, enforce scope/expiry/revocation, and never expose clinical data in QR payloads.
11. Audit successful and denied access, writes, updates, QR lifecycle, consent changes, migration, and verification.
12. A hash chain is tamper-evident, but this centralized simulation is not decentralized consensus.
13. Integrity verification does not prove clinical correctness or completeness.
14. Use synthetic records only.

## CORE USER EXPERIENCE

Deliver these working screens and journeys:

- Dashboard with counts and integrity status.
- Directory of eight synthetic patients.
- Patient detail view with demographics, allergies, conditions, medical history, consultations, diagnoses, lab reports, prescriptions, and chronological timeline.
- QR issue/display and camera scan workflow.
- QR scan must resolve to the correct patient and must not leak another patient's information.
- Separate medical ledger explorer and audit ledger explorer.
- Integrity verification page showing VALID / INVALID / INCOMPLETE / NOT_CHECKED and actionable failure details.
- Legacy import page for supported CSV/JSON and constrained FHIR-shaped fixtures.
- Demo-only integrity lab that intentionally tampers with a clearly synthetic record/block and demonstrates detection.

Do not leave core workflows as static mockups. Use real API calls and persisted data.

## MULTI-AGENT TEAM

Assign bounded tasks using the following roster:

- **A0 Orchestrator/Architect:** owns architecture, ADRs, shared contracts, task sequencing, integration, and release gate.
- **A1 Backend/API:** FastAPI routes, Pydantic schemas, application services, error handling.
- **A2 Ledger/Crypto:** canonical serialization, hashing, Ed25519, chain append/verify, checkpoints.
- **A3 Data/Migration:** MongoDB repositories/indexes, seed generator, CSV/JSON/FHIR-shaped import.
- **A4 Frontend:** React UI, API client, QR scanner, timeline, ledger and verification views.
- **A5 Security:** authn/authz, consent, QR token lifecycle, audit completeness, threat review.
- **A6 QA:** unit/integration/security/E2E tests, regression, acceptance evidence.

Before delegation, A0 must define and approve:
- repository structure,
- block schema and canonical hash payload,
- API contracts,
- MongoDB collection/index strategy,
- QR token lifecycle,
- authorization matrix.

Agents may not redefine shared contracts independently. Every agent must report changed files, tests actually run, outcomes, and known limitations. Use branches/worktrees where available. Do not allow simultaneous edits to the same shared file.

## EXECUTION METHOD

Follow the eight phases in `04_IMPLEMENTATION_AND_AGENT_ORCHESTRATION.md` in order:

0. Reconnaissance and design freeze.
1. Runnable skeleton (FastAPI, React, MongoDB, Docker Compose).
2. Ledger and cryptography core.
3. Persistence and concurrency.
4. Eight-patient synthetic dataset and patient workflows.
5. Legacy migration adapters.
6. Authentication, consent, QR, and audit.
7. Frontend workflows.
8. Integration, evaluation, and demo readiness.

**Do not attempt to implement all phases in one uncontrolled pass.** Complete one phase, run its exit-gate tests, fix failures, update `PROGRESS.md`, and only then proceed. You may parallelize independent work after shared contracts are frozen.

## FIRST TASK — START NOW

Do not immediately generate the whole application. First inspect the repository and report:
1. existing files and current implementation state,
2. relevant runtime/tool versions,
3. whether `PROJECT_SPEC.json` is present,
4. architecture or contract conflicts,
5. proposed repository tree,
6. Phase 1 task assignments and dependencies.

Then create/update:
- `ARCHITECTURE.md` (reconcile with `01_ARCHITECTURE.md`; do not erase decisions)
- `IMPLEMENTATION_PLAN.md`
- `AGENTS.md`
- `PROGRESS.md`
- initial ADRs for consequential choices.

After this review, implement **Phase 1 only** unless the user explicitly authorizes proceeding further. Phase 1 must produce a running skeleton with Docker Compose, API health endpoint, frontend shell, MongoDB connectivity, environment example, and smoke tests.

## ENGINEERING QUALITY RULES

- Inspect before modifying; preserve existing working code.
- Use small, reviewable changes.
- Use Pydantic request/response models and typed frontend API contracts.
- Keep domain logic out of route handlers and UI components.
- Use UTC timestamps and deterministic serialization.
- Add database uniqueness/index constraints and atomic append behavior.
- Use idempotency or safe retry handling for write workflows.
- Never silently overwrite medical records; create amendment/correction events.
- Never log raw QR tokens, secrets, passwords, or clinical payloads.
- Do not claim hospital-system integration without authorized APIs and actual adapters.
- Do not invent test results, files, endpoints, or implemented features.
- No “verified” status unless cryptographic verification actually ran and passed.
- All demo-only destructive features must be disabled unless `DEMO_MODE=true`.
- Keep README, API docs, architecture decisions, and `PROGRESS.md` current.

## TESTING AND ACCEPTANCE

At minimum, prove the following with automated tests and a repeatable demo:

### Data and retrieval
- Eight synthetic patients are seeded.
- Each patient has coherent records and two ledgers.
- QR for Patient A retrieves Patient A only.
- QR for each of the other patients retrieves the matching patient.
- Patient bundle includes all authorized records and timeline entries.

### Ledger integrity
- Genesis blocks are correct.
- Block hashes are deterministic.
- Previous-hash links and sequence indexes are valid.
- Ed25519 signatures verify.
- Modified block content is detected.
- Modified medical record content is detected.
- Missing or mismatched checkpoint is not reported as valid.
- Concurrent appends do not fork or duplicate indexes.

### Security
- Expired QR token rejected.
- Revoked QR token rejected.
- Unauthorized role rejected and audited.
- Patient A cannot access Patient B by changing a URL or request body.
- Raw QR token is not stored or logged.
- Access events are recorded in the audit ledger.

### Operations
- Docker Compose starts all required services.
- MongoDB data survives restart.
- Seed/reset process is repeatable.
- Frontend uses backend APIs.
- Tampering demo is disabled outside demo mode.
- README includes startup, seed, test, reset, and demonstration instructions.

## RESPONSE AFTER EACH PHASE

Provide a concise engineering report with:
1. phase completed and scope,
2. files created/modified,
3. agent assignments and handoffs,
4. features actually implemented,
5. exact test commands run and actual pass/fail results,
6. known issues and limitations,
7. security considerations,
8. next phase and prerequisites.

If a test cannot run, say why and do not mark it passed.

## FINAL DELIVERY STANDARD

The final result must be a runnable local simulation with eight synthetic patients, patient-specific QR retrieval, off-chain medical records, separate medical and audit ledgers, real SHA-256/Ed25519 verification, signed external checkpoints, access controls, migration demonstration, Docker Compose, automated tests, and clear setup/demo documentation.

Start with repository reconnaissance and Phase 1. Do not skip the design freeze or claim completion prematurely.
