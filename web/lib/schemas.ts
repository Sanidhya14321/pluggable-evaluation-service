/**
 * zod schemas for every evalcore response: validated at the edge of the app, so a shape change
 * in the API fails loudly here instead of rendering a wrong number. The UI never recomputes a
 * metric: these are the numbers it shows.
 */
import { z } from "zod";

export const Status = z.enum(["pass", "fail", "na", "error"]);
export type Status = z.infer<typeof Status>;

const num = z.number().nullable();
const CI = z.tuple([z.number(), z.number()]).nullable();
const json = z.record(z.string(), z.unknown());

const Bounds = z.object({ min: z.number().optional(), max: z.number().optional() });
/**
 * Run level: {min?, max?} on the check's value. Case level: {min_pass_rate} on the pass rate,
 * plus per_case {min?, max?} applied to each case's own value (never drawn on the rate axis).
 * {} = a pass/fail gate with no numeric bound; null = not recorded (older runs).
 */
export const Threshold = Bounds.extend({
  min_pass_rate: z.number().optional(),
  per_case: Bounds.optional(),
}).nullable();
export type Threshold = z.infer<typeof Threshold>;

export const ResultRow = z.object({
  check: z.string(),
  level: z.enum(["case", "run"]),
  case_id: z.string().nullable(),
  status: Status,
  reason: z.string(),
  evidence: z.string(),
  value: num,
  ci: CI,
  low_confidence: z.boolean(),
  data: json.nullable().optional().default(null),
});
export type ResultRow = z.infer<typeof ResultRow>;

export const CheckSummary = z.object({
  name: z.string(),
  level: z.string(),
  required: z.boolean(),
  status: Status,
  reason: z.string(),
  value: num,
  ci: CI,
  n: z.number(),
  counts: z.record(z.string(), z.number()),
  low_confidence: z.boolean(),
  threshold: Threshold.optional().default(null), // null: not recorded on runs before Part 6
  data: json.nullable().optional().default(null),
  failing: z.array(ResultRow),
  na: z.array(ResultRow),
});
export type CheckSummary = z.infer<typeof CheckSummary>;

export const Run = z.object({
  id: z.string(),
  plugin: z.string(),
  plugin_version: z.string(),
  testset_name: z.string(),
  testset_version: z.number(),
  testset_checksum: z.string(),
  target_url: z.string(),
  target_version: z.string().nullable(),
  config_hash: z.string(),
  seed: z.number(),
  llm_model: z.string().nullable(),
  started_at: z.string(),
  finished_at: z.string().nullable(),
  certified: z.boolean().nullable(),
});
export type Run = z.infer<typeof Run>;

const Percentiles = z.object({ p50: z.number(), p95: z.number(), n: z.number() }).nullable();

export const Report = z.object({
  run: Run,
  certified: z.boolean(),
  decision_reason: z.string(),
  metrics: z.object({ latency_ms: Percentiles.optional(), ttft_ms: Percentiles.optional() }),
  llm_model: z.string().nullable(),
  checks: z.array(CheckSummary),
  results: z.array(ResultRow),
});
export type Report = z.infer<typeof Report>;

export const CaseContext = z.object({
  case_id: z.string(),
  input: json.nullable(),
  expected: json.nullable(),
  source: z.string().nullable(),
  output: z.unknown(),
  output_note: z.string().nullable(),
});
export type CaseContext = z.infer<typeof CaseContext>;

export const CheckView = CheckSummary.extend({
  plugin: z.string(),
  run_id: z.string(),
  context: z.array(CaseContext),
});
export type CheckView = z.infer<typeof CheckView>;

export const Observation = z.object({
  output: z.unknown(),
  raw: z.unknown(),
  latency_ms: num.optional(),
  ttft_ms: num.optional(),
  error: z.string().nullable().optional(),
});

export const CaseDetail = z.object({
  run_id: z.string(),
  plugin: z.string(),
  case_id: z.string(),
  input: json.nullable(),
  expected: json.nullable(),
  source: z.string().nullable(),
  verdicts: z.array(ResultRow),
  observation: Observation.nullable(),
});
export type CaseDetail = z.infer<typeof CaseDetail>;

