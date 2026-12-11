# Repository instructions

- Read `ARCHITECTURE.md`, `IMPLEMENTATION_PLAN.md`, and the relevant design-pack documents before changing shared contracts.
- Keep this project an educational local simulation with synthetic data only. Never use real patient records, credentials, or secrets.
- Implement only the current phase's scope. Do not claim later-phase functionality before it exists.
- Follow the frozen Phase 1 contracts: FastAPI `/health` and `/health/ready`, React/Vite/TypeScript, MongoDB service `mongo`, named data volume, configurable browser API URL, and narrow non-credentialed CORS.
- Preserve clear service boundaries and existing conventions. Keep configuration environment-backed and provide placeholders only in `.env.example`.
- Do not weaken security constraints in `MedChain_Multi_Agent_Documentation_Pack/MedChain_Docs/03_SECURITY_AND_LEDGER_RULES.md`.
- Run the checks required by the active phase and report only commands actually run and their actual results.
- Keep assignments disjoint; coordinate any shared contract change through A0 and record consequential decisions in `adr/`.
