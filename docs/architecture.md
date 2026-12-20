# Architecture

## Design target

MOSAIC's first foundation is a deterministic, recoverable case-state kernel. It
must remain useful without a network connection, paid data source, model provider,
or broker account. Narrative research can be added around the kernel; it does not
own evidence identity, history, gating, or financial arithmetic.

```text
CLI
 └─ application services
     ├─ domain validation
     ├─ hard-gate evaluator
     ├─ Decimal-based calculations
     ├─ portable JSON/YAML renderer
     └─ SQLite repository
         ├─ investor configuration revisions
         ├─ current case snapshots
         ├─ append-only case revisions
         ├─ immutable evidence records
         └─ unresolved evidence conflicts
```

The runtime uses only the Python 3.11 standard library. SQLite writes that change a
case and its revision history occur in the same transaction. First-time database
creation is serialized; an application identity marker, schema version, and complete
table/column signature are checked before normal connections enable WAL.
Connections are short-lived with foreign keys enabled.

The optional dashboard adds a separate presentation layer. A localhost-only,
standard-library HTTP service composes the existing public store and service methods;
it never queries SQLite directly and rejects mutation methods. The Sites frontend
proxies `/api` to that service during local use. This preserves a single source of
truth for schema checks, evidence integrity, gate evaluation, and Decimal sizing.

## Domain invariants

- A new case begins at `v0.1`, `WATCH`, and `NO ACTION`.
- Missing facts are `UNKNOWN`; missing sizing inputs are `NOT_CALCULATED`.
- Evidence IDs are monotonically allocated within a case.
- A client evidence ID is an idempotency key.
- Newly created evidence stales thesis-dependent gates and removes stale exposure
  eligibility until the evidence is reviewed; an exact idempotent replay does not.
- Raw evidence and its complete canonical envelope receive SHA-256 digests, which
  are verified on read; evidence text cannot invoke CLI commands.
- Conflicting evidence is retained on both sides and creates an open conflict.
- Replacing an established central thesis requires an explicit thesis-change event.
- Changing decision-relevant inputs invalidates the dependent gate assessments;
  changing security identity invalidates every gate.
- A central thesis change increments its version, invalidates dependent gates, and
  downgrades stale actionability.
- Required `FAIL` or `UNKNOWN` gates block exposure states regardless of score.
- The hard-gate state must contain exactly the six standard gates, all required and
  mirrored by matching assessment states. They cannot be optional or not applicable;
  `PASS` requires cited evidence and substantive rationale, and each cited record must
  pass integrity verification at assessment time and again when a passed gate is
  consumed. Malformed topology evaluates as six required `UNKNOWN` gates, blocking
  exposure without blocking risk-reducing `TRIM` or `EXIT`.
- Risk-reducing `TRIM` and `EXIT` states remain available.
- Decimal, rather than binary floating point, owns money, probability, and score math.
- Supplied Decimal precision and exponent are bounded; arithmetic runs in a larger
  local context so validation and share floors cannot be changed by ambient context
  rounding. Non-finite or binary-float state values are not portable and are rejected.
- The common-stock sizing function cannot be reused for shorts, options, or leverage.
- Sizing validates canonical lifecycle and execution-mandate types before calculation;
  malformed direction, security-type lists, or boolean flags fail closed.
- Explicit ticker restrictions and the configured active-position limit block new
  sizing eligibility; constraints without sufficient portfolio inputs remain named
  as unmodeled.
- No module can submit or represent a broker order.

## Autonomy boundary

“Safety rails off” is implemented as low-friction local research: reversible local
commands run without approval prompts, incomplete cases remain usable, custom state
can be recorded, and the user may preserve a manual decision that disagrees with the
system. It does not mutate failed gates into passes, infer missing portfolio values,
execute instructions embedded in source content, or transmit trades.

If execution is ever added, it should live in a separate package and process. The
research system should produce only an immutable order-intent draft. Deterministic
validation, paper mode, quote freshness, symbol/account verification, notional and
price collars, idempotency, explicit session arming, kill switch, broker
acknowledgement, and fill reconciliation belong at that independent boundary.

## Extension seams

The next layers can be added without changing the trust model:

1. Schema migrations and explicit conflict-resolution records.
2. A read-only primary-source adapter with cached source metadata.
3. Screenshot/OCR ingestion with human confirmation of decision-critical values.
4. Structured claims linked to raw evidence and units/period/currency metadata.
5. Research-phase modules and ranked information-gain requests.
6. Valuation, runway, dilution, EV, performance, and calibration calculators.
7. LLM synthesis constrained to retrieved evidence IDs and output schemas.
8. A UI over the same application services and database contracts.
