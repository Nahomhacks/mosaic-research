# MOSAIC Dashboard

## Purpose

The dashboard makes the complete MOSAIC research state inspectable without weakening
the evidence or decision boundaries of the CLI. It is a local research cockpit, not a
broker terminal.

## Views

- **Mandate** — every saved investor configuration field.
- **Overview** — current decision state, evidence count, conflicts, thesis, next
  action, and all six hard gates.
- **Research** — thesis, anti-thesis, variant view, financial condition, valuation,
  scenarios, and entry/exit conditions.
- **Evidence** — searchable append-only ledger with raw text, provenance, record
  hashes, and integrity status.
- **Gates** — matched hard-gate and assessment state, rationale, evidence citations,
  and the allowed/blocked decision ladder.
- **Sizing** — read-only deterministic calculator with explicit eligibility and gap
  risk language. It cannot place an order.
- **History** — immutable revision timeline.
- **Raw state** — searchable complete case packet so no persisted field is hidden.

## Data boundary

`src/mosaic/dashboard.py` exposes a GET-only localhost API. It calls
`MosaicStore.get_workspace_snapshot`, which reads configuration, current cases,
evidence, and history inside one SQLite read transaction, then composes `assess_case`
and `calculate_position_size`. Current case reads therefore retain database identity,
hard-gate topology, lifecycle, passed-evidence integrity, and cross-surface snapshot
consistency. Historical snapshots are labeled as audit records and are never treated
as current actionability.

The frontend offers an explicit, clearly labeled representative preview when the local
service is absent. A public deployment is intentionally deferred because a hosted worker
cannot read the local SQLite store. Publishing real portfolio data requires an
explicitly authorized sync, authentication, encryption, and access-control design.

## Run

From the repository root after setting `PYTHONPATH=src` or installing the package:

```powershell
npm --prefix dashboard install
python -m mosaic init
python -m mosaic dashboard
```

The dashboard opens at `http://localhost:3000`. The API defaults to
`http://127.0.0.1:8765` and is proxied by the frontend development server.
