# Dashboard working agreements

- Keep the dashboard read-only. Research mutations remain explicit CLI/application
  actions behind the existing storage invariants.
- Use `npm run build` as the required frontend verification.
- Preserve the Sites/Vinext stack and the `/api` localhost proxy.
- Render `UNKNOWN`, `NOT_CALCULATED`, conflicts, and gate blockers explicitly.
- Do not imply live quotes, broker connectivity, or order execution.
- Do not add hosted persistence, authentication, sync, or deployment of portfolio
  data without explicit authorization and a reviewed privacy boundary.
