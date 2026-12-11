# ADR 0004: Demo access and migration boundaries

- Status: accepted
- Date: 2026-12-10

## Context

Phases 4–6 add patient-scoped API access, legacy imports, and QR bearer credentials to a local synthetic-data simulation. The server must enforce access rules, preserve audit evidence, and never store raw passwords or QR tokens.

## Decisions

- Demo accounts are configured through `MEDCHAIN_DEMO_USERS_JSON` only when `DEMO_MODE=true`. Passwords are stored as salted PBKDF2-HMAC-SHA256 hashes. Login returns an opaque eight-hour session token; MongoDB stores its SHA-256 hash.
- Authorization is enforced by FastAPI dependencies and security services. Patient users can act only on their configured patient. Doctors and hospital admins can access any synthetic patient; patient users are limited to their configured patient. Other roles are denied patient record access; hospital-admin migration/seed operations are role-gated. See ADR 0007 for the current access policy.
- - QR tokens contain 256 bits of random entropy. MongoDB stores only the token hash, patient scope, allowed scopes, expiry, revocation state, and use counter. The default is one use, and expiry is capped at one hour. The returned URL carries the token in a fragment so browsers do not send it in HTTP request paths.
- Rate limits use atomic MongoDB window counters keyed by a hash of the operation and source IP. Expiry is checked by the application and expired counter documents are cleaned during requests. Existing TTL indexes are migrated to ordinary expiry lookup indexes because the local MongoDB 8.0.40 test environment aborted while building the rate-limit TTL index.
- Migration accepts only explicitly synthetic CSV, JSON, and a constrained FHIR-shaped Bundle of Encounter, Observation, and MedicationRequest resources. Inputs are limited to 1 MB, normalized into canonical records, tagged with source/import/user provenance, deduplicated, and written with medical and audit ledger events.
- Protected reads, QR lifecycle actions, integrity checks, import records, and denied security actions create audit evidence. Tokens, passwords, and clinical payloads are excluded from logs and security-event documents.

## Consequences

- The demo illustrates authenticated role authorization and QR revocation behavior; it is not an identity provider or production authentication design.
- QR validation requires an authenticated eligible account; possession of a QR token does not establish the scanner's identity.
- The browser scanner and QR rendering UI are deferred to Phase 7. Phase 6 exposes issuance and validation APIs.
- The rate-limit counter collection is cleaned opportunistically by application requests rather than MongoDB's TTL monitor.
