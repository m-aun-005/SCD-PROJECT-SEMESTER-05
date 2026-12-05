export const dimensions = {
  demand_pain: 'Demand & pain',
  competition: 'Competition',
  differentiation: 'Differentiation',
  feasibility: 'Feasibility',
  risk: 'Risk',
  learning: 'Learning',
}

export type Dimension = keyof typeof dimensions
export type Score = {
  dimension: Dimension
  score: number
  confidence: number
  evidence_ids: string[]
  reason: string
}
export type WhatIf = {
  dimension: Dimension
  delta: number
  change: string
  new_score: number
  new_verdict: string
  new_stability: string
}
export type Verdict = {
  idea_id: string
  version: number
  run_id: string
  verdict: string
  stability: string
  score: number
  confidence: number
  gates: Record<'evidence' | 'feasibility' | 'risk' | 'duplicate', string> & { reasons: string[] }
  weights: Record<string, number>
  thresholds: Record<string, number>
  scores: Score[]
  weakest_dimension: Dimension | null
  what_would_make_go: WhatIf[]
  sensitivity: { runs: number; flipped: number; flips: { perturbation: string; resulting_verdict: string; resulting_score: number }[] }
  versions: Record<string, string>
  summary_reason: string
}
export type Result = {
  rank: number
  idea_id: string
  title: string
  description: string
  target_user: string
  verdict: string
  stability: string
  score: number
  confidence: number
  reason: string
  gap_evidence_ids: string[]
}
export type Run = {
  run_id: string
  idea_id: string | null
  workflow_type: string
  status: string
  current_step: string
  budget_usd: number
  cost_usd: number
  pending_question: string | null
  pending_question_key: string | null
  pending_approval_action: string | null
  pending_approval_cost_usd: number | null
  verdict: Verdict | null
  results: Result[]
  error: string | null
}
export type Step = {
  step_id: number
  agent: string
  step: string
  message: string
  cost_usd: number
  ts: string
}
export type Idea = {
  id: string
  title: string
  source: string
  latest_version: number
  latest_verdict: string | null
  latest_score: number | null
}
export type Version = {
  id: string
  version: number
  text: string
  verdict: Verdict | null
  created_at: string
}
export type Comparison = { left: Version; right: Version; dimension_diffs: Record<string, number> }
export type Turn = {
  id: number
  role: 'user' | 'agent'
  kind: string
  text: string
}
export type Conversation = {
  idea_id: string
  title: string
  run_id: string | null
  turns: Turn[]
  verdict: Verdict | null
}
export type Request = <T>(path: string, options?: RequestInit) => Promise<T>

export function json(body: unknown): RequestInit {
  return { method: 'POST', body: JSON.stringify(body) }
}

export function percent(value: number) {
  return `${Math.round(value * 100)}%`
}

export function display(value: string) {
  return value.replaceAll('_', ' ')
}
