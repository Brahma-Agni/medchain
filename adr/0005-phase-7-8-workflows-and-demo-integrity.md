# ADR 0005: Frontend sessions and reversible demo integrity workflow

**Status:** Accepted

## Context

Phases 7 and 8 need a usable UI for the existing API contracts, plus an end-to-end way to demonstrate that an altered seeded record fails cryptographic verification. The application remains a local synthetic-data simulation.

## Decisions

- The React app calls the versioned API through one typed client. Session and QR bearer tokens remain in component memory; sign-out clears them. The camera decoder is loaded only when the QR scanner is opened.
- QR creation uses a local browser encoder. Camera scanning decodes in the browser; tokens are sent only to the configured MedChain API for validation. The fragment-based token URL is removed from the address bar before validation.
- Demo tampering is exposed only when `DEMO_MODE=true` and only to the hospital-admin role. It accepts a seeded synthetic record ID, stores a temporary same-database backup, changes the record summary, and returns verification results. A separate reset operation restores and removes that backup.
- The UI labels the operation as intentional corruption and does not imply the MongoDB backup is independent or immutable. The demo must restore the record after showing the integrity failure.
- The backend suite verifies eight distinct patient QR credentials and that every token returns only its matching patient's bundle. Separate tests verify the `INVALID` and restored `VALID` tamper states.

## Consequences

- The browser can scan on localhost when camera permission is allowed; a separate phone cannot reach a `localhost` URL. Cross-device demo use needs a trusted reachable base URL and HTTPS.
- The reversible tamper backup is a demonstration aid, not a recovery mechanism or tamper-proof storage. A crash during the demo may require the admin to call the reset route again.
- Browser refresh clears the UI session and any displayed raw QR grant. The backend still enforces credential expiry, use limits, role and patient scope.
