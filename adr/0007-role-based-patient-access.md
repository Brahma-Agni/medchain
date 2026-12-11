# ADR 0007: Role-based patient access and authenticated QR lookup

- Status: accepted
- Date: 2026-12-11

## Context

The demo workflow should not ask patients to grant role-scoped access before a doctor or administrator can view the synthetic records. Access still needs backend enforcement, auditing, patient ownership checks, and the opaque QR constraints already defined by the security rules.

## Decision

- Retire consent-grant API endpoints and remove the grant/revoke controls from the frontend. Previously stored consent entries are historical only and do not authorize access.
- Authenticated doctors and hospital admins can read, create, and amend records for any patient in the synthetic dataset. A patient account can read its assigned patient only. All other roles are denied profile and record access.
- Keep QR URLs opaque and short-lived. QR validation requires an authenticated doctor, hospital admin, or the matching patient account. An authorized QR result can include the patient's profile and full record payloads for the encoded scopes.
- Continue auditing protected reads, writes, QR lifecycle events, and denied requests. The API remains default-deny.

## Consequences

- A doctor/admin can look up a patient by patient code without a separate grant step. The code alone does not authenticate the user.
- A patient does not need to approve a grant for the demo's doctor/admin roles; this is a deliberate educational role policy for synthetic data, not a production access model.
- QR possession alone cannot retrieve patient information. The user must sign in and pass the same role or ownership checks as the ordinary patient workflow.
- ADR 0004's consent-based policy and ADR 0006's patient-granted scopes are superseded for current behavior. Record versioning and preservation decisions from ADR 0006 remain in force.

The QR-specific requirement for an authenticated scanner is superseded by [ADR 0008](0008-qr-bearer-record-access.md). All other role and ownership rules in this ADR remain active.
