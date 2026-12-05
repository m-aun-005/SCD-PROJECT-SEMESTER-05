import { EvidenceLinks } from './EvidenceLinks'
import { useEffect, useState } from 'react'
import { dimensions, display, json, percent, type Dimension, type Request, type Run, type Verdict, type WhatIf } from './domain'

type Check = {
  dimension: Dimension
  claim: string
  reason: string
  action: string
  valid_evidence_ids: string[]
  rejected_evidence_ids: string[]
}

/** Remount the card when its content changes: a re-score keeps the projection's run and version. */
export const verdictKey = (verdict: Verdict) =>
  `${verdict.run_id}-${verdict.version}-${verdict.score}-${verdict.summary_reason}`

export function VerdictBadge({ value }: { value: string }) {
  return <span className="verdict-badge" data-verdict={value}>{display(value)}</span>
}

export function VerdictCard({ verdict: initial, request, editable = false, onVersion, onChallenge }: {
  verdict: Verdict
  request: Request
  editable?: boolean
  onVersion?: () => void
  onChallenge?: () => void
}) {
  const [verdict, setVerdict] = useState(initial)
  const [checks, setChecks] = useState<Check[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [notice, setNotice] = useState('')
  const [rescore, setRescore] = useState('')
  const [rescoreActive, setRescoreActive] = useState(false)
  const insufficient = verdict.verdict === 'INSUFFICIENT_EVIDENCE'

  useEffect(() => {
    if (!rescoreActive || !rescore) return
    const controller = new AbortController()
    const { signal } = controller
    let timer: ReturnType<typeof setTimeout>
    async function refresh() {
      try {
        const run = await request<Run>(`/runs/${rescore}`, { signal })
        if (signal.aborted) return
        if (run.status === 'completed') {
          if (run.verdict) setVerdict(run.verdict)
          setNotice(run.verdict ? `Version ${run.verdict.version} re-score completed.` : 'The re-score returned no verdict.')
          setRescoreActive(false)
        } else if (run.status === 'failed' || run.status === 'stopped') {
          setNotice(`Re-score ${run.status}. The saved engine projection is shown.`)
          setRescoreActive(false)
        } else if (run.status === 'awaiting_answer' || run.status === 'awaiting_approval') {
          setNotice('The re-score is waiting for input. Open the run to continue.')
          setRescoreActive(false)
        } else {
          timer = setTimeout(refresh, 2500)
        }
      } catch (failure) {
        if (signal.aborted) return
        setError((failure as Error).message)
        setRescoreActive(false)
      }
    }
    void refresh()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [request, rescore, rescoreActive])

  async function challenge(dimension: Dimension) {
    setError('')
    setNotice('')
    setBusy(dimension)
    try {
      const result = await request<{ verdict: Verdict; checks: Check[]; new_version_created: boolean }>(
        `/ideas/${verdict.idea_id}/challenge`, json({ claim_dimension: dimension }),
      )
      setChecks(result.checks)
      setVerdict(result.verdict)
      setNotice(result.new_version_created ? `Challenge saved as version ${result.verdict.version}.` : 'Challenge completed.')
      if (result.new_version_created) onVersion?.()
      onChallenge?.()
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy('')
    }
  }

  async function apply(option: WhatIf) {
    setError('')
    setChecks([])
    setBusy(option.change)
    try {
      const next = await request<Verdict>(`/ideas/${verdict.idea_id}/whatif`,
        json({ dimension: option.dimension, delta: option.delta, apply: true }))
      const queued = next.run_id !== verdict.run_id
      setRescore(queued ? next.run_id : '')
      setRescoreActive(queued)
      setVerdict(next)
      setNotice(`Version ${next.version} saved. ${queued ? 'A new scoring run has started.' : 'The engine calculated this projection.'}`)
      onVersion?.()
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy('')
    }
  }

  return <article className="panel verdict-card">
    <div className="verdict-heading"><div><span className="eyebrow">DECISION · VERSION {verdict.version}</span>
      <h2>Verdict card</h2></div><VerdictBadge value={verdict.verdict} /></div>
    <p>{verdict.summary_reason}</p>
    {!insufficient && <div className="verdict-metrics">
      <div><small>Weighted score</small><strong>{verdict.score.toFixed(1)} <span>/ 100</span></strong></div>
      <div><small>Confidence</small><strong>{percent(verdict.confidence)}</strong></div>
      <div><small>Stability</small><strong>{display(verdict.stability)}</strong></div>
    </div>}
    <h3>Hard gates</h3>
    <div className="gate-grid">{(['evidence', 'feasibility', 'risk', 'duplicate'] as const).map((gate) =>
      <div key={gate} className="gate" data-result={verdict.gates[gate]}><strong>{gate}</strong><span>{display(verdict.gates[gate])}</span></div>)}</div>
    {verdict.gates.reasons.length > 0 && <ul className="gate-reasons">{verdict.gates.reasons.map((reason, index) => <li key={index}>{reason}</li>)}</ul>}
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p className="notice" role="status">{notice} {rescore && <a href={`#run/${rescore}`}>Open re-score run ↗</a>}</p>}
    {checks.length > 0 && <section className="challenge-result" aria-label="Challenge result">
      {checks.map((check, index) => <div key={index}>
        <h3>{dimensions[check.dimension]} · {display(check.action)}</h3>
        <p>{check.reason}</p>
        {check.valid_evidence_ids.length > 0 && <p className="evidence-refs">Verified references · {check.valid_evidence_ids.join(' · ')}</p>}
        {check.rejected_evidence_ids.length > 0 && <p className="evidence-refs">Rejected references · {check.rejected_evidence_ids.join(' · ')}</p>}
      </div>)}
    </section>}
    {!insufficient && <>
      <h3>Dimension scores</h3>
      {verdict.scores.map((score) => <details className="score-row" key={score.dimension}>
        <summary><span>{dimensions[score.dimension]}</span>
          <meter aria-label={dimensions[score.dimension]} min={0} max={5} value={score.score} />
          <strong>{score.score.toFixed(1)} / 5</strong></summary>
        <div className="score-detail">
          <p>{score.reason || 'No supporting explanation was returned.'}</p>
          <p className="muted">{percent(score.confidence)} confidence · {verdict.weights[score.dimension] ?? 0}% weight</p>
          <EvidenceLinks ids={score.evidence_ids} request={request} />
          {editable && <button className="secondary" type="button" disabled={Boolean(busy) || rescoreActive}
            onClick={() => void challenge(score.dimension)}>{busy === score.dimension ? 'Checking claim…' : 'Challenge claim'}</button>}
        </div>
      </details>)}
      <details className="score-row"><summary>Sensitivity and scoring configuration</summary>
        <div className="score-detail">
          <p>{verdict.sensitivity.flipped} of {verdict.sensitivity.runs} perturbations changed the verdict.</p>
          <ul>{verdict.sensitivity.flips.map((flip, index) => <li key={index}>
            {flip.perturbation} · {display(flip.resulting_verdict)} ({flip.resulting_score.toFixed(1)})</li>)}</ul>
          <dl className="meta-grid">{Object.entries({ ...verdict.thresholds, ...verdict.versions }).filter(([, value]) => value !== '')
            .map(([key, value]) => <div key={key}><dt>{display(key)}</dt><dd>{value}</dd></div>)}</dl>
        </div>
      </details>
      <h3>What would make this GO?</h3>
      {!verdict.what_would_make_go.length && <p className="muted">The engine found no single dimension change to suggest for this verdict.</p>}
      {verdict.what_would_make_go.map((option) => <div className="option" key={option.change}>
        <div><strong>{option.change}</strong><p>{display(option.new_verdict)} · {option.new_score.toFixed(1)} / 100 · {display(option.new_stability)}</p></div>
        {editable && <button className="secondary" disabled={Boolean(busy) || rescoreActive} type="button" onClick={() => void apply(option)}>
          {busy === option.change ? 'Applying…' : 'Apply change'}</button>}
      </div>)}
    </>}
    <p className="history-link"><a href={`#history/${verdict.idea_id}`}>View version history ↗</a></p>
  </article>
}
