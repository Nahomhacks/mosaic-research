# MOSAIC

MOSAIC is a local-first, auditable equity-research case system. This repository
currently contains the first runnable vertical slice: durable investor settings,
per-ticker case memory, immutable evidence ingestion, explicit conflicts, thesis
version history, hard decision gates, deterministic calculations, and portable
state export.

It runs on Python 3.11 with no third-party runtime dependencies. The default
database is `.mosaic/mosaic.db`, which is local and excluded from Git.

## Quick start

From PowerShell in this repository:

```powershell
$env:PYTHONPATH = (Join-Path (Get-Location) 'src')
python -m mosaic init
python -m mosaic /NEW TEST --company "Test Corp" --exchange NYSE --horizon "1-3 years"
python -m mosaic /QUICK TEST
python -m mosaic /STATE TEST
```

The slash forms implemented in this milestone are `/CONFIG`, `/NEW`, `/QUICK`,
`/INGEST`, `/GATE`, `/UPDATE`, `/STATE`, `/ARCHIVE`, and `/DASHBOARD`. Lowercase
CLI forms work too.

## Open the dashboard

The dashboard is a read-only view over the same integrity-aware SQLite store used by
the CLI. It includes the investor mandate, every case, structured research, the full
evidence ledger, six-gate matrix, sizing calculator, immutable history, and searchable
raw state.

The Python research kernel remains dependency-free. The optional dashboard frontend
uses Node.js 22 or newer:

```powershell
npm --prefix dashboard install
python -m mosaic init
python -m mosaic dashboard
```

The command starts both local services, opens `http://localhost:3000`, and stops them
together with `Ctrl+C`. Use `python -m mosaic dashboard --no-open` when you only want
the URL printed. The data API binds to localhost, accepts GET/HEAD only, disables
caching, and reuses the store's schema, gate, and evidence-integrity checks.

Running the frontend alone offers an explicit, clearly labeled representative
preview. Real portfolio data is deliberately not published: a hosted dashboard cannot read the
private local SQLite file without a separately designed sync, authentication, and
access-control boundary.

## Configure portfolio risk

Omitted values remain `UNKNOWN`. Shorting, options, and leverage default to
disabled.

```powershell
python -m mosaic /CONFIG
python -m mosaic config set `
  --set base_currency=USD `
  --set portfolio_equity=100000 `
  --set available_cash=25000 `
  --set max_risk_per_trade_pct=0.5 `
  --set max_initial_position_pct=5 `
  --set max_full_position_pct=10 `
  --set 'behavioral_weaknesses=chasing breakouts,overtrading'
```

Percent settings use percentage points: `0.5` means 0.5%.

## Ingest evidence

Evidence is append-only through the application API and receives a monotonic ID.
`--client-id` makes retries idempotent; a supplied key cannot be blank. Raw text and
the complete canonical evidence envelope are SHA-256 checked when records are read.
Text that looks like a command is stored as data and never dispatched.

```powershell
python -m mosaic /INGEST TEST `
  --source "2026 Q2 10-Q" `
  --source-type filing `
  --source-date 2026-08-07 `
  --period "Quarter ended 2026-06-30" `
  --claim '[FACT] Reported cash was $125 million.' `
  --type FACT `
  --reliability HIGH `
  --direction NEUTRAL `
  --materiality HIGH `
  --freshness CURRENT `
  --client-id 2026q2-cash
```

Use single quotes in PowerShell when a claim includes `$` amounts so PowerShell
does not expand them as variables.

Inspect the ledger and revision history:

```powershell
python -m mosaic evidence TEST
python -m mosaic history TEST
```

To preserve conflicting evidence without blocking the `TEST` walkthrough below
(open conflicts block `identity_and_evidence` until conflict resolution is added
in a later milestone), try a separate case:

```powershell
python -m mosaic /NEW CONFLICT --company "Conflict Example Corp" --exchange NYSE --horizon "1-3 years"
python -m mosaic /INGEST CONFLICT --source "2026 Q2 10-Q" --claim '[FACT] Reported cash was $125 million.' --type FACT
python -m mosaic /INGEST CONFLICT `
  --source "Secondary database" `
  --claim '[UNVERIFIED] Cash was $119 million for the same period.' `
  --type UNVERIFIED `
  --conflicts-with E001 `
  --conflict-reason "Same period and metric, different values"
