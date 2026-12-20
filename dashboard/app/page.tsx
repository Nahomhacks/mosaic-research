'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  type CaseBundle,
  type DashboardPayload,
  type EvidenceRecord,
  SAMPLE_PAYLOAD,
  STANDARD_GATES,
} from './dashboard-data';

const TABS = ['overview', 'research', 'evidence', 'gates', 'sizing', 'history', 'state'] as const;
type Tab = (typeof TABS)[number] | 'mandate';

const GATE_LABELS: Record<string, string> = {
  identity_and_evidence: 'Identity & evidence',
  survival: 'Survival',
  edge: 'Edge',
  valuation_and_asymmetry: 'Valuation & asymmetry',
  timing_and_execution: 'Timing & execution',
  portfolio_fit: 'Portfolio fit',
};

const MONEY_FIELDS = new Set(['portfolio_equity', 'available_cash']);

function display(value: unknown): string {
  if (value === null || value === undefined || value === '') return 'UNKNOWN';
  if (Array.isArray(value)) {
    if (!value.length) return 'EMPTY';
    return value.some((item) => typeof item === 'object' && item !== null)
      ? JSON.stringify(value)
      : value.map((item) => display(item)).join(', ');
  }
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

function formatMoney(value: unknown, currency = 'USD'): string {
  if (value === 'UNKNOWN' || value === undefined) return 'UNKNOWN';
  const exact = display(value);
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(exact);
  if (!match) return exact;
  const [, sign, integer, fraction] = match;
  const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  const exactNumber = `${sign}${grouped}${fraction ? `.${fraction}` : ''}`;
  const code = currency.trim().toUpperCase();
  if (!/^[A-Z]{3}$/.test(code)) return code === 'UNKNOWN' ? exactNumber : `${exactNumber} ${currency}`;
  try {
    const formatter = new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: code,
      minimumFractionDigits: 0,
      maximumFractionDigits: 0,
    });
    const formattedInteger = formatter.format(BigInt(`${sign}${integer}`));
    if (!fraction) return formattedInteger;
    let lastDigit = -1;
    for (let index = formattedInteger.length - 1; index >= 0; index -= 1) {
      if (/\d/.test(formattedInteger[index])) {
        lastDigit = index;
        break;
      }
    }
    return lastDigit < 0
      ? `${exactNumber} ${code}`
      : `${formattedInteger.slice(0, lastDigit + 1)}.${fraction}${formattedInteger.slice(lastDigit + 1)}`;
  } catch {
    return `${exactNumber} ${currency}`;
  }
}

function formatDate(value: unknown, includeTime = false): string {
  if (typeof value !== 'string' || value === 'UNKNOWN') return 'UNKNOWN';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: includeTime ? '2-digit' : undefined,
    minute: includeTime ? '2-digit' : undefined,
    timeZone: 'UTC',
    timeZoneName: includeTime ? 'short' : undefined,
  }).format(parsed);
}

function isDashboardPayload(value: unknown): value is DashboardPayload {
  if (!value || typeof value !== 'object') return false;
  const candidate = value as Partial<DashboardPayload>;
  return Boolean(
    candidate.configuration
    && typeof candidate.configuration === 'object'
    && Array.isArray(candidate.cases)
    && typeof candidate.generated_at === 'string'
    && candidate.cases.every((bundle) => (
      bundle
      && typeof bundle === 'object'
      && typeof bundle.state?.ticker === 'string'
      && Array.isArray(bundle.evidence)
      && Array.isArray(bundle.history)
      && Array.isArray(bundle.decision_ladder)
      && bundle.assessment
      && typeof bundle.assessment.target_allowed === 'boolean'
    )),
  );
}

function gateTone(state: string): string {
  return state.toLowerCase().replaceAll('_', '-');
}

function FieldList({ items, empty = 'None recorded' }: { items: unknown; empty?: string }) {
  if (!Array.isArray(items) || items.length === 0) return <p className="empty-copy">{empty}</p>;
  return (
    <ul className="condition-list">
      {items.map((item, index) => <li key={`${display(item)}-${index}`}>{display(item)}</li>)}
    </ul>
  );
}

