// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, test, vi } from 'vitest'
import type { Request, Verdict } from './domain'
import { RunView } from './RunView'
import { VerdictCard } from './VerdictCard'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test.each(['Approve', 'Decline'])('shows cost and submits the %s decision', async (decision) => {
  const paused = {
    workflow_type: 'discover', status: 'awaiting_approval', current_step: 'approval',
    budget_usd: .5, cost_usd: .4, results: [],
    pending_approval_action: 'deep_search', pending_approval_cost_usd: .15,
  }
  const status = decision === 'Approve' ? 'completed' : 'stopped'
  const request = vi.fn().mockResolvedValueOnce(paused).mockResolvedValue({ ...paused, status })
  vi.stubGlobal('fetch', vi.fn().mockImplementation(() => new Response(
    'event: step\ndata: {"step_id":1,"agent":"orchestrator","step":"approval","message":"Search paused","cost_usd":0.4}\n\n',
  )))
  render(<RunView runId="run_1" request={request as Request} token="session" onUnauthorized={() => undefined} />)

  expect(await screen.findByText('$0.1500')).toBeTruthy()
  expect(await screen.findByText('Search paused')).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: decision }))
  expect(request).toHaveBeenCalledWith('/runs/run_1/approve', expect.objectContaining({
    body: JSON.stringify({ decision: decision.toLowerCase(), action: 'deep_search' }),
  }))
  expect(await screen.findByText(status, { exact: true })).toBeTruthy()
})

test('explains live scouting and lets the run continue when it is declined', async () => {
  const paused = {
    workflow_type: 'validate', status: 'awaiting_approval', current_step: 'approval',
    budget_usd: .5, cost_usd: 0, results: [],
    pending_approval_action: 'scout_on_demand', pending_approval_cost_usd: 0,
  }
  const request = vi.fn().mockResolvedValueOnce(paused).mockResolvedValue({ ...paused, status: 'completed' })
  vi.stubGlobal('fetch', vi.fn().mockImplementation(() => new Response('event: status\ndata: {}\n\n')))
  render(<RunView runId="run_1" request={request as Request} token="session" onUnauthorized={() => undefined} />)

  expect(await screen.findByText('Search the web for more evidence?')).toBeTruthy()
  expect(screen.getByText(/Declining continues with the current evidence/)).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Decline' }))
  expect(request).toHaveBeenCalledWith('/runs/run_1/approve', expect.objectContaining({
    body: JSON.stringify({ decision: 'decline', action: 'scout_on_demand' }),
  }))
  expect(await screen.findByText('completed', { exact: true })).toBeTruthy()
})

test('opens a ranked idea’s saved verdict', async () => {
  const request = vi.fn().mockResolvedValue({
    workflow_type: 'discover', status: 'completed', current_step: 'ranked',
    budget_usd: .5, cost_usd: .03, results: [{
      rank: 1, idea_id: 'idea_1', title: 'Campus study finder', description: 'Find open rooms.',
      verdict: 'GO', score: 83, confidence: .85, reason: 'Fits the student profile.', gap_evidence_ids: [],
    }],
  })
  vi.stubGlobal('fetch', vi.fn().mockImplementation(() => new Response('event: status\ndata: {}\n\n')))
  render(<RunView runId="run_1" request={request as Request} token="session" onUnauthorized={() => undefined} />)

  expect(await screen.findByRole('heading', { name: 'Campus study finder' })).toBeTruthy()
  expect(screen.getByText('Fits the student profile.')).toBeTruthy()
  expect(screen.getByRole('link', { name: 'Open verdict ↗' }).getAttribute('href')).toBe('#history/idea_1')
})

test('updates the saved projection when the re-score finishes', async () => {
  const verdict: Verdict = {
    idea_id: 'idea_1', version: 1, run_id: 'run_1', verdict: 'PIVOT', stability: 'BORDERLINE',
    score: 69, confidence: .8, gates: { evidence: 'pass', feasibility: 'pass', risk: 'pass', duplicate: 'pass', reasons: [] },
    weights: {}, thresholds: {}, scores: [], weakest_dimension: 'feasibility',
    what_would_make_go: [{ dimension: 'feasibility', delta: .5, change: 'Reduce scope', new_score: 71, new_verdict: 'GO', new_stability: 'BORDERLINE' }],
    sensitivity: { runs: 12, flipped: 1, flips: [] }, versions: {}, summary_reason: 'Feasibility needs work.',
  }
  const projected = { ...verdict, version: 2, run_id: 'run_2', score: 71, verdict: 'GO' }
  const request = vi.fn()
    .mockResolvedValueOnce(projected)
    .mockResolvedValue({ status: 'completed', verdict: { ...projected, score: 75, summary_reason: 'Re-scored with evidence.' } })
  render(<VerdictCard verdict={verdict} request={request as Request} editable />)

  await userEvent.click(screen.getByRole('button', { name: 'Apply change' }))
  expect(await screen.findByText('Re-scored with evidence.')).toBeTruthy()
  expect(await screen.findByText('Version 2 re-score completed.')).toBeTruthy()
  expect(request).toHaveBeenCalledWith('/runs/run_2', expect.objectContaining({ signal: expect.any(AbortSignal) }))
})
