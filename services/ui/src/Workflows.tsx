import { useState, type FormEvent } from 'react'
import { dimensions, json, type Dimension, type Request, type Score } from './domain'

export function WorkflowForm({ mode, request, onRun }: {
  mode: 'discover' | 'validate'
  request: Request
  onRun: (id: string) => void
}) {
  const discover = mode === 'discover'
  const [manual, setManual] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const text = (key: string) => String(form.get(key) ?? '').trim()
    const amount = (key: string) => Number(text(key))
    const body: Record<string, unknown> = discover
      ? { niche: text('niche') || null, constraints: text('constraints') || null, max_ideas: amount('max_ideas') }
      : { title: text('title'), description: text('description'), target_user: text('target_user'),
          estimated_hours: amount('estimated_hours') || null }
    if (manual) {
      body.n_sources = amount('n_sources')
      body.n_platforms = amount('n_platforms')
      body.scores = (Object.keys(dimensions) as Dimension[]).map((dimension): Score => ({
        dimension,
        score: amount(`${dimension}_score`),
        confidence: amount(`${dimension}_confidence`) / 100,
        evidence_ids: text(`${dimension}_evidence`).split(',').map((id) => id.trim()).filter(Boolean),
        reason: text(`${dimension}_reason`),
      }))
    }
    setBusy(true)
    setError('')
    try {
      const run = await request<{ run_id: string }>(`/${mode}`, json(body))
      onRun(run.run_id)
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <div className="page-heading">
        <h1>{discover ? 'Discover ideas' : 'Validate an idea'}</h1>
        <p>{discover ? 'Find project opportunities that fit your student profile.' :
          'Assess an idea against six dimensions and review the evidence behind the verdict.'}</p>
      </div>
      <section className="panel">
        <form onSubmit={submit}>
          <fieldset disabled={busy}>
            {discover ? <>
              <label>Niche<input name="niche" placeholder="Developer tools, education, accessibility" /></label>
              <label>Constraints<textarea name="constraints" rows={3} placeholder="For example, a solo project using public data" /></label>
              <label>Maximum ideas<input className="short-input" name="max_ideas" type="number" min="1" max="10" defaultValue="5" required /></label>
            </> : <>
              <label>Idea title<input name="title" minLength={3} maxLength={200} required placeholder="What are you building?" /></label>
              <label>Description<textarea name="description" rows={5} minLength={10} maxLength={5000} required
                placeholder="Describe the problem, what you would build, and why it is useful." /></label>
              <div className="profile-grid">
                <label>Target user<input name="target_user" maxLength={500} placeholder="Who has this problem?" /></label>
                <label>Estimated hours<input name="estimated_hours" type="number" min="0.01" step="any" placeholder="Optional" /></label>
              </div>
              <label className="check-row"><input type="checkbox" checked={manual} onChange={(event) => setManual(event.target.checked)} />
                Enter scores manually</label>
              {manual && <div className="manual-scores">
                <p>Use your own research to test the verdict engine without an AI model.</p>
                <div className="profile-grid">
                  <label>Sources<input type="number" name="n_sources" min="0" required /></label>
                  <label>Platforms<input type="number" name="n_platforms" min="0" required /></label>
                </div>
                {Object.entries(dimensions).map(([key, label]) => <fieldset className="score-inputs" key={key}>
                  <legend>{label}</legend>
                  <div className="profile-grid">
                    <label>Score out of 5<input name={`${key}_score`} type="number" min="0" max="5" step="any" required /></label>
                    <label>Confidence (%)<input name={`${key}_confidence`} type="number" min="0" max="100" step="any" required /></label>
                  </div>
                  <label>Evidence IDs<input name={`${key}_evidence`} placeholder="Comma-separated evidence references" /></label>
                  <label>Reason<input name={`${key}_reason`} /></label>
                </fieldset>)}
              </div>}
            </>}
            {error && <p className="error" role="alert">{error}</p>}
            <div className="form-footer"><button className="primary" type="submit">
              {busy ? 'Starting…' : discover ? 'Find ideas' : 'Start validation'}
            </button></div>
          </fieldset>
        </form>
      </section>
    </>
  )
}