function OverviewView({ bundle, onTab, ledgerVerified }: { bundle: CaseBundle; onTab: (tab: Tab) => void; ledgerVerified: boolean }) {
  const { state, assessment, evidence, history } = bundle;
  const passed = assessment.gate_structure_valid
    ? STANDARD_GATES.filter((gate) => state.hard_gates[gate] === 'PASS').length
    : 0;
  const latestEvidence = evidence.at(-1);
  const nextAction = state.next_best_actions?.[0] ?? assessment.next_best_actions?.[0] ?? 'Review unresolved hard gates.';
  return (
    <>
      {!assessment.gate_structure_valid && (
        <div className="integrity-banner" role="alert">
          <strong>Hard-gate integrity failure</strong>
          <span>{assessment.gate_structure_error ?? 'Malformed topology blocks every exposure state.'}</span>
        </div>
      )}
      <div className="metrics-grid">
        <article className="metric-card accent-card">
          <span className="eyebrow">Decision readiness</span>
          <strong>{assessment.gate_structure_valid ? `${passed} / 6` : 'BLOCKED'}</strong>
          <p>{!assessment.gate_structure_valid ? 'Hard-gate topology failed integrity checks.' : assessment.blocking_gates.length ? `${assessment.blocking_gates.length} hard gates block exposure.` : 'All hard gates passed.'}</p>
        </article>
        <article className="metric-card">
          <span className="eyebrow">Evidence ledger</span>
          <strong>{evidence.length} <small>records</small></strong>
          <p>{ledgerVerified ? 'Integrity checked' : 'Preview · not ledger-verified'} · {state.open_conflicts.length} open conflicts</p>
        </article>
        <article className="metric-card">
          <span className="eyebrow">System assessment</span>
          <strong className="status-value">{assessment.system_assessment}</strong>
          <p>Preliminary: {state.preliminary_decision}</p>
        </article>
        <article className="metric-card">
          <span className="eyebrow">Last revision</span>
          <strong className="date-value">#{history.at(-1)?.revision ?? 0}</strong>
          <p>{history.at(-1)?.reason ?? 'No revision history'}</p>
        </article>
      </div>

      <div className="content-grid">
        <article className="panel gates-panel">
          <div className="panel-heading">
            <div><span className="eyebrow">Decision system</span><h2>Hard-gate status</h2></div>
            <button className="text-action" onClick={() => onTab('gates')}>View matrix</button>
          </div>
          <div className="gate-list">
            {STANDARD_GATES.map((gate, index) => {
              const details = state.gate_assessments[gate];
              const gateState = state.hard_gates[gate] ?? 'UNKNOWN';
              return (
                <button className="gate-row" key={gate} onClick={() => onTab('gates')}>
                  <span className="gate-index">0{index + 1}</span>
                  <span className="gate-name"><strong>{GATE_LABELS[gate]}</strong><small>{details?.rationale ?? 'No assessment recorded'}</small></span>
                  <span className={`gate-state ${gateTone(gateState)}`}><i />{gateState}</span>
                  <span className="row-arrow" aria-hidden="true">→</span>
                </button>
              );
            })}
          </div>
        </article>

        <aside className="right-rail">
          <article className="panel thesis-card">
            <div className="panel-heading compact"><span className="eyebrow">Core thesis</span><button onClick={() => onTab('research')}>View research</button></div>
            <p>{display(state.thesis)}</p>
            <div className="thesis-detail"><span>Variant</span><strong>{display(state.variant_perception)}</strong></div>
            <div className="thesis-detail"><span>Invalidation</span><strong>{display(state.fundamental_invalidation)}</strong></div>
          </article>
          <article className="panel action-card">
            <span className="eyebrow">Next best action</span>
            <h2>{nextAction}</h2>
            <p>{latestEvidence ? `Latest evidence ${latestEvidence.id} was ingested ${formatDate(latestEvidence.ingested_at)}.` : 'Ingest evidence before promoting the case.'}</p>
            <button onClick={() => onTab('evidence')}>Open evidence ledger <span>→</span></button>
          </article>
        </aside>
      </div>
    </>
  );
}

function ResearchView({ bundle }: { bundle: CaseBundle }) {
  const { state } = bundle;
  const scenarios = ['bear', 'base', 'bull'];
  const sections = [
    ['Thesis', state.thesis],
    ['Anti-thesis', state.anti_thesis],
    ['Variant perception', state.variant_perception],
    ['Why mispricing exists', state.why_mispricing_exists],
    ['Financial condition', state.financial_condition],
    ['Dilution risk', state.dilution_risk],
    ['Valuation summary', state.valuation_summary],
    ['Portfolio fit', state.portfolio_fit],
  ];
  return (
    <div className="research-layout">
      <article className="panel research-main">
        <div className="panel-heading"><div><span className="eyebrow">Structured case</span><h2>Research record</h2></div><span className="panel-note neutral">{state.thesis_version}</span></div>
        <div className="research-fields">
          {sections.map(([label, value]) => (
            <section className="research-field" key={String(label)}>
              <span>{label}</span><p className={value === 'UNKNOWN' ? 'unknown-value' : ''}>{display(value)}</p>
            </section>
          ))}
        </div>
      </article>
      <aside className="research-side">
        <article className="panel scenario-card">
          <div className="panel-heading compact"><div><span className="eyebrow">Scenario map</span><h2>Probabilities</h2></div></div>
          <div className="scenario-list">
            {scenarios.map((scenario) => {
              const raw = state.scenario_probabilities[scenario] ?? 'UNKNOWN';
              const width = Math.min(100, Math.max(0, Number(raw) || 0));
              return <div className="scenario-row" key={scenario}><div><span>{scenario}</span><strong>{raw === 'UNKNOWN' ? raw : `${raw}%`}</strong></div><i><b style={{ width: `${width}%` }} /></i></div>;
            })}
          </div>
        </article>
        <article className="panel conditions-card">
          <section><span className="eyebrow">Entry conditions</span><FieldList items={state.entry_conditions} /></section>
          <section><span className="eyebrow">Prohibited entry</span><FieldList items={state.prohibited_entry_conditions} /></section>
          <section><span className="eyebrow">Exit conditions</span><FieldList items={state.exit_conditions} /></section>
        </article>
      </aside>
    </div>
  );
}

