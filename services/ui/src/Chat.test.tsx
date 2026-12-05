// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, test, vi } from 'vitest'
import { Chat, titleFrom } from './Chat'
import type { Request } from './domain'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  window.location.hash = ''
})

const session = { token: 'session', onUnauthorized: () => undefined }

test('starts a validation from the first message', async () => {
  const request = vi.fn().mockResolvedValue({ run_id: 'run_1', idea_id: 'idea_1' })
  render(<Chat {...session} request={request as Request} />)

  await userEvent.type(screen.getByLabelText('Your idea'), 'Study room finder. Shows free rooms on campus.')
  await userEvent.click(screen.getByRole('button', { name: 'Send' }))

  expect(request).toHaveBeenCalledWith('/validate', expect.objectContaining({
    body: JSON.stringify({ title: 'Study room finder', description: 'Study room finder. Shows free rooms on campus.' }),
  }))
  expect(window.location.hash).toBe('#chat/idea_1')
})

test('answers the clarifying question inside the saved conversation', async () => {
  const turns = [
    { id: 1, role: 'user', kind: 'idea', text: 'Find free study rooms.' },
    { id: 2, role: 'agent', kind: 'question', text: 'How many hours?' },
  ]
  const paused = {
    run_id: 'run_1', status: 'awaiting_answer', pending_question: 'How many hours?',
    pending_question_key: 'estimated_hours',
  }
  let answered = false
  const request = vi.fn().mockImplementation(async (path: string) => {
    if (path.endsWith('/conversation')) {
      return {
        idea_id: 'idea_1', title: 'Study rooms', run_id: 'run_1', verdict: null,
        turns: answered ? [...turns, { id: 3, role: 'user', kind: 'answer', text: '40' }] : turns,
      }
    }
    if (path.endsWith('/answer')) answered = true
    return answered ? { ...paused, status: 'failed', pending_question: null } : paused
  })
  vi.stubGlobal('fetch', vi.fn().mockImplementation(() => new Response('event: status\ndata: {}\n\n')))
  render(<Chat {...session} ideaId="idea_1" request={request as Request} />)

  expect(await screen.findByText('Find free study rooms.')).toBeTruthy()
  await userEvent.type(await screen.findByRole('spinbutton'), '40')
  await userEvent.click(screen.getByRole('button', { name: 'Send' }))

  expect(request).toHaveBeenCalledWith('/runs/run_1/answer', expect.objectContaining({
    body: JSON.stringify({ answer: '40' }),
  }))
  expect(await screen.findByText('40')).toBeTruthy()
})

test('keeps the title short', () => {
  expect(titleFrom('A.I. ' + 'x'.repeat(200)).length).toBeLessThanOrEqual(80)
  expect(titleFrom('Bus tracker!\nTracks buses')).toBe('Bus tracker')
})

test('adds a defended challenge to the thread without reloading the page', async () => {
  const verdict = {
    idea_id: 'idea_1', version: 1, run_id: 'run_1', verdict: 'PIVOT', stability: 'STABLE', score: 60, confidence: .8,
    gates: { evidence: 'pass', feasibility: 'pass', risk: 'pass', duplicate: 'pass', reasons: [] },
    weights: {}, thresholds: {}, weakest_dimension: null, what_would_make_go: [],
    sensitivity: { runs: 0, flipped: 0, flips: [] }, versions: {}, summary_reason: 'Needs work.',
    scores: [{ dimension: 'demand_pain', score: 2, confidence: .8, evidence_ids: [], reason: 'Some demand.' }],
  }
  let challenged = false
  const request = vi.fn().mockImplementation(async (path: string) => {
    if (path.endsWith('/challenge')) {
      challenged = true
      return { verdict, checks: [], new_version_created: false }
    }
    if (path.endsWith('/conversation')) {
      return {
        idea_id: 'idea_1', title: 'Study rooms', run_id: 'run_1', verdict,
        turns: challenged ? [{ id: 1, role: 'agent', kind: 'challenge_result', text: 'Defended: verified.' }] : [],
      }
    }
    return { run_id: 'run_1', status: 'completed' }
  })
  vi.stubGlobal('fetch', vi.fn().mockImplementation(() => new Response('event: status\ndata: {}\n\n')))
  render(<Chat {...session} ideaId="idea_1" request={request as Request} />)

  await userEvent.click(await screen.findByText('Demand & pain'))
  await userEvent.click(screen.getByRole('button', { name: 'Challenge claim' }))

  expect(await screen.findByText('Defended: verified.')).toBeTruthy()
})

test('replaces the projected card when the re-score finishes', async () => {
  const projected = {
    idea_id: 'idea_1', version: 2, run_id: 'run_2', verdict: 'GO', stability: 'STABLE', score: 75, confidence: .8,
    gates: { evidence: 'pass', feasibility: 'pass', risk: 'pass', duplicate: 'pass', reasons: [] },
    weights: {}, thresholds: {}, weakest_dimension: null, what_would_make_go: [], scores: [],
    sensitivity: { runs: 0, flipped: 0, flips: [] }, versions: {}, summary_reason: 'Projected by the engine.',
  }
  let runReads = 0
  let conversationReads = 0
  const request = vi.fn().mockImplementation(async (path: string) => {
    if (path.endsWith('/conversation')) {
      conversationReads += 1
      // The reload that fetches the new verdict returns after the run is already shown as completed.
      const verdict = conversationReads < 2 ? projected
        : { ...projected, score: 76.5, summary_reason: 'Re-scored with evidence.' }
      return { idea_id: 'idea_1', title: 'Study rooms', run_id: 'run_2', verdict, turns: [] }
    }
    runReads += 1
    return { run_id: 'run_2', status: runReads === 1 ? 'running' : 'completed' }
  })
  vi.stubGlobal('fetch', vi.fn().mockImplementation(() => new Response('event: status\ndata: {}\n\n')))
  render(<Chat {...session} ideaId="idea_1" request={request as Request} />)

  expect(await screen.findByText('Re-scored with evidence.')).toBeTruthy()
})
