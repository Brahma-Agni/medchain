# ADR 0008: Direct QR bearer access to patient records

- Status: accepted
- Date: 2026-12-11

## Context

The QR workflow should let a scanner open the patient record directly from the QR link. Requiring a second demo login defeats that handoff. The security rules allow access based solely on QR possession when the UI clearly states that the token does not identify its holder.

## Decision

- New QR credentials are bearer credentials. Possession of the token authorizes only `patient:read` and `records:read` for the patient scope stored with that token. New QR credentials cannot include ledger, audit, write, or administrative scopes.
- Scanning the QR link opens `/access#token=…`; the browser strips the fragment before sending the token to the API. The backend validates the token and returns the authorized patient profile and records without requiring a session.
- Keep 256-bit opaque random tokens, hash-only storage, 15-minute expiry and one-use defaults in the UI, use limits, revocation, validation rate limits, and audit events. The read audit event identifies the QR token ID, not the scanner's identity; security events retain the source IP. Raw tokens are never logged or persisted.
- Existing credentials without `access_mode: "bearer"` remain subject to the previous authenticated role/ownership check, so this policy does not retroactively widen already issued credentials.
- The QR screen and direct-access page state that anyone holding an active code can use it and that the scanner is not identified. The project remains a synthetic-only local educational simulation and must not be used for real patient data or clinical care.
- For a phone to reach a QR destination, deployments must set `MEDCHAIN_PUBLIC_BASE_URL` to the app's reachable HTTPS origin, `VITE_API_BASE_URL` to the reachable API URL, and `WEB_ORIGIN` to the exact app origin. Local Compose remains loopback-bound; this ADR does not expose development services to the network.

## Consequences

- A scanner can view the scoped synthetic record immediately without a demo login.
- Anyone who obtains the QR may use the one-use capability before it expires or is revoked; the QR is not identity proof.
- A real-world deployment, domain, TLS termination, and production identity/security controls are outside this local simulation and still need to be supplied separately.
- This supersedes only ADR 0007's requirement that QR validation require a signed-in account. ADR 0007's doctor/admin and patient role policy for ordinary application endpoints remains in force.
