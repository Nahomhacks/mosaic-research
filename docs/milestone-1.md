# Milestone 1 — Auditable Case-State Kernel

## Goal

Prove that MOSAIC can create, update, assess, and recover an evidence-driven ticker
case without inventing missing data or relying on an external service.

## Acceptance criteria

- [x] A fresh store initializes idempotently.
- [x] Investor settings persist while omitted values remain `UNKNOWN`.
- [x] Shorting, options, and leverage default to disabled.
- [x] `/NEW TEST` persists a complete `v0.1` case across process restarts.
- [x] Evidence receives stable `E001`-style IDs, provenance, raw-text and complete
      record hashes, and readability fields.
- [x] Client IDs make evidence retries idempotent.
- [x] Command-like evidence remains inert data.
- [x] Conflicting evidence remains preserved and visible as an open conflict.
- [x] Full case snapshots and thesis versions form an append-only audit history.
- [x] New evidence and central-thesis changes invalidate stale dependent gate passes.
- [x] Required failed or unknown gates block exposure states; high scores cannot
      bypass gates.
- [x] Standard hard gates cannot be bypassed as optional/not-applicable, and a pass
      requires integrity-verified evidence IDs plus a rationale.
- [x] Missing, extra, mismatched, or malformed standard-gate topology blocks exposure
      while preserving risk-reducing `TRIM` and `EXIT` transitions.
- [x] Scenario probabilities, weighted scores, and common-stock sizing use
      deterministic `Decimal` arithmetic.
- [x] Exact probability totals and risk-budget share floors cannot pass through
      context rounding or non-finite JSON values.
- [x] Missing risk inputs return `NOT_CALCULATED`.
- [x] `/STATE` exports the complete portable packet in JSON or dependency-free YAML.
- [x] Automated tests cover the critical trust and calculation boundaries.
- [x] Concurrent first-time initialization, malformed state types, portfolio
      restrictions, and hostile numeric magnitudes fail deterministically.
- [x] Lifecycle aliases are canonicalized on write, and malformed saved mandate types
      cannot relax sizing restrictions.
- [x] Look-alike, malformed, partial, and unsupported-version SQLite stores are
      rejected before MOSAIC mutates or trusts them.

## Explicitly deferred

- Natural-language routing beyond the implemented slash aliases
- Automated web research and primary-source retrieval
- Screenshot OCR and image storage
- Full phase 0–9 research orchestration
- IC memo and ingestion-delta narrative generation
- Conflict resolution and evidence amendment workflows
- Portfolio correlation, benchmark, and cash comparison
- Monitoring schedulers and external alerts
- Broker connectivity or autonomous execution

## Next milestone

Add evidence amendment/conflict resolution and a read-only SEC/company-IR adapter.
The adapter should cache the raw source, publication/event/reporting dates, canonical
security identity, and content hash. The case engine should then support one real
`/QUICK` research pass whose claims are fully linked to primary-source evidence IDs.
