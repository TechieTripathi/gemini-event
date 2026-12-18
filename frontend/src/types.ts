// Mirrors backend/app/schemas.py

export interface CommonMistake {
  mistake: string;
  how_it_looks: string;
  fix: string;
}

export interface PartInfo {
  name: string;
  identifying_features: string;
}

export interface Step {
  id: string;
  title: string;
  instruction: string;
  expected_end_state: string;
  visual_checks: string[];
  common_mistakes: CommonMistake[];
  critical: boolean;
  start_ts: string;
  end_ts: string;
  key_frame_ts: string;
  has_frame: boolean;
}

export interface TokenUsage {
  input: number;
  output: number;
  calls: number;
}

/** Gemini tokens for one coaching session. Output includes thinking tokens. */
export interface TokenSummary {
  coach: { input: number; output: number; total: number; turns: number };
  checker: { input: number; output: number; total: number; calls: number };
  total: number;
}

export interface Procedure {
  id: string;
  title: string;
  station: string;
  tools: string[];
  parts: PartInfo[];
  steps: Step[];
  status: "processing" | "ready" | "error";
  error: string | null;
  source: "video" | "manual";
  video_file: string | null;
  tokens_capture?: TokenUsage | null;
  created_at: number;
  updated_at: number;
}

export type StepStatus = "pending" | "active" | "done" | "done_with_correction" | "skipped";

export interface StepProgress {
  step_id: string;
  title: string;
  critical: boolean;
  status: StepStatus;
  started_at: number | null;
  ended_at: number | null;
  deviation_count: number;
  evidence_frame: string | null;
  completion_reason: string;
}

export interface Deviation {
  id: string;
  step_id: string;
  at: number;
  description: string;
  severity: "low" | "medium" | "high";
  source: "checker" | "coach";
  confidence: number | null;
  suggested_fix: string;
  frame: string | null;
  resolved_at: number | null;
}

export interface SessionEvent {
  at: number;
  type: string;
  step_id: string | null;
  detail: string;
}

export interface Summary {
  total_seconds: number;
  steps_total: number;
  steps_done: number;
  steps_skipped: number;
  first_time_right_pct: number | null;
  mistakes_caught: number;
  mistakes_by_checker: number;
  mistakes_resolved: number;
  step_seconds: Record<string, number>;
  slowest_steps: string[];
  checks: number;
  check_latency_ms_median: number | null;
  tokens?: TokenSummary;
  completed: boolean;
}

export interface Session {
  id: string;
  procedure_id: string;
  procedure_title: string;
  operator: string;
  status: "active" | "finished";
  started_at: number;
  ended_at: number | null;
  current_index: number;
  steps: StepProgress[];
  deviations: Deviation[];
  events: SessionEvent[];
  checks: number;
  summary: Summary;
}

export interface SessionListItem {
  id: string;
  procedure_id: string;
  procedure_title: string;
  operator: string;
  status: "active" | "finished";
  started_at: number;
  summary: Summary;
}

export type VerdictStatus = "in_progress" | "matches_expected" | "deviation" | "unclear";

export interface Verdict {
  status: VerdictStatus;
  confidence: number;
  reason: string;
  suggested_fix: string;
}

export interface CheckResult {
  step_id: string | null;
  stale: boolean;
  verdict: Verdict | null;
  latency_ms?: number;
  alert: Deviation | null;
  alert_message: string | null;
  resolved_message: string | null;
  looks_complete_message: string | null;
  tokens?: TokenSummary;
}

export interface StepResult {
  accepted: boolean;
  reason: string;
  coach_message: string;
  next_step_id: string | null;
  all_done: boolean;
  verdict?: Verdict | null;
  session: Session;
}

export interface LiveToken {
  token: string;
  model: string;
  ws_url: string;
  start_message: string;
  resume_message: string;
}

export interface Health {
  ok: boolean;
  api_key_set: boolean;
  models: { capture: string; checker: string; live: string };
}
