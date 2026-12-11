# MedChain — Solution Architecture

**Version:** 1.0  
**Classification:** Educational and research simulation; not a certified production healthcare system.

## 1. Purpose and scope

MedChain demonstrates patient-centric medical-record retrieval, integrity verification, provenance, controlled QR access, and access auditing. The initial demonstrator contains **eight synthetic patients** (configurable within the requested 6–10 range), synthetic doctors and hospitals, and a complete patient-specific history.

The primary user journey is:

1. Open the patient dashboard.
2. Select or scan a patient's QR credential.
3. Validate the opaque, time-limited credential.
4. Retrieve that patient's profile and all associated medical records.
5. Display a chronological medical timeline.
6. Verify the patient's medical and audit ledgers.
7. Inspect access history and, in a controlled demonstration, detect tampering.

The QR code identifies an access route; it never contains medical data, credentials, or a patient record payload.

## 2. Architectural principles

- **Modular monolith first:** one FastAPI backend with clear domain modules. Avoid distributed microservices for this small local simulation.
- **Off-chain clinical data:** MongoDB stores patient profiles and medical documents. Ledger blocks store event metadata, hashes, and references only.
- **Two independent logical ledgers per patient:** a medical-event ledger and an access/security audit ledger.
- **Patient isolation:** every query and mutation is scoped to an authenticated/authorized patient context.
- **Cryptographic verifiability:** deterministic serialization, SHA-256 hashes, Ed25519 signatures, and externally retained integrity checkpoints.
- **Synthetic data only:** no real patient information, production credentials, or real hospital integrations.
- **Honest terminology:** this is a centrally operated, tamper-evident hash-chain simulation, not a decentralized blockchain network with consensus.

## 3. Logical architecture

```mermaid
flowchart TB
  UI[React + Vite UI] --> API[FastAPI REST API]
  SCAN[QR camera scanner] --> UI
  API --> AUTH[Authentication / Authorization]
  API --> PAT[Patient & Record Services]
  API --> QR[QR Credential Service]
  API --> LEDGER[Dual-Ledger Engine]
  API --> MIG[Legacy Import Adapters]
  PAT --> DB[(MongoDB)]
  QR --> DB
  LEDGER --> DB
  MIG --> DB
  LEDGER --> CRYPTO[SHA-256 + Ed25519]
  LEDGER --> CP[Integrity Checkpoint Export]
```

## 4. Recommended technology

| Layer | Technology | Responsibility |
|---|---|---|
| Frontend | React, Vite, TypeScript | Dashboards, patient profile, QR scanning, ledger explorer |
| UI styling | Tailwind CSS or a small component system | Consistent responsive UI |
| Backend | Python, FastAPI, Pydantic | REST API, domain services, validation |
| Database | MongoDB | Synthetic patient data, records, blocks, access credentials |
| Cryptography | SHA-256, Ed25519 | Hashing and block signatures |
| QR | Python `qrcode`; browser scanner such as `html5-qrcode` | Generate and scan access URLs |
| Runtime | Docker Compose | Repeatable local development |

Use pinned dependency versions and environment-based configuration. Do not add Redis, Kubernetes, public-chain infrastructure, tokens, gas, mining, or smart contracts to the initial demo.

## 5. Domain boundaries

Suggested backend modules:

```text
backend/app/
  main.py
  core/             # settings, logging, errors
  api/v1/            # routers and dependency injection
  domain/
    patients/
    records/
    ledgers/
    access/
    migration/
  services/          # orchestration/use cases
  repositories/      # MongoDB persistence
  schemas/           # Pydantic request/response models
  crypto/            # canonical JSON, hashing, signatures
  seed/              # deterministic synthetic seed data
```

Suggested frontend modules:

```text
frontend/src/
  app/
  api/
  components/
  features/
    dashboard/
    patients/
    qr-access/
    medical-timeline/
    medical-ledger/
    audit-ledger/
    integrity-lab/
    migration/
  types/
```

