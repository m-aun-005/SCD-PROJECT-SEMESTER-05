import { useEffect, useState, type FormEvent } from 'react'
import { dimensions, display, type Comparison, type Idea, type Request, type Version } from './domain'
import { VerdictBadge, VerdictCard } from './VerdictCard'

export function History({ ideaId, request }: { ideaId?: string; request: Request }) {
  return ideaId ? <VersionHistory ideaId={ideaId} request={request} /> : <IdeaHistory request={request} />
}

function IdeaHistory({ request }: { request: Request }) {
  const [ideas, setIdeas] = useState<Idea[]>()
  const [comparison, setComparison] = useState<Comparison>()
  const [compared, setCompared] = useState<[string, string]>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [filter, setFilter] = useState('')
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    request<Idea[]>('/ideas', { signal: controller.signal }).then(setIdeas).catch((failure: Error) => {
      if (!controller.signal.aborted) setError(failure.message)
    })
    return () => controller.abort()
  }, [request, retry])

  async function compare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const leftId = String(data.get('left_id'))
    const rightId = String(data.get('right_id'))
    setComparison(undefined)
    if (leftId === rightId) {
      setError('Choose two different ideas.')
      return
    }
    setError('')
    setBusy(true)
    try {
      const query = new URLSearchParams({ left_id: leftId, right_id: rightId })
      const result = await request<Comparison>(`/compare?${query}`)
      setCompared([ideas?.find((idea) => idea.id === leftId)?.title ?? 'First idea',
        ideas?.find((idea) => idea.id === rightId)?.title ?? 'Second idea'])
      setComparison(result)
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const results = ideas?.filter((idea) => idea.title.toLowerCase().includes(filter.trim().toLowerCase()))
  return <>
    <div className="page-heading"><h1>Idea history</h1><p>Revisit saved verdicts and compare two ideas side by side.</p></div>
    {error && <p className="error" role="alert">{error} {!ideas && <button className="text-button" onClick={() => {
      setError('')
      setRetry((previous) => previous + 1)
    }}>Retry</button>}</p>}
    {!ideas && !error && <p role="status">Loading ideas…</p>}
    {ideas?.length === 0 && <section className="panel empty"><h2>Your ideas will appear here</h2>
      <p>Start a validation or Discover run to build your history.</p><a className="primary" href="#validate">Validate an idea</a></section>}
    {Boolean(ideas?.length) && <section className="panel">
      <label>Filter ideas<input value={filter} onChange={(event) => setFilter(event.target.value)} placeholder="Search by title" /></label>
      <ul className="idea-list">{results?.map((idea) => <li key={idea.id}>
        <a href={`#history/${idea.id}`}><strong>{idea.title}</strong>
          <span className="muted">{display(idea.source)} · Version {idea.latest_version}</span></a>
        {idea.latest_verdict && <VerdictBadge value={idea.latest_verdict} />}
      </li>)}</ul>
      {results?.length === 0 && <p className="muted">No ideas match that title.</p>}
    </section>}
    {ideas && ideas.length > 1 && <section className="panel comparison">
      <h2>Compare ideas</h2>
      <form onSubmit={compare}>
        <fieldset disabled={busy}>
          <div className="profile-grid">{['left_id', 'right_id'].map((name, index) => <label key={name}>
            {index === 0 ? 'First idea' : 'Second idea'}
            <select name={name} required defaultValue=""><option value="" disabled>Choose an idea</option>
              {ideas.map((idea) => <option key={idea.id} value={idea.id}>{idea.title}</option>)}</select>
          </label>)}</div>
          <div><button className="primary" type="submit">{busy ? 'Comparing…' : 'Compare latest versions'}</button></div>
        </fieldset>
      </form>
      {comparison && compared && <div className="table-scroll"><table>
        <caption>Latest versions · difference is first minus second</caption>
        <thead><tr><th scope="col">Dimension</th><th scope="col">{compared[0]} (v{comparison.left.version})</th>
          <th scope="col">{compared[1]} (v{comparison.right.version})</th><th scope="col">Difference</th></tr></thead>
        <tbody>{Object.entries(dimensions).map(([id, name]) => {
          const left = comparison.left.verdict
          const right = comparison.right.verdict
          const leftScore = left?.verdict !== 'INSUFFICIENT_EVIDENCE' ? left?.scores.find((score) => score.dimension === id)?.score : undefined
          const rightScore = right?.verdict !== 'INSUFFICIENT_EVIDENCE' ? right?.scores.find((score) => score.dimension === id)?.score : undefined
          const delta = leftScore === undefined || rightScore === undefined ? undefined : comparison.dimension_diffs[id]
          return <tr key={id}><th scope="row">{name}</th><td>{leftScore?.toFixed(1) ?? '—'}</td>
            <td>{rightScore?.toFixed(1) ?? '—'}</td><td>{delta === undefined ? '—' : `${delta > 0 ? '+' : ''}${delta.toFixed(1)}`}</td></tr>
        })}</tbody>
      </table></div>}
    </section>}
  </>
}

function VersionHistory({ ideaId, request }: { ideaId: string; request: Request }) {
  const [versions, setVersions] = useState<Version[]>()
  const [selected, setSelected] = useState('')
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    request<Version[]>(`/ideas/${ideaId}/versions`, { signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setVersions(data)
    }).catch((failure: Error) => {
      if (!controller.signal.aborted) setError(failure.message)
    })
    return () => controller.abort()
  }, [ideaId, request, refresh])
  const latest = versions?.reduce<Version | undefined>((best, item) =>
    !best || item.version > best.version ? item : best, undefined)
  const version = versions?.find((item) => item.id === selected) ?? latest
  return <>
    <div className="page-heading"><a className="back-link" href="#history">← All ideas</a><h1>Version history</h1>
      <p>Review the saved decision and how it changed across versions. <a href={`#chat/${ideaId}`}>Open chat ↗</a></p></div>
    {error && <p className="error" role="alert">{error} <button className="text-button" onClick={() => {
      setError('')
      setRefresh((previous) => previous + 1)
    }}>Retry</button></p>}
    {!versions && !error && <p role="status">Loading versions…</p>}
    {versions?.length === 0 && <p className="panel">This idea has no saved versions yet.</p>}
    {version && <>
      <section className="panel version-panel">
        <label>Saved version<select value={selected} onChange={(event) => setSelected(event.target.value)}>
          <option value="">Latest · version {latest?.version}</option>
          {versions?.filter((item) => item.id !== latest?.id).map((item) => <option key={item.id} value={item.id}>Version {item.version}</option>)}
        </select></label>
        <p className="version-text">{version.text}</p>
      </section>
      {version.verdict ? <VerdictCard key={selected || 'latest'} verdict={version.verdict} request={request}
        editable={version.id === latest?.id} onVersion={() => { setSelected(''); setRefresh((previous) => previous + 1) }} /> :
        <p className="panel">A verdict has not been saved for this version.</p>}
    </>}
  </>
}