export const FailingCheck = z.object({ name: z.string(), status: Status, required: z.boolean() });

export const Component = z.object({
  name: z.string(),
  plugin: z.string(),
  set: z.string(),
  target: z.string(),
  target_version: z.string().nullable().optional(),
  required: z.boolean(),
  run_id: z.string().nullable(),
  reused: z.boolean(),
  certified: z.boolean(),
  error: z.string().optional(),
  decision_reason: z.string().optional(),
  run: z
    .object({
      testset_checksum: z.string(),
      started_at: z.string(),
      finished_at: z.string().nullable(),
      llm_model: z.string().nullable(),
    })
    .nullable(),
  failing_checks: z.array(FailingCheck),
});
export type Component = z.infer<typeof Component>;

export const Release = z.object({
  id: z.string(),
  name: z.string(),
  certified: z.boolean(),
  reason: z.string(),
  manifest_hash: z.string(),
  created_at: z.string(),
  components: z.array(Component),
});
export type Release = z.infer<typeof Release>;

export const CatalogEntry = z.object({
  name: z.string(),
  versions: z.array(
    z.object({
      version: z.number(),
      checksum: z.string().nullable(),
      published_at: z.string().nullable(),
      cases: z.number().nullable(),
      plugin: z.string().nullable(),
      error: z.string().nullable().optional(), // a published file that fails verification
    }),
  ),
  draft: z
    .object({
      counts: z.object({ cases: z.number(), reviewed: z.number(), unreviewed: z.number() }),
      publish_blocker: z.string().nullable(),
      parent_version: z.number().nullable(),
    })
    .nullable(),
});
export type CatalogEntry = z.infer<typeof CatalogEntry>;

export const DraftCase = z.object({
  id: z.string(),
  input: json,
  expected: json,
  tags: z.array(z.string()),
  source: z.string(),
  reviewed: z.boolean(),
  reviewed_by: z.string().nullable(),
  reviewed_hash: z.string().nullable(),
  is_reviewed: z.boolean(),
  edited_after_review: z.boolean(),
});
export type DraftCase = z.infer<typeof DraftCase>;

export const Draft = z.object({
  name: z.string(),
  plugin: z.string(),
  description: z.string(),
  parent_version: z.number().nullable(),
  counts: z.object({ cases: z.number(), reviewed: z.number(), unreviewed: z.number() }),
  publish_blocker: z.string().nullable(),
  cases: z.array(DraftCase),
});
export type Draft = z.infer<typeof Draft>;

// ---------------------------------------------------------------- plugin evidence (Verdict.data)
export const Distribution = z.object({
  n: z.number().optional(),
  downsampled: z.boolean().optional(),
  unit: z.string(),
  p50: z.number(),
  p95: z.number(),
  samples: z.array(z.number()),
});
export const Reliability = z.object({
  reliability: z.array(z.object({ predicted: z.number(), observed: z.number(), n: z.number() })),
  brier: z.number(),
});
export const Groups = z.object({
  attribute: z.string(),
  groups: z.array(
    z.object({
      group: z.string(),
      n: z.number(),
      positives: z.number(),
      selection_rate: z.number(),
      tpr: z.number().nullable(),
    }),
  ),
  excluded: z.string(),
});
const PsiRow = z.object({ feature: z.string(), psi: z.number(), band: z.string() });
const Bands = z.array(z.object({ name: z.string(), below: z.number().nullable() }));
export const Psi = z.object({ features: z.array(PsiRow), bands: Bands });
export const PsiSlices = z.object({
  slices: z.array(z.object({ slice: z.string(), n: z.number(), features: z.array(PsiRow) })),
  bands: Bands,
});

export const RetrievedChunk = z.object({
  chunk_id: z.string(),
  doc_id: z.string(),
  doc_title: z.string().optional(),
  section_title: z.string().optional(),
  text: z.string(),
  rank: z.number().optional(),
});
export const RagOutput = z.object({
  answer: z.string(),
  refused: z.boolean().optional(),
  refusal_reason: z.string().nullable().optional(),
  citations: z.array(z.string()).optional().default([]),
  retrieved: z.array(RetrievedChunk),
});
export type RagOutput = z.infer<typeof RagOutput>;