```

## Update research state

Updates use explicit dot paths. An established central thesis cannot be replaced
without `--thesis-change`, which increments the thesis version and preserves the
prior snapshot.

```powershell
python -m mosaic /UPDATE TEST `
  --set thesis="The market underestimates recurring revenue because retention is improving." `
  --set anti_thesis="Improvement may be temporary because growth depends on one customer." `
  --set variant_perception="The market underweights improving retention." `
  --set why_mispricing_exists="Customer concentration obscures the recurring base." `
  --set fundamental_invalidation="Retention reverses for two reporting periods." `
  --set financial_condition="Liquidity and financing reviewed against the ledger." `
  --set dilution_risk="Share-count and financing facilities reviewed." `
  --set valuation_summary="Bear, base, and bull valuation ranges reviewed." `
  --set scenario_probabilities.bear=25 `
  --set scenario_probabilities.base=50 `
  --set scenario_probabilities.bull=25 `
  --set technical_invalidation="Weekly close below the defined failure level." `
  --set portfolio_fit="Sector exposure and opportunity cost reviewed." `
  --reason "Supply the minimum decision-gate inputs"

python -m mosaic /UPDATE TEST --% --set "entry_conditions=[\"Retention confirms and price holds the defined level\"]" --reason "Add entry condition"

python -m mosaic gate TEST identity_and_evidence PASS --evidence E001 --rationale "Identity and source periods verified"
python -m mosaic gate TEST survival PASS --evidence E001 --rationale "Liquidity and financing reviewed"
python -m mosaic gate TEST edge PASS --evidence E001 --rationale "Variant view is specific and falsifiable"
python -m mosaic gate TEST valuation_and_asymmetry PASS --evidence E001 --rationale "Scenario downside and upside reviewed"
python -m mosaic gate TEST timing_and_execution PASS --evidence E001 --rationale "Liquidity, event risk, and invalidation reviewed"
python -m mosaic gate TEST portfolio_fit PASS --evidence E001 --rationale "Concentration and opportunity cost reviewed"
python -m mosaic /UPDATE TEST --set status=READY --reason "All required gates passed"
```

`READY`, `STARTER-ELIGIBLE`, `BUILD-ELIGIBLE`, and `HOLD` are rejected while a
required gate is `FAIL` or `UNKNOWN`. `TRIM` and `EXIT` are never blocked by a
failed gate. A user can record a manual disagreement in `user_decision` and
`user_override_reason` without falsifying the system assessment.
Gate summaries cannot be edited through the generic update command; `PASS` requires
at least one integrity-verified evidence ID and a rationale. If new information
changes a required gate to `FAIL` or `UNKNOWN`, stale actionability is downgraded to
`WATCH / NO ACTION`. Missing, optional, mismatched, or malformed standard-gate state
fails closed as six required unknowns for exposure decisions, while `TRIM` and `EXIT`
remain available.

## Deterministic position sizing

The current model supports unlevered long common stock only. Missing portfolio
equity, available cash, risk percentage, initial-position cap, or full-position cap
returns `NOT_CALCULATED`. Available cash, restricted tickers, the active-position
limit, and the lower of the initial/full caps are enforced. A calculated result is
marked `RESEARCH_ONLY` until every required gate passes.

```powershell
python -m mosaic size TEST `
  --entry 50 `
  --stop 45 `
  --slippage-and-fees 0.10 `
  --share-cap liquidity=500
```

The result includes the risk budget, per-share risk, binding caps, and a gap-risk
note. Sector/theme exposure, liquidity participation, event/gap loss, tax, and
monitoring constraints require explicit inputs or named share caps; the output
lists them as unmodeled rather than pretending they were checked. It is a
calculation, not an order or execution claim.

Numeric inputs are bounded to 28 significant digits and evaluated in a high-
precision local Decimal context. Non-finite JSON and binary floating-point state
values are rejected rather than rounded into a portable case packet.

## Test

```powershell
$env:PYTHONPATH = (Join-Path (Get-Location) 'src')
python -m unittest discover -s tests -v
python -m compileall -q src tests
git diff --check
```

## Current boundary

This milestone deliberately does not claim live quotes, filings, continuous
monitoring, alerts, OCR, LLM synthesis, or broker execution. The next slice should
add schema-versioned conflict resolution and one read-only primary-source research
adapter before broadening into the full research pipeline.

See [architecture.md](docs/architecture.md) and
[milestone-1.md](docs/milestone-1.md) for design and acceptance details.
