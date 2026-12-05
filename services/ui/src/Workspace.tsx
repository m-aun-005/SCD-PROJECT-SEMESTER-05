import { useCallback, useEffect, useState } from 'react'
import { api, ApiError } from './api'
import { Profile } from './Profile'
import { WorkflowForm } from './Workflows'
import { RunView } from './RunView'
import { History } from './History'
import { Chat } from './Chat'
import type { Request } from './domain'

const navigation = [
  { path: 'overview', name: 'Overview', icon: '◈' },
  { path: 'chat', name: 'Chat', icon: '❝' },
  { path: 'discover', name: 'Discover', icon: '✦' },
  { path: 'validate', name: 'Validate', icon: '✓' },
  { path: 'history', name: 'History', icon: '◷' },
  { path: 'profile', name: 'Profile', icon: '◎' },
]

export function Workspace({ token, onSignOut, onUnauthorized }: {
  token: string
  onSignOut: () => void
  onUnauthorized: () => void
}) {
  const [location, setLocation] = useState(() => window.location.hash.slice(1) || 'profile')
  useEffect(() => {
    function update() { setLocation(window.location.hash.slice(1) || 'profile') }
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])
  const [page, id] = location.split('/')
  const request: Request = useCallback(async <T,>(path: string, options?: RequestInit) => {
    try {
      return await api<T>(path, options, token)
    } catch (error) {
      if (error instanceof ApiError && error.status === 401 && !options?.signal?.aborted) onUnauthorized()
      throw error
    }
  }, [token, onUnauthorized])

  return <div className="workspace">
    <aside className="sidebar">
      <a className="brand" href="#overview"><span className="brand-mark" aria-hidden="true">✦</span> Idea Validator</a>
      <nav aria-label="Workspace">
        {navigation.map((item) => <a href={`#${item.path}`} key={item.path}
          aria-current={page === item.path ? 'page' : undefined}>
          <span aria-hidden="true">{item.icon}</span>{item.name}
        </a>)}
      </nav>
      <button className="secondary logout" onClick={onSignOut}>Sign out <span aria-hidden="true">↗</span></button>
    </aside>
    <main className="work-area" id="main-content">
      {page === 'chat' ? <Chat key={id ?? 'new'} ideaId={id} token={token} request={request} onUnauthorized={onUnauthorized} /> :
        page === 'run' && id ? <RunView key={id} runId={id} token={token} request={request} onUnauthorized={onUnauthorized} /> :
        page === 'discover' || page === 'validate' ? <WorkflowForm key={page} mode={page} request={request}
          onRun={(runId) => { window.location.hash = `run/${runId}` }} /> :
        page === 'history' ? <History key={id ?? 'history'} ideaId={id} request={request} /> :
        page === 'profile' ? <Profile token={token} onUnauthorized={onUnauthorized} /> : <Overview />}
    </main>
  </div>
}

function Overview() {
  return <>
    <section className="hero">
      <span className="hero-kicker">STUDENT PROJECT WORKSPACE</span>
      <h1>Pick your next project with evidence.</h1>
      <p>Explore promising ideas, test your own, and track what changes the decision.</p>
      <a className="primary hero-action" href="#validate">Validate an idea <span aria-hidden="true">↗</span></a>
    </section>
    <div className="action-grid">
      {[
        ['Discover', 'Find ideas that fit your interests and resources.', '✦'],
        ['Validate', 'See the evidence and risks behind a Go or No-Go verdict.', '✓'],
        ['History', 'Review past verdicts and compare saved versions.', '◷'],
      ].map(([title, description, icon]) => <a className="panel action-card" key={title} href={`#${title.toLowerCase()}`}>
        <span className="tile-icon" aria-hidden="true">{icon}</span>
        <h2>{title}</h2><p>{description}</p><span className="tile-arrow" aria-hidden="true">↗</span>
      </a>)}
    </div>
  </>
}