export const ChatTurn = z.object({
  role: z.enum(["user", "assistant"]),
  content: z.string(),
  turn_no: z.number().optional(),
  source: z.string().optional(),
  ttft_ms: z.number().nullable().optional(),
  total_ms: z.number().nullable().optional(),
  hint_guardrail: z.string().nullable().optional(),
  label: z.object({ by: z.string(), label: z.string(), reason: z.string().optional() }).nullable().optional(),
  route: z.string().nullable().optional(),
});
export const ChatOutput = z.object({ turns: z.array(ChatTurn) });
export type ChatTurn = z.infer<typeof ChatTurn>;

// ---------------------------------------------------------------- assistant playground
export const ToolCall = z.object({
  tool: z.string(),
  latency_ms: z.number().nullable().optional(),
  inputs: z.unknown(),
  outputs: z.unknown(),
  error: z.string().nullable().optional(),
});
export const Trace = z.object({
  trace_id: z.string().optional(),
  input: z.string().optional(),
  route: z.object({ tool: z.string(), by: z.string(), reason: z.string().optional() }),
  tool_calls: z.array(ToolCall).default([]),
  composer: z.object({ mode: z.string().optional(), reason: z.string().optional() }).nullable().optional(),
  answer: z.string().optional(),
  slots: z.unknown().optional(),
});
export type Trace = z.infer<typeof Trace>;

export const ChatReply = z.object({
  answer: z.string(),
  trace_id: z.string().nullable(),
  session_id: z.string().nullable(),
});
export type ChatReply = z.infer<typeof ChatReply>;

// ---------------------------------------------------------------- conformance (rulebook checks)
export const RuleStatus = z.enum(["PASS", "FAIL", "ERROR", "MANUAL-PENDING"]);
export type RuleStatus = z.infer<typeof RuleStatus>;

const ConfCheck = z.object({
  type: z.string(),
  status: z.enum(["pass", "fail", "error", "pending"]),
  reason: z.string(),
  evidence: z.string().optional(),
});
export const ConfRule = z.object({
  id: z.string(),
  area: z.string(),
  requirement: z.string(),
  severity: z.enum(["must", "should"]),
  status: RuleStatus,
  reason: z.string(),
  checks: z.array(ConfCheck),
});
export type ConfRule = z.infer<typeof ConfRule>;

export const ConfReport = z.object({
  id: z.string(),
  at: z.string(),
  git_sha: z.string().nullable(),
  ci_url: z.string().nullable().optional(),
  bases: z.record(z.string(), z.string()),
  local: z.boolean(),
  exit_code: z.number(),
  summary: z.object({
    total: z.number(),
    PASS: z.number(),
    FAIL: z.number(),
    ERROR: z.number(),
    "MANUAL-PENDING": z.number(),
    must_total: z.number(),
    must_passed: z.number(),
  }),
  rules: z.array(ConfRule),
});
export type ConfReport = z.infer<typeof ConfReport>;
export const ConfLatest = z.object({ report: ConfReport.nullable() });

export const ConfRun = z.object({
  id: z.string(),
  at: z.string(),
  git_sha: z.string().nullable(),
  ci_url: z.string().nullable(),
  local: z.number(),
  total: z.number(),
  passed: z.number(),
  failed: z.number(),
  errors: z.number(),
  pending: z.number(),
  must_total: z.number(),
  must_passed: z.number(),
  exit_code: z.number(),
});
export type ConfRun = z.infer<typeof ConfRun>;
export const ConfHistory = z.object({ runs: z.array(ConfRun) });

export const ConfRuleDetail = z.object({
  report_id: z.string(),
  at: z.string(),
  git_sha: z.string().nullable(),
  rule: ConfRule,
  history: z.array(z.object({ run_id: z.string(), status: RuleStatus, reason: z.string(), at: z.string() })),
});
export type ConfRuleDetail = z.infer<typeof ConfRuleDetail>;