Keep domain rules out of route handlers and UI components. API routers validate inputs, invoke application services, and map results to response schemas.

## 6. Patient-specific dual-ledger model

Each patient has two independent ordered chains:

- **Medical ledger:** consultation, diagnosis, lab, prescription, treatment, import, amendment, correction, and document-revocation events.
- **Audit ledger:** successful reads, writes, updates, denied access, credential issuance/revocation, and security events.

Both logical ledgers are initialized for the same patient registration event, but each has its own chain identity and hash sequence. The implementation must document the genesis relationship precisely; do not accidentally append both streams into one chain.

Every block includes at minimum:
- block ID, patient ID, index, event ID/type, UTC timestamp
- record reference and record hash where applicable
- previous hash and current hash
- signer key ID and signature

No full clinical document, name, address, diagnosis narrative, or other sensitive clinical content belongs in a ledger block.

## 7. Record retrieval and QR flow

1. Generate a cryptographically random opaque token.
2. Persist only its hash, patient scope, permissions, expiry, revocation state, and creation metadata.
3. Encode a URL such as `/access/<opaque-token>` in the QR.
4. On scan, frontend submits the token to the backend.
5. Backend hashes the presented token and looks up the credential.
6. Validate expiry, revocation, scope, and authorization.
7. Record the access attempt in the audit ledger (including denied attempts where safely attributable).
8. Return the patient profile and all authorized records for the patient.
9. Display records in a timeline and show ledger-verification status.

The QR must not be treated as a substitute for authorization. A QR token is a bearer credential and must be short-lived, scoped, revocable, rate-limited, and excluded from logs.

**Network note:** a QR scanned by a phone cannot reach a laptop's `localhost`. Use a reachable LAN hostname/IP for a local demo, or HTTPS for a hosted demo.

## 8. Integrity and trust boundaries

- Canonicalize JSON consistently before hashing (stable key order, explicit UTF-8, stable timestamp format, no non-deterministic values).
- A block hash covers the canonical block payload excluding its own hash and signature fields.
- Sign the hash or canonical signing payload with Ed25519.
- Keep private keys outside MongoDB and source control; load a demo key from a protected local secret/configuration path.
- Export periodic checkpoint manifests containing patient ID, ledger names, head hashes, sequence numbers, timestamp, and signature. Retain a copy outside the database for the demo.
- Verification checks sequence continuity, previous-hash linkage, recomputed hashes, signatures, record hashes, and checkpoint agreement.
- Hash verification proves byte-level integrity against the expected hash; it does not prove that a clinical entry is true, complete, or medically correct.

## 9. Deployment and runtime

Docker Compose should start:
- `api` — FastAPI
- `web` — React frontend
- `mongo` — MongoDB with persistent volume

Provide `.env.example`, health checks, repeatable seed initialization, and a single documented startup command. Do not commit `.env`, private keys, or real credentials.

## 10. Architecture decisions and deferred scope

| Decision | Initial choice | Deferred |
|---|---|---|
| Deployment topology | Local Docker Compose | Cloud / multi-site |
| Backend style | Modular monolith | Microservices |
| Ledger | Patient-scoped hash chains | Distributed consensus |
| Clinical data | MongoDB off-chain | External EHR connectors |
| Interoperability | CSV/JSON + limited FHIR-shaped adapter | Real hospital APIs |
| Identity | Demo roles and scoped credentials | Enterprise identity provider |
| QR access | Opaque expiring/revocable token | Patient mobile app |

## 11. Non-functional requirements

- Deterministic tests and repeatable seed data.
- UTC timestamps throughout.
- Atomic or transaction-protected ledger append operations.
- Database uniqueness/index constraints for patient+ledger+index and token hash.
- Structured logs with secrets and medical content redacted.
- API pagination for ledger/audit views.
- Clear error states; no false “verified” UI status.
- Accessible, responsive UI and clear synthetic-data labels.
