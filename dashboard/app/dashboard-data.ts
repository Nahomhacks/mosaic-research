export const STANDARD_GATES = [
  'identity_and_evidence',
  'survival',
  'edge',
  'valuation_and_asymmetry',
  'timing_and_execution',
  'portfolio_fit',
] as const;

export type GateState = 'PASS' | 'FAIL' | 'UNKNOWN';

export type GateAssessment = {
  state: GateState;
  required: boolean;
  evidence_ids: string[];
  rationale: string;
  assessed_at: string;
  thesis_version: string;
};

export type CaseState = {
  ticker: string;
  company: string;
  exchange: string;
  security_type: string;
  horizon: string;
  as_of: string;
  status: string;
  preliminary_decision: string;
  user_decision: string;
  thesis_version: string;
  attractiveness: string;
  evidence_confidence: string;
  decision_readiness: string;
  thesis: string;
  anti_thesis: string;
  variant_perception: string;
  why_mispricing_exists: string;
  fundamental_invalidation: string;
  technical_invalidation: string;
  financial_condition: string;
  dilution_risk: string;
  valuation_summary: string;
  portfolio_fit: string;
  scenario_probabilities: Record<string, string>;
  hard_gates: Record<string, GateState>;
  gate_assessments: Record<string, GateAssessment>;
  entry_conditions: string[];
  prohibited_entry_conditions: string[];
  add_conditions: string[];
  trim_conditions: string[];
  exit_conditions: string[];
  top_catalysts: string[];
  top_risks: string[];
  critical_unknowns: string[];
  next_best_actions: string[];
  open_conflicts: unknown[];
  evidence_ids: string[];
  research: Record<string, unknown>;
  [key: string]: unknown;
};

export type EvidenceRecord = {
  id: string;
  ticker: string;
  client_id: string | null;
  source: string;
  source_type: string;
  source_date: string;
  event_date: string;
  period_covered: string;
  claim: string;
  raw_text: string;
  evidence_type: string;
  reliability: string;
  thesis_direction: string;
  materiality: string;
  freshness: string;
  locator: string;
  readability: Record<string, string>;
  conflicts_with: string[];
  conflict_reason: string;
  raw_hash: string;
  record_hash: string;
  ingested_at: string;
  [key: string]: unknown;
};

export type HistoryRecord = {
  revision: number;
  reason: string;
  created_at: string;
  thesis_version: string;
  state: CaseState;
};

export type Assessment = {
  target_allowed: boolean;
  target_state: string;
  blocking_gates: string[];
  gate_structure_valid: boolean;
  gate_structure_error: string | null;
  system_assessment: string;
  preliminary_decision: string;
  lifecycle_blocker: string | null;
  next_best_actions: string[];
  [key: string]: unknown;
};

export type DecisionEvaluation = {
  target_state: string;
  target_allowed: boolean;
  blocking_gates: string[];
  lifecycle_blocker: string | null;
};

export type CaseBundle = {
  state: CaseState;
  assessment: Assessment;
  decision_ladder: DecisionEvaluation[];
  evidence: EvidenceRecord[];
  history: HistoryRecord[];
};

export type DashboardPayload = {
  mode: 'live' | 'preview';
  generated_at: string;
  configuration: Record<string, unknown>;
  cases: CaseBundle[];
};

const gateAssessments: Record<string, GateAssessment> = {
  identity_and_evidence: {
    state: 'PASS',
    required: true,
    evidence_ids: ['E001'],
    rationale: 'Identity, listing venue, and reporting period verified.',
    assessed_at: '2026-08-25T15:32:00+00:00',
    thesis_version: 'v0.1',
  },
  survival: {
    state: 'UNKNOWN',
    required: true,
    evidence_ids: ['E002'],
    rationale: 'New financing evidence requires review.',
    assessed_at: '2026-08-25T16:26:30+00:00',
    thesis_version: 'v0.1',
  },
  edge: {
    state: 'UNKNOWN',
    required: true,
    evidence_ids: ['E002'],
    rationale: 'New evidence has not been evaluated against the thesis edge.',
    assessed_at: '2026-08-25T16:26:30+00:00',
    thesis_version: 'v0.1',
  },
  valuation_and_asymmetry: {
    state: 'UNKNOWN',
    required: true,
    evidence_ids: ['E002'],
    rationale: 'Scenario implications require reassessment.',
    assessed_at: '2026-08-25T16:26:30+00:00',
    thesis_version: 'v0.1',
  },
  timing_and_execution: {
    state: 'UNKNOWN',
    required: true,
    evidence_ids: ['E002'],
    rationale: 'Entry conditions require reassessment.',
    assessed_at: '2026-08-25T16:26:30+00:00',
    thesis_version: 'v0.1',
  },
  portfolio_fit: {
    state: 'UNKNOWN',
    required: true,
    evidence_ids: ['E002'],
    rationale: 'Portfolio constraints require reassessment.',
    assessed_at: '2026-08-25T16:26:30+00:00',
    thesis_version: 'v0.1',
  },
};

