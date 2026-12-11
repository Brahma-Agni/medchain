# MedChain Phases 1–9

MedChain is an educational local simulation. Use synthetic data only; it is not for real patient records or clinical use.

## Run after cloning

You need Git and Docker with the Docker Compose plugin. Docker builds and runs MongoDB, the API, and the web app; you do not need to install Python or Node.js for this path.

```sh
git clone <repository-url> medchain
cd medchain
cp .env.example .env
mkdir -p checkpoints
docker compose up --build
```

Keep `docker compose up --build` running while you use the app. On the first run, Docker downloads the images and builds the API and web containers. If your local account is not UID/GID `1000:1000`, set `APP_UID` and `APP_GID` in `.env` to the values from `id -u` and `id -g` so checkpoint files are writable. The demo accounts use placeholder passwords in `.env`; replace `replace-this-demo-password` with a password you choose before signing in.

Open the app at <http://localhost:5173>. Use `Ctrl+C` in the terminal to stop the foreground Compose run, or run `docker compose down` from the project directory.

The API container runs as `APP_UID:APP_GID` (defaults to `1000:1000`); create `checkpoints/` as the same host user so signed exports remain locally readable. Adjust those values in `.env` if your host user uses different IDs.

MongoDB runs as a single-node replica set for atomic record/ledger transactions. The replica set does not provide distributed consensus or production availability.

For local signing and checkpoint exports, generate a demo keypair after installing backend dependencies. Put the printed values in the ignored `.env` file before running ledger operations:

```sh
cd backend
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python -m app.crypto.keygen
```

The private key must remain in `.env`; the public key mapping is used to verify blocks and checkpoints. The Compose checkpoint mount at `./checkpoints` is outside MongoDB's data volume.

The `.env.example` includes local-only demo users for a patient, doctor, hospital admin, and auditor. Replace their sample passwords in `.env`. Password login and the patient APIs are available only when `DEMO_MODE=true`; this configuration is for the synthetic local simulation, not deployment.

Open the application at <http://localhost:5173>. The API is at <http://localhost:8000>; its interactive reference is at <http://localhost:8000/docs>. MongoDB is reachable only by services on the Compose network. Change host ports or `VITE_API_BASE_URL` in `.env` when the defaults conflict with your setup. `WEB_ORIGIN` must match the web page's origin. If you change ports, set matching `API_BASE_URL`, `WEB_URL`, and `WEB_ORIGIN` values when running `scripts/smoke.sh`.

## Check

```sh
./scripts/smoke.sh
```

The smoke command checks API liveness, API readiness (a real MongoDB ping), the configured CORS origin, and the web response. Compose waits for MongoDB readiness before starting the API, then for API readiness before starting the web service. For frontend compilation, use Node.js 24 or later and run `cd frontend && npm ci && npm run build`.

## Stop and reset

```sh
docker compose down
```

The named MongoDB volume persists across normal stops. The `checkpoints/` directory is separate and retained independently. To delete database state (including its database checkpoint copies) but keep external checkpoint files:

```sh
docker compose down --volumes
```

## Backend tests

Run the unit and MongoDB integration suite against a separate Compose project and database volume:

```sh
docker compose -p medchain-verify --profile tests run --build --rm backend-tests
```

This test profile leaves the app's database volume untouched.

## Use the application

- Sign in using a demo username and password configured in the ignored local `.env`. `patient-demo` is assigned to `PAT-1001`; `patient-demo-1002` through `patient-demo-1005` are assigned to `PAT-1002` through `PAT-1005`. Never put secrets in source files or share demo passwords.
- The hospital admin selects **Initialize demo dataset** to create eight fictional patients and 32 timeline records. This operation is idempotent.
- A patient account can read only its assigned patient. Authenticated doctors and hospital admins can access all synthetic patients without a separate grant step. The API checks the role and patient ownership on every request.
- Sign in as `doctor-demo`, open **Patient directory**, and select a patient (or paste a patient code in **Patient records**). Doctors and hospital admins can access all synthetic patient records. They can create fictional records and amend the latest version. Amendments add a new version and ledger event; they never overwrite the previous record. Read, create, and amend events are recorded in the patient's audit ledger.
- The **Patient records** page is the read workflow for doctors, admins, and patients. Doctors and admins may enter any patient ID; a patient account can open only its assigned patient. Other roles are denied.
- Use **QR access** to issue a single-use code containing an opaque bearer token. Opening its link scans and validates the token directly, then displays the patient code, profile, and records without a second login. The API stores only a hash, limits the scopes to patient/profile and record reads, expires UI-issued tokens after 15 minutes, and supports revocation. Anyone holding an active QR can use it; it does not identify the scanner.
- Use **Ledger explorer** to inspect the separate medical and audit chains, signed checkpoints, and access events. **Run verification** separately from record retrieval to see chain and record-hash status.
- The hospital admin can import explicitly synthetic CSV, JSON, or supported FHIR-shaped files. The report shows imported, duplicate, and rejected rows, while imported records retain provenance and ledger events.
- The hospital admin's **Integrity lab** deliberately alters one named seeded record so verification fails, then restores the original from a temporary backup. Use this control only for a demo and reset it afterward.

Camera scanning requires browser camera permission and a secure browser context (localhost is allowed). A phone scanning a `localhost` QR cannot reach the laptop. Before using another device, deploy the app behind HTTPS and set `MEDCHAIN_PUBLIC_BASE_URL` to the app's reachable address, `VITE_API_BASE_URL` to the reachable API address, and `WEB_ORIGIN` to the exact app origin. The Compose development ports bind to loopback and are not a public deployment.

The React UI keeps session and QR tokens in memory only. The QR token is removed from the URL fragment before validation. Signing out clears the current tab's session state. The app remains an educational local simulation using synthetic data only and is not for real patient information or clinical use.