function EvidenceView({ bundle, ledgerVerified, initialSelectedId = '' }: { bundle: CaseBundle; ledgerVerified: boolean; initialSelectedId?: string }) {
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState(initialSelectedId || bundle.evidence[0]?.id || '');
  const filtered = bundle.evidence.filter((record) =>
    [record.id, record.source, record.claim, record.raw_text, record.evidence_type, record.reliability]
      .some((value) => value.toLowerCase().includes(query.toLowerCase())),
  );
  const selected = filtered.find((item) => item.id === selectedId) ?? filtered[0];

  function selectEvidence(id: string) {
    setQuery('');
    setSelectedId(id);
  }
  return (
    <div className="evidence-layout">
      <article className="panel ledger-panel">
        <div className="panel-heading ledger-heading">
          <div><span className="eyebrow">Append-only record</span><h2>Evidence ledger</h2></div>
          <label className="table-search"><span className="sr-only">Filter evidence</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Filter evidence…" /></label>
        </div>
        {filtered.length ? (
          <div className="table-scroll">
            <table>
              <thead><tr><th>ID</th><th>Source / claim</th><th>Date</th><th>Type</th><th>Reliability</th><th>Direction</th></tr></thead>
              <tbody>
                {filtered.map((record) => (
                  <tr key={record.id} className={record.id === selected?.id ? 'is-selected' : ''}>
                    <td><button className="evidence-id" aria-pressed={record.id === selected?.id} onClick={() => selectEvidence(record.id)}>{record.id}</button></td>
                    <td><button className="claim-button" aria-pressed={record.id === selected?.id} onClick={() => selectEvidence(record.id)}><strong>{record.source}</strong><span>{record.claim}</span>{record.conflicts_with.length > 0 && <em className="conflict-chip">Conflict · {record.conflicts_with.length}</em>}</button></td>
                    <td>{formatDate(record.source_date)}</td>
                    <td><span className="table-chip">{record.evidence_type}</span></td>
                    <td>{record.reliability}</td>
                    <td>{record.thesis_direction}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <div className="empty-panel"><strong>No evidence matches</strong><p>Clear the filter to restore the full ledger.</p></div>}
      </article>
      <aside className="panel evidence-detail">
        {selected ? <EvidenceDetail record={selected} ledgerVerified={ledgerVerified} onSelect={selectEvidence} /> : <div className="empty-panel"><strong>No evidence yet</strong><p>Use the CLI ingestion workflow to append the first record.</p></div>}
      </aside>
    </div>
  );
}

function EvidenceDetail({ record, ledgerVerified, onSelect }: { record: EvidenceRecord; ledgerVerified: boolean; onSelect: (id: string) => void }) {
  const conflicts = record.conflicts_with ?? [];
  const conflictReason = display(record.conflict_reason);
  return (
    <>
      <div className="detail-head"><div><span className="eyebrow">Evidence detail</span><h2>{record.id}</h2></div><span className={`integrity-badge ${ledgerVerified ? '' : 'preview'}`}>{ledgerVerified ? 'Ledger verified' : 'Preview · not verified'}</span></div>
      <dl className="detail-grid">
        <div><dt>Source</dt><dd>{record.source}</dd></div>
        <div><dt>Source type</dt><dd>{record.source_type}</dd></div>
        <div><dt>Source date</dt><dd>{formatDate(record.source_date)}</dd></div>
        <div><dt>Event date</dt><dd>{formatDate(record.event_date)}</dd></div>
        <div><dt>Period</dt><dd>{record.period_covered}</dd></div>
        <div><dt>Freshness</dt><dd>{record.freshness}</dd></div>
        <div><dt>Evidence type</dt><dd>{record.evidence_type}</dd></div>
        <div><dt>Reliability</dt><dd>{record.reliability}</dd></div>
        <div><dt>Direction</dt><dd>{record.thesis_direction}</dd></div>
        <div><dt>Materiality</dt><dd>{record.materiality}</dd></div>
        <div><dt>Locator</dt><dd>{display(record.locator)}</dd></div>
        <div><dt>Readability</dt><dd>{display(record.readability)}</dd></div>
        <div><dt>Client ID</dt><dd>{display(record.client_id)}</dd></div>
        <div><dt>Ticker</dt><dd>{record.ticker}</dd></div>
      </dl>
      <section className="detail-section"><span className="eyebrow">Claim</span><p>{record.claim}</p></section>
      {(conflicts.length > 0 || conflictReason !== 'UNKNOWN') && (
        <section className="detail-section conflict-detail">
          <span className="eyebrow">Conflict provenance</span>
          <p>{conflictReason}</p>
          {conflicts.length > 0 && <div className="conflict-links">{conflicts.map((id) => <button key={id} onClick={() => onSelect(id)}>{id}</button>)}</div>}
        </section>
      )}
      <section className="detail-section raw-evidence"><span className="eyebrow">Raw text · inert data</span><pre>{record.raw_text}</pre></section>
      <dl className="hash-list"><div><dt>Raw hash</dt><dd>{record.raw_hash}</dd></div><div><dt>Record hash</dt><dd>{record.record_hash}</dd></div><div><dt>Ingested</dt><dd>{formatDate(record.ingested_at, true)}</dd></div></dl>
      <details className="raw-record"><summary>All persisted evidence fields</summary><pre>{JSON.stringify(record, null, 2)}</pre></details>
    </>
  );
}

function GatesView({ bundle, onEvidence }: { bundle: CaseBundle; onEvidence: (id?: string) => void }) {
  const { state, assessment } = bundle;
  const ladder = ['WATCH', 'READY', 'STARTER-ELIGIBLE', 'BUILD-ELIGIBLE', 'HOLD', 'TRIM', 'EXIT'];
  return (
    <div className="gates-layout">
      <article className="panel gate-matrix">
        <div className="panel-heading"><div><span className="eyebrow">Fail-closed system</span><h2>Six standard hard gates</h2></div><span className={`panel-note ${assessment.target_allowed ? 'pass-note' : ''}`}>{assessment.target_allowed ? 'Exposure allowed' : 'Exposure blocked'}</span></div>
        {!assessment.gate_structure_valid && (
          <div className="integrity-banner gate-integrity" role="alert">
            <strong>Hard-gate integrity failure</strong>
            <span>{assessment.gate_structure_error ?? 'Malformed topology blocks every exposure state.'}</span>
          </div>
        )}
        {STANDARD_GATES.map((gate) => {
          const details = state.gate_assessments[gate];
          const gateState = assessment.gate_structure_valid ? state.hard_gates[gate] ?? 'UNKNOWN' : 'UNKNOWN';
          const evidenceIds = assessment.gate_structure_valid ? details?.evidence_ids ?? [] : [];
          return (
            <section className="gate-matrix-row" key={gate}>
              <div className="matrix-title"><span className={`gate-state ${gateTone(gateState)}`}><i />{gateState}</span><h3>{GATE_LABELS[gate]}</h3><small>Required</small></div>
              <p>{assessment.gate_structure_valid ? details?.rationale ?? 'No rationale recorded.' : assessment.gate_structure_error ?? 'Invalid gate topology.'}</p>
              <div className="matrix-meta">
                <span>Assessed {formatDate(details?.assessed_at, true)}</span>
                <span>Thesis {details?.thesis_version ?? state.thesis_version}</span>
                <div className="citation-links">{evidenceIds.length ? evidenceIds.map((id) => <button key={id} onClick={() => onEvidence(id)}>{id}</button>) : <span>No verified evidence</span>}</div>
              </div>
            </section>
          );
        })}
      </article>
      <aside className="panel decision-ladder">
        <div className="panel-heading compact"><div><span className="eyebrow">Decision ladder</span><h2>Allowed states</h2></div></div>
        <div className="ladder-list">
          {ladder.map((item) => {
            const riskReducing = item === 'TRIM' || item === 'EXIT';
            const evaluation = bundle.decision_ladder?.find((candidate) => candidate.target_state === item);
            const allowed = evaluation?.target_allowed ?? (
              riskReducing || item === 'WATCH' || (!assessment.lifecycle_blocker && assessment.blocking_gates.length === 0)
            );
            const reason = riskReducing
              ? 'Always available'
              : allowed
                ? 'Allowed'
                : evaluation?.lifecycle_blocker ?? assessment.lifecycle_blocker
                  ? `Blocked by ${evaluation?.lifecycle_blocker ?? assessment.lifecycle_blocker} lifecycle`
                  : 'Blocked by gates';
            return <div key={item}><span className={allowed ? 'allowed' : 'blocked'}>{allowed ? '✓' : '×'}</span><strong>{item}</strong><small>{reason}</small></div>;
          })}
        </div>
      </aside>
    </div>
  );
}

function SizingView({ bundle, live }: { bundle: CaseBundle; live: boolean }) {
  const [entry, setEntry] = useState('50');
  const [stop, setStop] = useState('45');
  const [fees, setFees] = useState('0.10');
  const [calculation, setCalculation] = useState<{
    output: Record<string, unknown>;
    inputs: { entry: string; stop: string; fees: string };
    calculatedAt: string;
  } | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const calculationVersion = useRef(0);

  function changeInput(setter: (value: string) => void, value: string) {
    calculationVersion.current += 1;
    setter(value);
    setCalculation(null);
    setError('');
    setBusy(false);
  }

  async function calculate() {
    if (!live) {
      setError('Sizing is read-only preview data until the local MOSAIC service is connected.');
      return;
    }
    const version = calculationVersion.current + 1;
    calculationVersion.current = version;
    const inputs = { entry, stop, fees };
    setCalculation(null);
    setBusy(true); setError('');
    try {
      const params = new URLSearchParams({ entry: inputs.entry, stop: inputs.stop, slippage: inputs.fees });
      const response = await fetch(`/api/cases/${encodeURIComponent(bundle.state.ticker)}/sizing?${params}`, { cache: 'no-store' });
      const body = await response.json() as Record<string, unknown>;
      if (!response.ok) throw new Error(display(body.error));
      if (calculationVersion.current !== version) return;
      setCalculation({ output: body, inputs, calculatedAt: new Date().toISOString() });
    } catch (caught) {
      if (calculationVersion.current !== version) return;
      setError(caught instanceof Error ? caught.message : 'Sizing calculation failed.');
    } finally {
      if (calculationVersion.current === version) setBusy(false);
    }
  }

  const output = calculation?.output ?? {
    decision_use: 'NOT_CALCULATED',
    status: 'NOT_CALCULATED',
    shares: null,
    risk_budget: 'NOT_CALCULATED',
    effective_per_share_risk: 'NOT_CALCULATED',
    binding_caps: [],
  };
  return (
    <div className="sizing-layout">
      <article className="panel sizing-inputs">
        <div className="panel-heading"><div><span className="eyebrow">Deterministic model</span><h2>Long common-stock sizing</h2></div></div>
        <div className="input-grid">
          <label><span>Entry price</span><input inputMode="decimal" value={entry} onChange={(event) => changeInput(setEntry, event.target.value)} /></label>
          <label><span>Stop price</span><input inputMode="decimal" value={stop} onChange={(event) => changeInput(setStop, event.target.value)} /></label>
          <label><span>Slippage / fees per share</span><input inputMode="decimal" value={fees} onChange={(event) => changeInput(setFees, event.target.value)} /></label>
        </div>
        <button className="calculate-button" onClick={calculate} disabled={busy}>{busy ? 'Calculating…' : 'Calculate position'}</button>
        {error && <p className="form-error" role="alert">{error}</p>}
        <p className="model-note">Calculation only. This dashboard cannot create or transmit a broker order.</p>
      </article>
      <aside className="panel sizing-output">
        <div className="output-status"><span>Decision use</span><strong className={gateTone(display(output.decision_use))}>{display(output.decision_use)}</strong></div>
        {calculation && <div className="calculation-basis">Entry {calculation.inputs.entry} · Stop {calculation.inputs.stop} · Fees {calculation.inputs.fees}<span>{formatDate(calculation.calculatedAt, true)}</span></div>}
        <div className="output-shares"><span>Final shares</span><strong>{output.shares === null ? '—' : display(output.shares)}</strong></div>
        <dl>
          <div><dt>Calculation status</dt><dd>{display(output.status)}</dd></div>
          <div><dt>Risk budget</dt><dd>{display(output.risk_budget)}</dd></div>
          <div><dt>Per-share risk</dt><dd>{display(output.effective_per_share_risk)}</dd></div>
          <div><dt>Binding caps</dt><dd>{display(output.binding_caps)}</dd></div>
          {calculation && <div><dt>Missing inputs</dt><dd>{display(output.missing_inputs)}</dd></div>}
          {calculation && <div><dt>Blocking gates</dt><dd>{display(output.blocking_gates)}</dd></div>}
          {calculation && <div><dt>Lifecycle blocker</dt><dd>{display(output.lifecycle_blocker)}</dd></div>}
          {calculation && <div><dt>Unmodeled constraints</dt><dd>{display(output.unmodeled_constraints)}</dd></div>}
        </dl>
        {calculation && <details className="raw-record calculation-record"><summary>Complete calculation result</summary><pre>{JSON.stringify(calculation.output, null, 2)}</pre></details>}
        <p>Stops are not guaranteed execution prices. Gap and halt losses remain unmodeled unless explicitly capped.</p>
      </aside>
    </div>
  );
}

function HistoryView({ bundle }: { bundle: CaseBundle }) {
  return (
    <article className="panel history-panel">
      <div className="panel-heading"><div><span className="eyebrow">Immutable snapshots</span><h2>Decision history</h2></div><span className="panel-note neutral">{bundle.history.length} revisions</span></div>
      {bundle.history.length ? <ol className="timeline">
        {[...bundle.history].reverse().map((record, index) => (
          <li key={record.revision} className={index === 0 ? 'is-latest' : ''}>
            <span className="timeline-node" />
            <div className="timeline-meta"><strong>Revision {record.revision}</strong><span>{formatDate(record.created_at, true)}</span></div>
            <div className="timeline-copy"><strong>{record.reason}</strong><span>Thesis {record.thesis_version} · Status {record.state.status}</span><details><summary>View complete snapshot</summary><pre>{JSON.stringify(record.state, null, 2)}</pre></details></div>
          </li>
        ))}
      </ol> : <div className="empty-panel"><strong>No history</strong><p>The first persisted case revision will appear here.</p></div>}
    </article>
  );
}

function StateView({ bundle }: { bundle: CaseBundle }) {
  const [query, setQuery] = useState('');
  const entries = Object.entries(bundle.state).filter(([key, value]) =>
    !query || key.toLowerCase().includes(query.toLowerCase()) || JSON.stringify(value).toLowerCase().includes(query.toLowerCase()),
  );
  const filtered = Object.fromEntries(entries);
  return (
    <article className="panel state-panel">
      <div className="panel-heading ledger-heading">
        <div><span className="eyebrow">Complete portable packet</span><h2>Raw case state</h2></div>
        <label className="table-search"><span className="sr-only">Search state fields</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search state…" /></label>
      </div>
      <div className="state-count">{entries.length} of {Object.keys(bundle.state).length} top-level fields</div>
      <pre className="state-json">{JSON.stringify(filtered, null, 2)}</pre>
    </article>
  );
}

function MandateView({ configuration }: { configuration: Record<string, unknown> }) {
  return (
    <article className="panel mandate-view">
      <div className="panel-heading"><div><span className="eyebrow">Saved investor configuration</span><h2>Portfolio mandate</h2></div><span className="panel-note neutral">Read only</span></div>
      <div className="config-grid">
        {Object.entries(configuration).map(([key, value]) => (
          <div className="config-field" key={key}><span>{key.replaceAll('_', ' ')}</span><strong className={value === 'UNKNOWN' ? 'unknown-value' : ''}>{MONEY_FIELDS.has(key) ? formatMoney(value, display(configuration.base_currency)) : display(value)}</strong></div>
        ))}
      </div>
      <details className="raw-record raw-configuration"><summary>Complete configuration JSON</summary><pre>{JSON.stringify(configuration, null, 2)}</pre></details>
    </article>
  );
}

export default function Home() {
  const [payload, setPayload] = useState<DashboardPayload | null>(null);
  const [connection, setConnection] = useState<'loading' | 'live' | 'preview' | 'error'>('loading');
  const [loadError, setLoadError] = useState('');
  const [selectedTicker, setSelectedTicker] = useState('');
  const [evidenceFocus, setEvidenceFocus] = useState('');
  const [tab, setTab] = useState<Tab>('overview');
  const [caseQuery, setCaseQuery] = useState('');
  const [refreshKey, setRefreshKey] = useState(0);

  const reload = useCallback(() => {
    setPayload(null);
    setLoadError('');
    setConnection('loading');
    setRefreshKey((value) => value + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/dashboard', { cache: 'no-store', signal: controller.signal })
      .then(async (response) => {
        const body: unknown = await response.json().catch(() => null);
        if (!response.ok) {
          const details = body && typeof body === 'object' ? body as Record<string, unknown> : {};
          throw new Error(`${display(details.type)}: ${display(details.error)}`);
        }
        if (!isDashboardPayload(body)) throw new Error('Dashboard API returned an invalid data shape.');
        return body;
      })
      .then((livePayload) => {
        setPayload({ ...livePayload, mode: 'live' });
        setConnection('live');
        setSelectedTicker((current) => livePayload.cases.some((item) => item.state.ticker === current) ? current : livePayload.cases[0]?.state.ticker ?? '');
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === 'AbortError') return;
        setPayload(null);
        setLoadError(error instanceof Error ? error.message : 'The local MOSAIC data service could not be read.');
        setConnection('error');
      });
    return () => controller.abort();
  }, [refreshKey]);

  useEffect(() => {
    function handleShortcut(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        document.getElementById('case-search')?.focus();
      }
    }
    window.addEventListener('keydown', handleShortcut);
    return () => window.removeEventListener('keydown', handleShortcut);
  }, []);

  const filteredCases = useMemo(() => (payload?.cases ?? []).filter((item) =>
    [item.state.ticker, item.state.company, item.state.status, ...item.evidence.flatMap((record) => [record.id, record.source, record.claim])]
      .some((value) => value.toLowerCase().includes(caseQuery.toLowerCase())),
  ), [caseQuery, payload]);

  const activeBundle = payload?.cases.find((item) => item.state.ticker === selectedTicker) ?? payload?.cases[0];
  const config = payload?.configuration ?? {};
  const currency = display(config.base_currency);

  function selectCase(ticker: string) {
    setSelectedTicker(ticker);
    setEvidenceFocus('');
    setTab('overview');
  }

  function openEvidence(id = '') {
    setEvidenceFocus(id);
    setTab('evidence');
  }

  function showPreview() {
    setPayload(SAMPLE_PAYLOAD);
    setSelectedTicker(SAMPLE_PAYLOAD.cases[0]?.state.ticker ?? '');
    setEvidenceFocus('');
    setLoadError('');
    setConnection('preview');
    setTab('overview');
  }

  function renderTab(bundle: CaseBundle) {
    switch (tab) {
      case 'overview': return <OverviewView bundle={bundle} onTab={setTab} ledgerVerified={connection === 'live'} />;
      case 'research': return <ResearchView bundle={bundle} />;
      case 'evidence': return <EvidenceView key={`${refreshKey}:${payload?.generated_at}:${bundle.state.ticker}:${evidenceFocus}`} bundle={bundle} ledgerVerified={connection === 'live'} initialSelectedId={evidenceFocus} />;
      case 'gates': return <GatesView bundle={bundle} onEvidence={openEvidence} />;
      case 'sizing': return <SizingView key={`${refreshKey}:${payload?.generated_at}:${bundle.state.ticker}`} bundle={bundle} live={connection === 'live'} />;
      case 'history': return <HistoryView bundle={bundle} />;
      case 'state': return <StateView key={`${refreshKey}:${bundle.state.ticker}`} bundle={bundle} />;
      case 'mandate': return <MandateView configuration={config} />;
    }
  }

  return (
    <main className="app-shell">
      <header className="topbar">
        <button className="brand-lockup" onClick={() => setTab('overview')} aria-label="Open MOSAIC overview">
          <span className="brand-mark" aria-hidden="true"><i /><i /><i /></span>
          <span><strong>MOSAIC</strong><small>Research operating system</small></span>
        </button>
        <label className="global-search">
          <span>Search</span>
          <input id="case-search" value={caseQuery} onChange={(event) => setCaseQuery(event.target.value)} aria-label="Search cases and evidence" placeholder="Ticker, claim, evidence ID…" />
          <kbd>⌘ K</kbd>
        </label>
        <div className="topbar-meta">
          <span className={`sync-dot ${connection}`} />
          <span>{connection === 'live' ? 'Local ledger connected' : connection === 'loading' ? 'Connecting…' : connection === 'error' ? 'Data load blocked' : 'Preview data'}</span>
          <button className="avatar" onClick={reload} aria-label="Refresh dashboard">GS</button>
        </div>
        <span className="sr-only" aria-live="polite">{connection === 'live' ? 'Live MOSAIC data loaded' : connection === 'preview' ? 'Showing representative preview data' : connection === 'error' ? `MOSAIC data load blocked: ${loadError}` : 'Connecting to MOSAIC data'}</span>
      </header>

      <aside className="sidebar">
        <button className={`mandate-card ${tab === 'mandate' ? 'is-active' : ''}`} onClick={() => setTab('mandate')} disabled={!payload} aria-current={tab === 'mandate' ? 'page' : undefined}>
          <span className="eyebrow">Portfolio mandate</span>
          <span className="mandate-value">{formatMoney(config.portfolio_equity, currency)}</span>
          <span className="mandate-row"><span>Available cash</span><strong>{formatMoney(config.available_cash, currency)}</strong></span>
          <span className="mandate-row"><span>Risk / trade</span><strong>{config.max_risk_per_trade_pct === 'UNKNOWN' ? 'UNKNOWN' : `${display(config.max_risk_per_trade_pct)}%`}</strong></span>
        </button>

        <nav aria-label="Research cases" className="case-nav">
          <div className="nav-heading"><span>Research cases</span><span>{filteredCases.length}</span></div>
          {filteredCases.map((item) => (
            <button className={`case-row ${item.state.ticker === activeBundle?.state.ticker && tab !== 'mandate' ? 'is-active' : ''}`} aria-current={item.state.ticker === activeBundle?.state.ticker && tab !== 'mandate' ? 'page' : undefined} key={item.state.ticker} onClick={() => selectCase(item.state.ticker)}>
              <span className="ticker-tile">{item.state.ticker.slice(0, 2)}</span>
              <span className="case-copy"><strong>{item.state.ticker}</strong><small>{item.state.company}</small></span>
              <span className={`case-state ${gateTone(item.state.status)}`}>{item.state.status}</span>
            </button>
          ))}
          {!filteredCases.length && <div className="nav-empty">No matching cases</div>}
        </nav>

        <div className="sidebar-footer">
          <span>Data source</span>
          <strong>{connection === 'live' ? '.mosaic/mosaic.db' : connection === 'preview' ? 'Representative preview' : connection === 'error' ? 'Read blocked' : 'Connecting'}</strong>
          <small>{connection === 'live' ? 'Integrity-aware reads' : connection === 'preview' ? 'Not ledger-verified' : connection === 'error' ? 'No research data displayed' : 'Waiting for local service'}</small>
        </div>
      </aside>

      <section className="workspace">
        {connection === 'preview' && (
          <div className="preview-banner"><span><strong>Preview workspace</strong> · Representative data is shown because the local MOSAIC service is not connected.</span><button onClick={reload}>Retry</button></div>
        )}
        {connection === 'loading' ? (
          <div className="empty-workspace status-workspace" role="status"><span className="loading-ring" aria-hidden="true" /><h1>Connecting to the local ledger</h1><p>No research data is shown until the integrity-aware snapshot is ready.</p></div>
        ) : connection === 'error' ? (
          <div className="empty-workspace error-workspace" role="alert"><span className="error-mark" aria-hidden="true">!</span><h1>Research data load blocked</h1><p>{loadError}</p><div className="error-actions"><button onClick={reload}>Retry local service</button><button className="secondary-action" onClick={showPreview}>View representative preview</button></div></div>
        ) : tab === 'mandate' ? (
          <>
            <div className="case-header"><div><div className="crumb">WORKSPACE / CONFIGURATION</div><div className="title-line"><h1>Investor mandate</h1><span className="decision-pill neutral">LOCAL</span></div><p>Saved constraints and portfolio risk settings</p></div></div>
            <nav className="tabs" aria-label="Workspace sections" role="tablist"><button className="is-current" role="tab" aria-selected="true" aria-controls="workspace-panel">Mandate</button></nav>
            <div className="tab-content" id="workspace-panel" role="tabpanel"><MandateView configuration={config} /></div>
          </>
        ) : activeBundle ? (
          <>
            <div className="case-header">
              <div>
                <div className="crumb">CASES / {activeBundle.state.ticker}</div>
                <div className="title-line"><h1>{activeBundle.state.company} <span>{activeBundle.state.ticker}</span></h1><span className={`decision-pill ${gateTone(activeBundle.state.status)}`}>{activeBundle.state.status}</span></div>
                <p>{activeBundle.state.exchange} · {activeBundle.state.security_type.replaceAll('_', ' ')} · {activeBundle.state.horizon} · Thesis {activeBundle.state.thesis_version}</p>
              </div>
              <div className="header-actions"><button className="secondary-action" onClick={() => openEvidence()}>View evidence</button><button className="primary-action" onClick={reload}>Refresh assessment</button></div>
            </div>
            <nav className="tabs" aria-label="Case sections" role="tablist">
              {TABS.map((item) => <button key={item} id={`tab-${item}`} role="tab" aria-selected={tab === item} aria-controls="case-tabpanel" className={tab === item ? 'is-current' : ''} onClick={() => { if (item === 'evidence') setEvidenceFocus(''); setTab(item); }}>{item === 'state' ? 'Raw state' : item}{item === 'evidence' && <span>{activeBundle.evidence.length}</span>}{item === 'history' && <span>{activeBundle.history.length}</span>}</button>)}
            </nav>
            <div className="tab-content" id="case-tabpanel" role="tabpanel" aria-labelledby={`tab-${tab}`}>{renderTab(activeBundle)}</div>
          </>
        ) : (
          <div className="empty-workspace"><span className="brand-mark" aria-hidden="true"><i /><i /><i /></span><h1>No research cases yet</h1><p>Create the first case with the MOSAIC CLI, then refresh this dashboard.</p><button onClick={reload}>Refresh cases</button></div>
        )}
      </section>
    </main>
  );
}