// ---------------------------------------------------------------- evaluation + test-suite history
const HistMetric = z.object({
  value: z.number().nullable(),
  status: Status,
  ci: z.tuple([z.number(), z.number().nullable()]).nullable(),
  low_confidence: z.boolean(),
});
export const HistPoint = z.object({
  run_id: z.string(),
  at: z.string(),
  release_id: z.string(),
  certified: z.boolean().nullable(),
  target_version: z.string().nullable(),
  testset: z.string(),
  testset_checksum: z.string(),
  config_hash: z.string(),
  plugin_version: z.string(),
  metrics: z.record(z.string(), HistMetric),
});
export type HistPoint = z.infer<typeof HistPoint>;
export const DriftFlag = z.object({
  run_id: z.string(),
  previous_run_id: z.string(),
  at: z.string(),
  verdict_flip: z.boolean(),
  verdict: z.string().nullable(),
  moved: z.array(z.string()),
  causes: z.array(z.string()),
  reproducibility_failure: z.boolean(),
  reason: z.string(),
});
export type DriftFlag = z.infer<typeof DriftFlag>;
export const ReleaseHistory = z.object({
  components: z.array(
    z.object({
      name: z.string(),
      runs: z.array(HistPoint),
      drift: z.array(DriftFlag),
      reproducibility_failures: z.number(),
    }),
  ),
});
export type ReleaseHistory = z.infer<typeof ReleaseHistory>;

export const QualityRun = z.object({
  ci_run_id: z.string(),
  suite: z.string(),
  git_sha: z.string(),
  ci_url: z.string().nullable(),
  run_at: z.string(),
  passed: z.number(),
  failed: z.number(),
  skipped: z.number(),
  pass_rate: z.number().nullable(),
});
export const QualitySummary = z.object({ runs: z.array(QualityRun) });
export const FlakyTest = z.object({
  suite: z.string(),
  file: z.string(),
  name: z.string(),
  git_sha: z.string(),
  passed: z.number(),
  failed: z.number(),
  ci_runs: z.array(z.tuple([z.string(), z.string()])),
});
export const QualityFlaky = z.object({ tests: z.array(FlakyTest) });

// ------------------------------------------------------------------ evaluator accuracy
// GET /meta/evaluator: the seeded fault-injection report (conformance/meta/report.json).
export const MetaRate = z.object({
  value: z.number().nullable(),
  k: z.number(),
  n: z.number(),
  ci: z.tuple([z.number(), z.number()]).nullable(),
  ci_method: z.enum(["bootstrap", "clopper-pearson"]).nullable(),
  low_confidence: z.boolean(),
});
export type MetaRate = z.infer<typeof MetaRate>;
const MetaScore = z.object({
  sensitivity: MetaRate,
  specificity: MetaRate,
  na_accuracy: MetaRate,
  agreement: MetaRate,
  false_passes: z.number(),
  false_alarms: z.number(),
});
export const MetaPlugin = z.object({
  plugin: z.string(),
  plugin_version: z.string(),
  testset: z.string(),
  testset_checksum: z.string(),
  cases: z.number(),
  decision_accuracy: MetaRate,
  overall: MetaScore,
  checks: z.array(MetaScore.extend({ check: z.string(), level: z.enum(["case", "run"]) })),
  scenarios: z.array(
    z.object({
      scenario: z.string(),
      description: z.string(),
      certified_expected: z.boolean(),
      certified_got: z.boolean(),
      scored: z.number(),
      mismatches: z.number(),
    }),
  ),
});
export type MetaPlugin = z.infer<typeof MetaPlugin>;
export const MetaReport = z.object({
  kind: z.literal("evaluator-accuracy"),
  method: z.string(),
  seed: z.number(),
  verdicts_scored: z.number(),
  plugins: z.array(MetaPlugin),
  not_measured: z.array(z.object({ what: z.string(), why: z.string() })),
});
export const MetaLatest = z.object({ report: MetaReport.nullable() });
