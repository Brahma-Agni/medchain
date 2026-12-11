# MedChain

MedChain is a local, educational demonstration of patient records, role-based access, QR handoff, audit history, and tamper-evident ledgers. It uses fictional data only. **Do not enter real patient information or use this application for clinical care.**

This README explains how to clone, configure, run, and demonstrate the project. For the design decisions and detailed phase history, see [Architecture](ARCHITECTURE.md), [Implementation plan](IMPLEMENTATION_PLAN.md), [Progress](PROGRESS.md), and the [design documents](MedChain_Multi_Agent_Documentation_Pack/MedChain_Docs/).

## Contents

- [What the application does](#what-the-application-does)
- [Requirements](#requirements)
- [Run after cloning](#run-after-cloning)
- [Sign in and try the workflows](#sign-in-and-try-the-workflows)
- [Roles and access](#roles-and-access)
- [QR access and its limits](#qr-access-and-its-limits)
- [Data and ledger behavior](#data-and-ledger-behavior)
- [Configuration](#configuration)
- [API reference](#api-reference)
- [Developer checks](#developer-checks)
- [Stop, restart, and reset](#stop-restart-and-reset)
- [Troubleshooting](#troubleshooting)
- [Security and project limits](#security-and-project-limits)
- [Repository layout](#repository-layout)

## What the application does

The application provides a browser UI backed by a FastAPI service and MongoDB. Its main workflows are:

- Browse eight fictional patient profiles and their records.
- Create patient profiles and edit them as immutable, versioned records.
- Preview and import multiple fictional patient profiles from CSV or JSON.
- Read patient records as a patient, doctor, hospital admin, or QR bearer, subject to the access rules below.
- Create a fictional record or amend the latest version as a doctor or hospital admin.
- Issue a short-lived QR link that opens a patient's profile and records directly.
- Inspect medical and audit ledgers, signed checkpoints, access history, and integrity verification.
- Import explicitly synthetic CSV, JSON, or a limited FHIR-shaped bundle as a hospital admin.
- Deliberately alter one seeded record in the demo-only integrity lab, observe failed verification, and restore it.

Sensitive patient-profile fields and complete medical record payloads are encrypted before MongoDB persistence. The existing chronological timeline and medical-record amendment workflow remain available.

## Requirements

- Git.
- Docker Desktop, or Docker Engine with the Docker Compose plugin (`docker compose` command).
- A modern browser.
- Internet access on first run so Docker can download images and the frontend image can install its locked npm dependencies.

The standard Docker path does not require Python or Node.js on your computer. Docker runs MongoDB, the API, and the Vite frontend. The API container can generate local signing and data-encryption keys.

The commands below use a POSIX shell such as Linux, macOS Terminal, WSL, or Git Bash. In PowerShell, use `Copy-Item .env.example .env` and `New-Item -ItemType Directory -Force checkpoints` for the file setup steps.

## Run after cloning

### 1. Clone the repository and prepare local configuration

```sh
git clone https://github.com/Brahma-Agni/medchain.git
cd medchain
cp .env.example .env
mkdir -p checkpoints
```

The `.env` file is local configuration and is ignored by Git. Never commit or share it. The example file contains demo passwords and empty signing/encryption key settings; set local passwords and generate both keys before using protected workflows.

### 2. Set local demo passwords

Edit `.env`. Replace every `replace-this-demo-password` value in `MEDCHAIN_DEMO_USERS_JSON` with a password of at least 12 characters. You may use the same local password for all demo accounts, or set a different password for each one. The application creates demo users from this configuration when the API starts with `DEMO_MODE=true`.

### 3. Generate the local signing keypair

Run the key generator in the backend container:

```sh
docker compose run --build --rm --no-deps api python -m app.crypto.keygen
```

It prints three environment settings. Copy all three lines into `.env`, replacing the existing values for:

```text
MEDCHAIN_SIGNING_KEY_ID=...
MEDCHAIN_SIGNING_PRIVATE_KEY_B64=...
MEDCHAIN_TRUSTED_PUBLIC_KEYS_JSON=...
```

Keep the private key in `.env`; never put it in Git, a screenshot, or a shared client document. Generate it once for this local database and keep it between runs. If you intentionally rotate signing keys, retain the old public key in `MEDCHAIN_TRUSTED_PUBLIC_KEYS_JSON` so older signatures can still be checked.

### 4. Generate the local data-encryption key

```sh
docker compose run --build --rm --no-deps api python -m app.crypto.keygen --encryption
```

Copy the two printed settings into `.env`:

```text
MEDCHAIN_ENCRYPTION_KEY_ID=...
MEDCHAIN_ENCRYPTION_KEYS_JSON=...
```

Keep this key outside MongoDB and preserve it securely. Protected patient and record reads fail closed if a key is missing or ciphertext authentication fails. For key rotation, add the new key to the JSON map, set its ID as active, and retain older keys until their data has been re-encrypted and verified.

### 5. Start the app

```sh
docker compose up --build
```

The first run builds the API and frontend images and starts the MongoDB replica set. Compose waits for MongoDB and API readiness before starting the web service. Keep this terminal open while using the foreground stack.

Open:

- **Application:** <http://localhost:5173>
- **API interactive documentation:** <http://localhost:8000/docs>
- **API liveness:** <http://localhost:8000/health>
- **API readiness:** <http://localhost:8000/health/ready>

The readiness endpoint confirms that the API can ping MongoDB. Signing and encryption keys are also required for protected application operations; readiness alone does not confirm that those keys are configured.

### Optional: run in the background

```sh
docker compose up --build -d
docker compose ps
docker compose logs -f api web mongo
```

## Sign in and try the workflows

### Demo accounts

The usernames below are configured in `.env.example`. Their passwords are the values in the matching entries in your local `.env`; the starter placeholder is `replace-this-demo-password` until you change it.

| Username | Role | Patient assignment |
|---|---|---|
| `patient-demo` | Patient | `PAT-1001` |
| `patient-demo-1002` | Patient | `PAT-1002` |
| `patient-demo-1003` | Patient | `PAT-1003` |
| `patient-demo-1004` | Patient | `PAT-1004` |
| `patient-demo-1005` | Patient | `PAT-1005` |
| `doctor-demo` | Doctor | All seeded patients |
| `admin-demo` | Hospital admin | All seeded patients; also admin workflows |
| `auditor-demo` | Auditor | Ledgers, access history, and verification |

Passwords are local demo credentials, not production identities. If you edit account names, roles, patient IDs, or passwords in `.env`, restart the API so it reloads the configuration:

```sh
docker compose up -d --build api
```

### Seed the fictional patient dataset

1. Sign in as `admin-demo`.
2. On **Overview**, select **Initialize demo dataset**.
3. Open **Patient directory** and refresh if needed.

The initializer idempotently creates eight fictional patient profiles and four initial records per patient (32 total), along with ledger entries and signed checkpoints. Repeating the action does not duplicate the seeded records.

| Patient ID | Fictional name | Patient login |
|---|---|---|
| `PAT-1001` | Aarav Mehta | `patient-demo` |
| `PAT-1002` | Mira Iyer | `patient-demo-1002` |
| `PAT-1003` | Kiran Rao | `patient-demo-1003` |
| `PAT-1004` | Leela Nair | `patient-demo-1004` |
| `PAT-1005` | Dev Malhotra | `patient-demo-1005` |
| `PAT-1006` | Nila Deshmukh | Doctor or admin access |
| `PAT-1007` | Rohan Banerjee | Doctor or admin access |
| `PAT-1008` | Tara Kulkarni | Doctor or admin access |

All names, profiles, clinicians, organizations, dates, and record content are fictional demonstration data.

### Create and update a patient

1. Sign in as `doctor-demo` or `admin-demo` and open **Patient directory**.
2. Use **New fictional profile** to enter a name and optional fictional details. Leave Patient ID blank to have the API generate one.
3. Select **Create patient profile**. The API encrypts the profile and appends signed patient-registration blocks.
4. Open the profile from the directory. Choose **Edit patient profile** to save a new version; previous details remain in **Profile history**.
5. Add or amend records from the existing chronological timeline.

Patient IDs must be unique. Profile and record input is synthetic-only.

### Import patient profiles

1. Sign in as `admin-demo` and open **Bulk patient import**.
2. Select CSV or JSON, load a file or paste its contents, and enter a source name.
3. Select **Preview rows** and review valid, duplicate, and rejected rows.
4. Select **Import accepted patients**. The result includes an import-job ID and row outcomes; retries with the same idempotency key do not add duplicate patients or ledger events.

The included [fictional patient CSV](examples/patients.csv) shows the supported fields. Imports are limited to 1 MB. CSV list fields accept semicolon-separated values or JSON arrays. JSON accepts a top-level list or a `patients` list. XLSX is not enabled in this version.

### Read a patient's records

- A patient signs in with their assigned patient account and opens **Patient records**. They can read only their own profile and records.
- A doctor or hospital admin opens **Patient directory**, selects a patient, or enters the patient's code in **Patient records**. They can read all eight seeded patients without a separate consent-grant step.
- An auditor can inspect ledgers and access history but cannot open patient profiles or clinical records through the ordinary patient-record workflow.

The patient code is an identifier, not a password. A patient code alone does not grant access through ordinary signed-in routes.

### Create or amend a record

1. Sign in as `doctor-demo` or `admin-demo`.
2. Open **Patient directory** and choose a patient, or enter a patient code in **Patient records**.
3. Use the create-record form to add a fictional consultation, diagnosis, lab report, prescription, or history entry.
4. To correct an entry, amend its latest version. The app creates a new record ID and version and links it to the prior version; it does not overwrite history.

Writes accept synthetic records only. The event and record are saved together with their medical-ledger and audit-ledger entries in a MongoDB transaction, then a signed checkpoint is refreshed. Only the latest version can be amended.

### Issue and use a QR link

1. Sign in as a patient, doctor, or hospital admin and open **QR access**.
2. Choose a patient you are allowed to access and issue the QR credential.
3. Scan the QR on the same computer, or paste its access URL/token into the QR screen.
4. The access page displays the patient profile and record details authorized by that token, without requiring another sign-in.

The UI issues QR credentials with profile-read and record-read scopes, a 15-minute expiry, and one allowed use. A user holding an active QR can use it; the token does not identify the scanner. An authorized patient or hospital admin can revoke an active QR credential. Treat the QR link like a private access credential.

For another phone to open the link, `localhost` will not work: on a phone, `localhost` means the phone itself. The app and API need reachable HTTPS addresses; see [QR access and its limits](#qr-access-and-its-limits).

### Inspect ledgers and verification

1. Open **Ledger explorer** and select a patient.
2. View the medical ledger, audit ledger, signed checkpoints, or access events.
3. Run verification as a separate action. Record retrieval does not itself mean integrity has been verified.

Verification reports one of:

- `VALID` — checked hashes, links, signatures, record hashes, and checkpoint comparisons pass.
- `INVALID` — a mismatch or invalid signature was found.
- `INCOMPLETE` — verification could not finish because a required checkpoint, key, or record is missing.
- `NOT_CHECKED` — verification has not been run.

### Import synthetic legacy medical records

Only a hospital admin can use **Migration**. Supported inputs are CSV, JSON, and a constrained FHIR-shaped `Bundle` containing `Encounter`, `Observation`, or `MedicationRequest` resources. The import must be explicitly marked synthetic, is limited to 1 MB, and must reference a patient already in the seeded dataset. It reports imported, duplicate, and rejected rows and records source provenance.

CSV files require `record_id`, `patient_id`, `record_type`, `occurred_at`, and `summary` columns. `occurred_at` must include a timezone, and record types are `consultation`, `diagnosis`, `lab_report`, `prescription`, or `history`. Optional `payload` can contain JSON text. This is a small educational adapter, not a complete FHIR implementation.

This medical-record migration tool is separate from **Bulk patient import**.

### Demonstrate a detected change

The **Integrity lab** is available to the hospital admin in demo mode. Select one seeded record and alter it to see verification report `INVALID`, then restore the original to return the record to its prior state. Use this only for a controlled demonstration. Its temporary restore copy is stored in the same MongoDB database, so it is not a backup mechanism.

## Roles and access

The API enforces access on every protected request. The current policy deliberately has no per-patient consent grant workflow for doctor/admin access.

| Action | Patient | Doctor | Hospital admin | Auditor |
|---|---|---|---|---|
| Read patient profile and records | Assigned patient only | All seeded patients | All seeded patients | No |
| Create or update a patient profile | No | All synthetic patients | All synthetic patients | No |
| Create or amend a synthetic record | No | All seeded patients | All seeded patients | No |
| List the patient directory | No | Yes | Yes | No |
| Read medical/audit ledgers and run verification | Own patient | Medical ledger and verification | All patients | Ledger and audit inspection |
| Issue QR access | Own patient | Any patient | Any patient | No |
| Revoke QR access | Own patient | No | Any patient | No |
| Import synthetic patient profiles | No | No | Yes | No |
| Import synthetic legacy medical records | No | No | Yes | No |
| Run the demo tamper/restore controls | No | No | Yes | No |

The QR bearer link is a separate, short-lived exception: possession grants read access to the patient and records encoded by that token, as described below. It does not grant record writes, ledger access, administrative actions, or proof of identity.

## QR access and its limits

- A QR contains an opaque, high-entropy bearer token in a URL fragment. The browser removes the fragment before sending the token to the API.
- The database stores a token hash rather than the raw token. Tokens are rate-limited, audited, expiring, revocable, and use-limited.
- UI-issued links allow one use and expire after 15 minutes. The scanner receives the patient's profile and records, not ledger or administrative privileges.
- Anyone who obtains the active link can use it first. A QR code does not prove who scanned it or whether the holder is a clinician.
- Local QR use works on the same computer. A phone requires a reachable deployment with HTTPS and matching app/API URLs; a `localhost` link cannot be opened from a different device.
- The Compose services bind to loopback on the host. This repository does not configure a public domain, TLS termination, network exposure, or a production deployment.

To use a separately deployed HTTPS environment, set all three values in its environment:

- `MEDCHAIN_PUBLIC_BASE_URL` — browser-reachable HTTPS origin used to build QR links.
- `VITE_API_BASE_URL` — browser-reachable API base URL.
- `WEB_ORIGIN` — exact origin of the web app, including scheme and port if any.

The local Compose setup is not made publicly reachable by changing only the QR URL.

## Data and ledger behavior

- Sensitive patient-profile fields and complete medical-record payloads use AES-256-GCM before MongoDB writes. Each encrypted envelope uses a fresh 96-bit nonce, authentication tag, key ID, and associated data bound to patient, document, version, and content type. Patient IDs and limited query metadata remain visible for indexes and ledger relationships.
- New record events use keyed HMAC-SHA-256 commitments over canonical plaintext, with key ID included, so ledger blocks do not reveal guessable plain hashes of clinical content. Ledger blocks themselves use SHA-256 and Ed25519 signatures. Existing SHA-256 record commitments remain verifiable after migration because the original unchanged record is decrypted for comparison.
- Encryption keys are provided through the environment and are not stored in MongoDB. Losing a key makes its data unreadable. This is application-level document encryption, not whole-disk or database-volume encryption.
- Each patient has a separate medical chain and audit chain. Reads, writes, QR actions, imports, and integrity checks create audit evidence.
- Canonicalized data is hashed with SHA-256. Ledger blocks and checkpoints use Ed25519 signatures.
- MongoDB runs as a one-member replica set so transactions can atomically save record changes and ledger events. This is a local persistence strategy, not a distributed blockchain or consensus network.
- The named Docker volume `medchain-data` persists MongoDB data across normal stops. The host `checkpoints/` directory is mounted separately and holds signed checkpoint exports.
- Signed checkpoints strengthen the demo's integrity checks, but a checkpoint on the same computer is not an independently protected backup. Store signing keys and any retained checkpoint copies securely.

### Migrate an existing plaintext database

The application does not silently rewrite an existing database at startup. Before migration, preserve both signing and encryption keys and create a protected database backup. The following archive contains database contents; keep it private and out of Git:

```sh
mkdir -p backups && chmod 700 backups
docker compose exec -T mongo mongodump --db medchain --archive --gzip > backups/medchain-before-encryption.archive.gz
chmod 600 backups/medchain-before-encryption.archive.gz
```

Then inspect the number of legacy plaintext documents:

```sh
docker compose exec api python -m app.migrate_encryption
```

After backing up, apply the reversible in-place migration and verify every patient's ledger:

```sh
docker compose exec api python -m app.migrate_encryption --apply
```

The report includes encrypted profile/record counts, failures, and per-patient verification results. Old record blocks keep their original SHA-256 commitments; the verifier decrypts each migrated record in memory and recalculates the historical hash. The same encryption key version must remain configured to read or verify that data.

## Configuration

Copy `.env.example` to `.env` and edit the local values. Compose reads `.env` automatically from the project directory.

| Setting | Default | Purpose |
|---|---|---|
| `WEB_PORT` | `5173` | Host port for the browser app; bound to `127.0.0.1`. |
| `API_PORT` | `8000` | Host port for the API; bound to `127.0.0.1`. |
| `VITE_API_BASE_URL` | `http://localhost:8000` | API URL used by the browser. |
| `WEB_ORIGIN` | `http://localhost:5173` | The single browser origin allowed by API CORS. Credentials are not allowed by CORS. |
| `MEDCHAIN_PUBLIC_BASE_URL` | `http://localhost:5173` | Web URL embedded in locally issued QR links. |
| `MONGODB_URL` | `mongodb://mongo:27017/?replicaSet=rs0` | API-to-MongoDB URL inside the Compose network. Do not replace `mongo` with `localhost` for Compose. |
| `MONGODB_DB_NAME` | `medchain` | Database name. |
| `MEDCHAIN_SIGNING_KEY_ID` | `medchain-demo-key-01` | Identifier associated with the local Ed25519 key. |
| `MEDCHAIN_SIGNING_PRIVATE_KEY_B64` | Empty in example | Private signing key generated for this local installation. Required for protected application workflows. |
| `MEDCHAIN_TRUSTED_PUBLIC_KEYS_JSON` | `{}` in example | JSON mapping of key IDs to their base64 public keys. Set it from key-generator output. |
| `MEDCHAIN_ENCRYPTION_KEY_ID` | `medchain-local-01` | Active AES-256-GCM key version. |
| `MEDCHAIN_ENCRYPTION_KEYS_JSON` | `{}` in example | JSON mapping of retained encryption key IDs to base64 32-byte keys. Required for protected patient and record operations. |
| `MEDCHAIN_DEMO_USERS_JSON` | Local demo users | Demo accounts, roles, and patient assignments. Passwords must be at least 12 characters. |
| `DEMO_MODE` | `true` | Enables local demo authentication and demo-only workflows. |
| `CHECKPOINT_DIR` | `/app/checkpoints` | Checkpoint export directory inside the API container. |
| `APP_UID`, `APP_GID` | `1000`, `1000` | User/group ID used by the API container for the host checkpoint directory. |

If your host user is not UID/GID `1000:1000`, set `APP_UID` and `APP_GID` in `.env` to the values shown by `id -u` and `id -g`. This lets the API container write checkpoint files to `./checkpoints`.

If a port is already in use, change the relevant values together. For example, if you set `API_PORT=18000` and `WEB_PORT=15173`, also set:

```dotenv
VITE_API_BASE_URL=http://localhost:18000
WEB_ORIGIN=http://localhost:15173
MEDCHAIN_PUBLIC_BASE_URL=http://localhost:15173
```

Rebuild the web image after changing `VITE_API_BASE_URL`, because Vite embeds that value when the image is built. Recreate the services after changing environment settings:

```sh
docker compose up -d --build
```

## API reference

The full request/response schemas are available from Swagger at <http://localhost:8000/docs> while the app is running. All application routes use the `/api/v1` prefix.

| Route | Purpose |
|---|---|
| `POST /api/v1/auth/login` | Sign in with a configured demo username and password. |
| `POST /api/v1/demo/seed` | Create the idempotent synthetic dataset; hospital admin only. |
| `GET /api/v1/patients` | List the directory; doctor or hospital admin only. |
| `POST /api/v1/patients` | Create a synthetic encrypted profile and signed registration blocks; doctor or hospital admin. |
| `GET /api/v1/patients/{patient_id}` | Read a patient profile subject to role/ownership rules. |
| `PUT /api/v1/patients/{patient_id}` | Save a new immutable profile version and ledger events; doctor or hospital admin. |
| `GET /api/v1/patients/{patient_id}/versions` | Read authorized patient profile history. |
| `POST /api/v1/patients/import/preview` | Validate a synthetic CSV/JSON batch without writing; hospital admin only. |
| `POST /api/v1/patients/import` | Import an idempotent synthetic patient batch and persist its report; hospital admin only. |
| `GET /api/v1/patients/imports/{job_id}` | Retrieve import-job status and report; hospital admin only. |
| `GET /api/v1/patients/{patient_id}/records` | Read and filter records. |
| `GET /api/v1/patients/{patient_id}/bundle` | Get profile, records, timeline, and verification summary. |
| `GET /api/v1/patients/{patient_id}/timeline` | Read the chronological record timeline. |
| `POST /api/v1/patients/{patient_id}/records` | Create a synthetic record; doctor or hospital admin. |
| `POST /api/v1/patients/{patient_id}/records/{record_id}/amend` | Create a new version of the latest record; doctor or hospital admin. |
| `GET /api/v1/patients/{patient_id}/medical-ledger` | Read the patient's medical chain. |
| `GET /api/v1/patients/{patient_id}/audit-ledger` | Read the patient's audit chain for authorized roles. |
| `GET /api/v1/patients/{patient_id}/access-history` | Read security-sensitive patient access events. |
| `GET /api/v1/patients/{patient_id}/checkpoints` | List signed checkpoint metadata. |
| `POST /api/v1/patients/{patient_id}/verify` | Verify records, both chains, signatures, and checkpoints. |
| `POST /api/v1/patients/{patient_id}/qr` | Issue profile/record read access for an authorized issuer. |
| `GET /api/v1/patients/{patient_id}/qr` | List QR credentials for an authorized patient/admin. |
| `POST /api/v1/patients/{patient_id}/qr/{token_id}/revoke` | Revoke a QR credential. |
| `POST /api/v1/access/validate` | Validate a QR bearer token and return its allowed profile/records. |
| `POST /api/v1/migration/csv`, `/json`, `/fhir` | Import explicitly synthetic legacy data; hospital admin only. |
| `POST /api/v1/demo/patients/{patient_id}/tamper` | Alter a named seeded record in demo mode; hospital admin only. |
| `POST /api/v1/demo/patients/{patient_id}/tamper/reset` | Restore that demo record; hospital admin only. |

Health routes are outside the versioned API prefix: `GET /health` checks liveness, and `GET /health/ready` pings MongoDB.

## Developer checks

### Smoke check

Start the Compose stack first, then run:

```sh
./scripts/smoke.sh
```

It checks API liveness, MongoDB-backed readiness, the configured CORS origin, and that the web page responds. With custom ports, pass matching URLs explicitly. For the `18000` API and `15173` web ports shown above:

```sh
API_BASE_URL=http://localhost:18000 \
WEB_URL=http://localhost:15173 \
WEB_ORIGIN=http://localhost:15173 \
./scripts/smoke.sh
```

### Backend unit and MongoDB integration tests

```sh
docker compose -p medchain-verify --profile tests run --build --rm backend-tests
```

The `medchain-verify` Compose project creates its own MongoDB service and named volume, separate from the application's default database volume.

### Frontend production build

For a host-side build, use Node.js 24 or later:

```sh
cd frontend
npm ci
npm run build
```

## Stop, restart, and reset

Stop a foreground run with `Ctrl+C`, or stop the stack from the project directory:

```sh
docker compose down
```

Normal stops retain the MongoDB named volume and the external `checkpoints/` directory. To delete the MongoDB database and all checkpoint copies stored inside it:

```sh
docker compose down --volumes
```

That command does not delete `./checkpoints`. To also remove local checkpoint exports, delete that directory yourself after stopping the stack. This reset is destructive and removes the local verification history.

## Troubleshooting

| Symptom | What to check |
|---|---|
| Browser says the API is unavailable | Check `docker compose ps` and `docker compose logs -f api mongo`. Confirm `/health/ready` responds and `VITE_API_BASE_URL` points to the API host port. |
| Login or application requests return a server error | Confirm signing and encryption key settings were copied into `.env`, demo passwords are at least 12 characters, and `DEMO_MODE=true`. Recreate the API with `docker compose up -d --build api`. |
| Login says invalid username/password | Use a username from the table above and the password currently set in its `.env` entry. Restart the API after editing user configuration. |
| Patient directory is empty | Sign in as `admin-demo`, select **Initialize demo dataset**, then refresh the directory. |
| Port is already allocated | Change `API_PORT` or `WEB_PORT` in `.env` and also update the matching browser URL/CORS/QR URL settings. Rebuild with `docker compose up -d --build`. |
| Checkpoint writes fail | Create `checkpoints/` and set `APP_UID`/`APP_GID` to your local IDs. |
| Phone cannot open QR link | A phone cannot route to the computer's `localhost`. Use a reachable HTTPS deployment and configure all three QR/web/API origin settings. |
| Camera scan does not start | Allow camera access in the browser and use localhost or HTTPS. Pasting the QR access URL/token is an alternative. |
| Docker changes do not show in the browser | Rebuild the frontend image with `docker compose up -d --build web`; force-refresh the browser page. |

Useful commands:

```sh
docker compose ps                 # service state and health
docker compose logs -f api        # API logs
docker compose logs -f web        # frontend logs
docker compose restart api        # restart API without deleting database data
```

## Security and project limits

This is a local simulation, not a production healthcare platform. It does not provide a clinical identity provider, managed key vault, whole-disk/database-volume encryption, real deployment hardening, distributed consensus, high availability, or compliance certification. Do not infer disaster recovery or production-grade authorization from this demo.

The implementation demonstrates selected controls: profile and record payloads use AES-256-GCM at the API persistence boundary; record commitments use keyed HMAC-SHA-256; password hashes use salted PBKDF2; session and QR tokens are stored as hashes; API permissions are checked on the server; CORS is restricted to one configured origin without credentialed requests; record changes are audited; and SHA-256/Ed25519 checks make ledger changes detectable. Keys are local environment configuration, not managed by a key vault. These controls do not make this project suitable for real patient information.

Use synthetic data only. The QR workflow is intentionally bearer-based: whoever holds an active link may use it, and the app cannot identify that person. Local Compose binds the API and web ports to loopback and is intended for a controlled local walkthrough.

## Repository layout

```text
backend/
  app/main.py                 FastAPI app and health endpoints
  app/api.py                  Patient, record, QR, migration, ledger, and demo routes
  app/core/config.py          Environment-backed configuration
  app/crypto/                 Canonical JSON, AES-GCM, keyed commitments, Ed25519 keys
  app/domain/                 Access control, seed, patient/record imports, tamper, ledger rules
  app/repositories/           MongoDB persistence and transactions
  tests/                      Backend unit and integration tests
frontend/
  src/App.tsx                 React workflows and navigation
  src/api.ts                  Typed API client
  src/style.css               Application styling
docker-compose.yml            Local MongoDB, API, frontend, and test services
.env.example                 Safe local configuration template
scripts/smoke.sh              Liveness, readiness, CORS, and web smoke check
adr/                          Accepted architecture decisions
```
