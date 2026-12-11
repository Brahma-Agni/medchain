# ADR 0001: Phase 1 runtime shape

- **Status:** Accepted
- **Date:** 2026-12-10

## Context

The repository initially contains only the MedChain design pack. Phase 1 requires a runnable local skeleton with FastAPI, React/Vite/TypeScript, MongoDB, Docker Compose, configuration, health checks, and a repeatable check path.

## Decision

Use three Compose services: `api`, `web`, and `mongo`. The API runs FastAPI on port 8000, the web shell runs Vite on port 5173, and MongoDB uses its default internal port with a named persistent volume. The API exposes `/health` for liveness and `/health/ready` for MongoDB readiness. The web shell calls the API through `VITE_API_BASE_URL`, defaulting to the host-reachable API URL.

## Consequences

The browser reaches the published API port; containers address each other by Compose service name. MongoDB data persists across container recreation. The API readiness check proves an actual database ping. Patient, ledger, QR, and auth workflows remain explicitly out of Phase 1.
