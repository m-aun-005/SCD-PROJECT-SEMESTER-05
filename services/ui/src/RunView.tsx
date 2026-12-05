import { EvidenceLinks } from './EvidenceLinks'
import type { FormEvent } from 'react'
import { display, percent, type Request } from './domain'
import { active, useRunMonitor } from './useRunMonitor'
import { VerdictCard, VerdictBadge, verdictKey } from './VerdictCard'

const money = (amount: number) => `$${amount.toFixed(4)}`

export function RunView({ runId, token, request, onUnauthorized }: {
  runId: string
  token: string
  request: Request
  onUnauthorized: () => void
}) {
  const { run, steps, error, streamError, busy, refresh, reply } = useRunMonitor(runId, token, request, onUnauthorized)

  function respond(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const button = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null
    void reply(run?.status === 'awaiting_answer'
      ? { answer: String(form.get('answer')).trim() }
      : { decision: button?.value ?? 'decline' })
  }

  const running = run && active(run.status)
  const latestStep = steps.at(-1)
  const needsHours = run?.pending_question_key === 'estimated_hours'
  const scouting = run?.pending_approval_action === 'scout_on_demand'
  const spend = Math.max(run?.cost_usd ?? 0, latestStep?.cost_usd ?? 0)
  return <>
    <div className="page-heading"><h1>{run?.workflow_type === 'discover' ? 'Discovery run' : 'Validation run'}</h1>
      <p>Follow agent activity, review spending, and inspect the outcome.</p></div>
    {error && <div className="error" role="alert">{error} <button className="text-button" onClick={refresh}>Refresh run</button></div>}
    {!run && !error && <p role="status">Loading run…</p>}
    {run && <>
      <div className="run-metrics">
        <div className="panel"><small>Status</small><strong className="run-status">{running && <i className="pulse" />} {display(run.status)}</strong></div>
        <div className="panel"><small>Current step</small><strong>{display(running && latestStep ? latestStep.step : run.current_step || 'Waiting')}</strong></div>
        <div className="panel"><small>Spend / budget</small><strong>{money(spend)} <span>/ {money(run.budget_usd)}</span></strong></div>
      </div>
      {run.error && <p className="error" role="alert">{run.error}</p>}
      {run.status === 'stopped' && <p className="notice">This run was stopped after approval was declined.</p>}
      {(run.status === 'awaiting_answer' || run.status === 'awaiting_approval') &&
        <section className="panel prompt-panel">
          <h2>{run.status === 'awaiting_answer' ? 'The agent has a question'
            : scouting ? 'Search the web for more evidence?' : 'Approve additional spending'}</h2>
          <form key={run.status + run.pending_question} onSubmit={respond}>
            <fieldset disabled={busy}>
              {run.status === 'awaiting_answer' ? <>
                <label>{run.pending_question}<input name="answer" required maxLength={2000}
                  type={needsHours ? 'number' : 'text'} min={needsHours ? 0.01 : undefined} step={needsHours ? 'any' : undefined} /></label>
                <div><button className="primary" type="submit">Send answer</button></div>
              </> : <>
                {scouting
                  ? <p>The knowledge base has few cards about this idea. The scouts can search Hacker News and GitHub live (up to 4 pages, no model cost) and add what they find. Declining continues with the current evidence.</p>
                  : <p>The agent requests <strong>{display(run.pending_approval_action ?? 'deep search')}</strong> at an estimated cost of <strong>{money(run.pending_approval_cost_usd ?? 0)}</strong>.</p>}
                <div className="form-footer"><button className="primary" value="approve" type="submit">Approve</button>
                  <button className="secondary" value="decline" type="submit">Decline</button></div>
              </>}
            </fieldset>
          </form>
        </section>}
      {run.verdict && <VerdictCard key={verdictKey(run.verdict)} verdict={run.verdict} request={request} editable />}
      {run.workflow_type === 'discover' && run.status === 'completed' && <section className="results">
        <h2>Ranked ideas</h2>
        {run.results.length === 0 && <p className="panel">No ideas met the evidence requirements for this search.</p>}
        {run.results.map((idea) => <article className="panel result-card" key={idea.idea_id}>
          <div className="result-heading"><span className="rank">#{idea.rank}</span><h3>{idea.title}</h3><VerdictBadge value={idea.verdict} /></div>
          <p>{idea.description}</p><p>{idea.reason}</p>
          <EvidenceLinks ids={idea.gap_evidence_ids} request={request} />
          <div className="result-footer">
            <span>{idea.verdict === 'INSUFFICIENT_EVIDENCE' ? 'Score unavailable' : `${idea.score.toFixed(1)} / 100`} · {percent(idea.confidence)} confidence</span>
            <a href={`#history/${idea.idea_id}`}>Open verdict ↗</a>
          </div>
        </article>)}
      </section>}
      <details className="panel activity" open={running || steps.length > 0}>
        <summary>Agent activity <span>{steps.length} steps</span></summary>
        {streamError && <p role="status">{streamError}</p>}
        {!steps.length && <p className="muted">{running ? 'Waiting for the first agent event.' : 'No agent events were recorded for this run.'}</p>}
        <ol>{steps.map((step) => <li key={step.step_id}><div><strong>{display(step.agent)}</strong> <span>{display(step.step)}</span>
          <p>{step.message}</p></div><span>{money(step.cost_usd)}</span></li>)}</ol>
      </details>
    </>}
  </>
}
