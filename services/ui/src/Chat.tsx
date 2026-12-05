import { useCallback, useEffect, useState, type FormEvent, type KeyboardEvent } from 'react'
import { display, json, type Conversation, type Request, type Turn, type Verdict } from './domain'
import { active, useRunMonitor } from './useRunMonitor'
import { VerdictCard, verdictKey } from './VerdictCard'

type Session = { token: string; request: Request; onUnauthorized: () => void }

const GREETING = 'Tell me the project idea you have in mind: the problem, who has it, and what you would build.'

/** The idea title is the first line (or sentence) of the first message. */
export function titleFrom(message: string) {
  const first = message.split(/\n|(?<=[.!?])\s/)[0].replace(/[.!?]+$/, '').trim()
  return (first.length >= 3 ? first : message.trim()).slice(0, 80)
}

export function Chat({ ideaId, ...session }: Session & { ideaId?: string }) {
  return ideaId ? <Thread ideaId={ideaId} {...session} /> : <NewChat request={session.request} />
}

function Bubble({ role, children }: { role: Turn['role']; children: string }) {
  return <li className="bubble" data-role={role}>
    <small>{role === 'user' ? 'You' : 'Agents'}</small>
    <p>{children}</p>
  </li>
}

function Composer({ label, busy, hours = false, multiline = false, minLength, onSend }: {
  label: string
  busy: boolean
  hours?: boolean
  multiline?: boolean
  minLength?: number
  onSend: (message: string) => void
}) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const message = String(new FormData(event.currentTarget).get('message') ?? '').trim()
    if (message) onSend(message)
  }
  function sendOnEnter(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== 'Enter' || event.shiftKey) return
    event.preventDefault()
    event.currentTarget.form?.requestSubmit()
  }
  return <form className="panel composer" onSubmit={submit}>
    <label>{label}
      {multiline
        ? <textarea name="message" rows={3} required minLength={minLength} maxLength={5000} onKeyDown={sendOnEnter} />
        : <input name="message" required maxLength={2000} type={hours ? 'number' : 'text'}
            min={hours ? 0.01 : undefined} step={hours ? 'any' : undefined} />}
    </label>
    <button className="primary" type="submit" disabled={busy}>Send</button>
  </form>
}

function NewChat({ request }: { request: Request }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function send(message: string) {
    setBusy(true)
    setError('')
    try {
      const run = await request<{ idea_id: string }>('/validate', json({ title: titleFrom(message), description: message }))
      window.location.hash = `chat/${run.idea_id}`
    } catch (failure) {
      setError((failure as Error).message)
      setBusy(false)
    }
  }

  return <>
    <div className="page-heading"><h1>Chat</h1>
      <p>Talk through an idea and get a Go or No-Go verdict. Past chats are linked from History.</p></div>
    <ol className="thread" aria-label="Conversation"><Bubble role="agent">{GREETING}</Bubble></ol>
    {error && <p className="error" role="alert">{error}</p>}
    <Composer label="Your idea" busy={busy} multiline minLength={10} onSend={(message) => void send(message)} />
  </>
}

function Thread({ ideaId, ...session }: Session & { ideaId: string }) {
  const { request } = session
  const [conversation, setConversation] = useState<Conversation>()
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const reload = useCallback(() => setRevision((previous) => previous + 1), [])

  useEffect(() => {
    const controller = new AbortController()
    request<Conversation>(`/ideas/${ideaId}/conversation`, { signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setConversation(data)
    }).catch((failure: Error) => {
      if (!controller.signal.aborted) setError(failure.message)
    })
    return () => controller.abort()
  }, [ideaId, request, revision])

  return <>
    <div className="page-heading"><h1>{conversation?.title ?? 'Chat'}</h1>
      <p><a href="#chat">Start a new chat</a></p></div>
    {error && <p className="error" role="alert">{error}</p>}
    {!conversation && !error && <p role="status">Loading chat…</p>}
    {conversation && <>
      <ol className="thread" aria-label="Conversation" aria-live="polite">
        {conversation.turns.map((turn) => <Bubble key={turn.id} role={turn.role}>{turn.text}</Bubble>)}
      </ol>
      {conversation.run_id
        ? <LiveRun key={conversation.run_id} runId={conversation.run_id} verdict={conversation.verdict} reload={reload} {...session} />
        : <p className="panel">This idea has no chat yet. <a href={`#history/${ideaId}`}>Open its saved verdict ↗</a></p>}
    </>}
  </>
}

/** The current run: live progress, then the question, approval prompt or verdict card. */
function LiveRun({ runId, token, request, onUnauthorized, verdict, reload }: Session & {
  runId: string
  verdict: Verdict | null
  reload: () => void
}) {
  const { run, steps, error, streamError, busy, refresh, reply } = useRunMonitor(runId, token, request, onUnauthorized)
  const status = run?.status
  // Every stop (question, approval, verdict, failure) adds a message to the saved chat.
  useEffect(() => { if (status) reload() }, [status, reload])

  if (error && !run) return <p className="error" role="alert">{error} <button className="text-button" onClick={refresh}>Try again</button></p>
  if (!run) return <p role="status">Loading run…</p>
  return <>
    {error && <p className="error" role="alert">{error}</p>}
    {active(run.status) && <section className="panel progress" aria-label="Live progress">
      <p role="status"><i className="pulse" /> The agents are working…</p>
      <ul>{steps.slice(-4).map((step) => <li key={step.step_id}><strong>{display(step.agent)}</strong> {step.message}</li>)}</ul>
      {streamError && <p>{streamError}</p>}
    </section>}
    {run.status === 'awaiting_answer' && <Composer key={run.pending_question} label="Your answer"
      busy={busy} hours={run.pending_question_key === 'estimated_hours'} onSend={(answer) => void reply({ answer })} />}
    {run.status === 'awaiting_approval' && <div className="panel prompt-panel form-footer" role="group" aria-label="Approval">
      <span>Your approval is needed to continue.</span>
      <button className="primary" disabled={busy} onClick={() => void reply({ decision: 'approve' })}>Approve</button>
      <button className="secondary" disabled={busy} onClick={() => void reply({ decision: 'decline' })}>Decline</button>
    </div>}
    {verdict && !active(run.status) &&
      <VerdictCard key={verdictKey(verdict)} verdict={verdict} request={request} editable onVersion={reload} onChallenge={reload} />}
    <p className="history-link"><a href={`#run/${runId}`}>See every agent step and the spend ↗</a></p>
  </>
}
