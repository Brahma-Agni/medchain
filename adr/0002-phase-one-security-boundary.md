# ADR 0002: Phase 1 security boundary

- **Status:** Accepted
- **Date:** 2026-12-10

## Context

The system is a local educational simulation, but its later phases handle synthetic medical records and bearer credentials. The skeleton must not normalize unsafe defaults.

## Decision

Phase 1 uses environment-backed settings, placeholder-only `.env.example`, a narrowly configured web origin for CORS, no credentialed wildcard CORS, and health responses that disclose no secrets. UI copy identifies the service as a synthetic-data demo. No patient data or QR token feature is added in this phase.

## Consequences

The initial app is safe to extend without implying real clinical readiness. Any later authentication, signing key, QR token, ledger, or data handling decision must satisfy the security rules and receive a phase-appropriate review.