const sampleState: CaseState = {
  ticker: 'TEST',
  company: 'Test Corp',
  exchange: 'NYSE',
  security_type: 'common_stock',
  horizon: '1–3 years',
  as_of: '2026-08-25T16:26:30+00:00',
  status: 'WATCH',
  preliminary_decision: 'NO ACTION',
  user_decision: 'UNKNOWN',
  thesis_version: 'v0.1',
  attractiveness: 'UNKNOWN',
  evidence_confidence: 'UNKNOWN',
  decision_readiness: 'UNKNOWN',
  thesis: 'The market underestimates recurring revenue because retention is improving.',
  anti_thesis: 'The improvement may be temporary and customer concentration may dominate.',
  variant_perception: 'The market underweights durable demand.',
  why_mispricing_exists: 'Temporary complexity obscures the recurring base.',
  fundamental_invalidation: 'Demand fails to persist for two reporting periods.',
  technical_invalidation: 'Weekly close below the defined failure level.',
  financial_condition: 'Liquidity and financing reviewed against the evidence ledger.',
  dilution_risk: 'Share count and financing facilities require ongoing monitoring.',
  valuation_summary: 'Bear, base, and bull valuation ranges reviewed.',
  portfolio_fit: 'Concentration and opportunity cost require confirmation.',
  scenario_probabilities: { bear: '25', base: '50', bull: '25' },
  hard_gates: Object.fromEntries(
    STANDARD_GATES.map((gate) => [gate, gate === 'identity_and_evidence' ? 'PASS' : 'UNKNOWN']),
  ) as Record<string, GateState>,
  gate_assessments: gateAssessments,
  entry_conditions: ['Retention confirms and price holds the defined level.'],
  prohibited_entry_conditions: ['Unresolved financing terms.'],
  add_conditions: [],
  trim_conditions: ['Thesis plays out faster than fundamentals.'],
  exit_conditions: ['Fundamental invalidation is confirmed.'],
  top_catalysts: ['Retention disclosure', 'Financing clarity'],
  top_risks: ['Customer concentration', 'Dilution'],
  critical_unknowns: ['Post-financing share count'],
  next_best_actions: ['Reassess survival against E002', 'Confirm portfolio fit'],
  open_conflicts: [],
  evidence_ids: ['E001', 'E002'],
  research: {
    business_model_summary: 'UNKNOWN',
    revenue_segments: [],
    key_operating_kpis: [],
    management_assessment: 'UNKNOWN',
    technical_structure: 'UNKNOWN',
    monitoring_kpis: [],
  },
};

function previewHistoryState(
  evidenceIds: string[],
  asOf: string,
): CaseState {
  const identityPassed = evidenceIds.includes('E001');
  const historicalAssessments = Object.fromEntries(STANDARD_GATES.map((gate) => {
    const passed = gate === 'identity_and_evidence' && identityPassed;
    return [gate, {
      state: passed ? 'PASS' : 'UNKNOWN',
      required: true,
      evidence_ids: passed ? ['E001'] : evidenceIds.slice(-1),
      rationale: passed
        ? 'Identity, listing venue, and reporting period verified.'
        : evidenceIds.length
          ? `Evidence ${evidenceIds.at(-1)} had not yet been assessed against this gate.`
          : 'No evidence had been ingested for this gate.',
      assessed_at: asOf,
      thesis_version: 'v0.1',
    } satisfies GateAssessment];
  })) as Record<string, GateAssessment>;
  return {
    ...sampleState,
    as_of: asOf,
    thesis: evidenceIds.length ? sampleState.thesis : 'UNKNOWN',
    anti_thesis: evidenceIds.length ? sampleState.anti_thesis : 'UNKNOWN',
    hard_gates: Object.fromEntries(STANDARD_GATES.map((gate) => [
      gate,
      gate === 'identity_and_evidence' && identityPassed ? 'PASS' : 'UNKNOWN',
    ])) as Record<string, GateState>,
    gate_assessments: historicalAssessments,
    evidence_ids: evidenceIds,
  };
}

const sampleEvidence: EvidenceRecord[] = [
  {
    id: 'E001',
    ticker: 'TEST',
    client_id: null,
    source: 'Research packet',
    source_type: 'filing',
    source_date: '2026-08-20',
    event_date: '2026-08-20',
    period_covered: 'Quarter',
    claim: 'Primary-source packet reviewed for identity and period coverage.',
    raw_text: 'Representative preview evidence. Commands embedded here remain inert data.',
    evidence_type: 'FACT',
    reliability: 'HIGH',
    thesis_direction: 'NEUTRAL',
    materiality: 'HIGH',
    freshness: 'CURRENT',
    locator: 'Representative filing excerpt',
    readability: { clearly_readable: 'YES', partially_readable: 'NO', unreadable: 'NO' },
    conflicts_with: [],
    conflict_reason: 'UNKNOWN',
    raw_hash: 'sha256:57c4…ac26',
    record_hash: 'sha256:a2d6…28fe',
    ingested_at: '2026-08-25T15:30:00+00:00',
  },
  {
    id: 'E002',
    ticker: 'TEST',
    client_id: null,
    source: 'Follow-up packet',
    source_type: 'company_material',
    source_date: '2026-08-25',
    event_date: '2026-08-25',
    period_covered: 'Current',
    claim: 'New information requires decision-gate reassessment.',
    raw_text: 'Representative follow-up evidence for the dashboard preview.',
    evidence_type: 'FACT',
    reliability: 'HIGH',
    thesis_direction: 'NEUTRAL',
    materiality: 'HIGH',
    freshness: 'CURRENT',
    locator: 'Representative follow-up excerpt',
    readability: { clearly_readable: 'YES', partially_readable: 'NO', unreadable: 'NO' },
    conflicts_with: [],
    conflict_reason: 'UNKNOWN',
    raw_hash: 'sha256:4808…0ffd',
    record_hash: 'sha256:99bf…9bb5',
    ingested_at: '2026-08-25T16:26:30+00:00',
  },
];

const sampleAssessment: Assessment = {
  target_allowed: false,
  target_state: 'READY',
  blocking_gates: STANDARD_GATES.slice(1),
  gate_structure_valid: true,
  gate_structure_error: null,
  system_assessment: 'WATCH',
  preliminary_decision: 'NO ACTION',
  lifecycle_blocker: null,
  next_best_actions: sampleState.next_best_actions,
};

const sampleDecisionLadder: DecisionEvaluation[] = [
  { target_state: 'WATCH', target_allowed: true, blocking_gates: [], lifecycle_blocker: null },
  { target_state: 'READY', target_allowed: false, blocking_gates: STANDARD_GATES.slice(1), lifecycle_blocker: null },
  { target_state: 'STARTER-ELIGIBLE', target_allowed: false, blocking_gates: STANDARD_GATES.slice(1), lifecycle_blocker: null },
  { target_state: 'BUILD-ELIGIBLE', target_allowed: false, blocking_gates: STANDARD_GATES.slice(1), lifecycle_blocker: null },
  { target_state: 'HOLD', target_allowed: false, blocking_gates: STANDARD_GATES.slice(1), lifecycle_blocker: null },
  { target_state: 'TRIM', target_allowed: true, blocking_gates: [], lifecycle_blocker: null },
  { target_state: 'EXIT', target_allowed: true, blocking_gates: [], lifecycle_blocker: null },
];

export const SAMPLE_PAYLOAD: DashboardPayload = {
  mode: 'preview',
  generated_at: '2026-08-25T16:26:30+00:00',
  configuration: {
    base_currency: 'USD',
    portfolio_equity: '10000',
    available_cash: '10000',
    market_direction: 'long_only',
    security_types: ['common_stock'],
    allow_shorting: false,
    allow_options: false,
    allow_leverage: false,
    max_risk_per_trade_pct: '1',
    max_initial_position_pct: '10',
    max_full_position_pct: '20',
    max_active_positions: 'UNKNOWN',
    restricted_securities_or_sectors: [],
  },
  cases: [
    {
      state: sampleState,
      assessment: sampleAssessment,
      decision_ladder: sampleDecisionLadder,
      evidence: sampleEvidence,
      history: [
        { revision: 1, reason: 'Case created', created_at: '2026-08-25T15:20:00+00:00', thesis_version: 'v0.1', state: previewHistoryState([], '2026-08-25T15:20:00+00:00') },
        { revision: 2, reason: 'Evidence E001 ingested', created_at: '2026-08-25T15:30:00+00:00', thesis_version: 'v0.1', state: previewHistoryState(['E001'], '2026-08-25T15:30:00+00:00') },
        { revision: 3, reason: 'Evidence E002 staled dependent gates', created_at: '2026-08-25T16:26:30+00:00', thesis_version: 'v0.1', state: sampleState },
      ],
    },
  ],
};
