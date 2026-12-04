import { useCallback, useState, type FormEvent } from 'react'
import { api } from './api'
import { Workspace } from './Workspace'

const sessionKey = 'idea-validator-token'

export function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem(sessionKey) ?? '')
  const [notice, setNotice] = useState('')

  const endSession = useCallback((message = '') => {
    sessionStorage.removeItem(sessionKey)
    setToken('')
    setNotice(message)
  }, [])
  const signOut = useCallback(() => endSession(), [endSession])
  const unauthorized = useCallback(() => endSession('Your session ended. Sign in again.'), [endSession])

  if (token) return <Workspace token={token} onSignOut={signOut} onUnauthorized={unauthorized} />

  return <main className="auth-layout">
    <div className="auth-story">
      <div className="brand"><span className="brand-mark" aria-hidden="true">✦</span> Idea Validator</div>
      <div className="auth-copy">
        <h2>Bring clarity to your next project.</h2>
        <p>Find ideas that fit your skills, or test the evidence behind an idea you already have.</p>
      </div>
      <div className="auth-decoration" aria-hidden="true"></div>
    </div>
    <div className="auth-content"><Auth notice={notice} onLogin={(accessToken) => {
      sessionStorage.setItem(sessionKey, accessToken)
      setToken(accessToken)
      setNotice('')
    }} /></div>
  </main>
}

function Auth({ notice, onLogin }: { notice: string; onLogin: (token: string) => void }) {
  const [register, setRegister] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [feedback, setFeedback] = useState(notice)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setFeedback('')
    const body = JSON.stringify({ email: email.trim(), password })
    try {
      if (register) {
        await api('/auth/register', { method: 'POST', body })
        setRegister(false)
        setFeedback('Account created. Sign in with your new account.')
      } else {
        const result = await api<{ access_token: string }>('/auth/login', { method: 'POST', body })
        onLogin(result.access_token)
      }
    } catch (error) {
      setError((error as Error).message)
    } finally {
      setPassword('')
      setBusy(false)
    }
  }

  return (
    <section className="panel auth-panel" aria-labelledby="auth-title">
      <h1 id="auth-title">{register ? 'Create your account' : 'Sign in'}</h1>
      {feedback && <p className="notice" role="status">{feedback}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <form onSubmit={submit}>
        <fieldset disabled={busy}>
          <label>Email<input type="email" required autoComplete="email" value={email}
            onChange={(event) => setEmail(event.target.value)} /></label>
          <label>Password<input type="password" required minLength={register ? 8 : 1} maxLength={128}
            autoComplete={register ? 'new-password' : 'current-password'} value={password}
            onChange={(event) => setPassword(event.target.value)} /></label>
          {register && <small>Use at least 8 characters.</small>}
          <button className="primary" type="submit">
            {busy ? 'Please wait…' : register ? 'Create account' : 'Sign in'}
          </button>
          <button className="link-button" type="button" onClick={() => {
            setRegister(!register)
            setPassword('')
            setError('')
            setFeedback('')
          }}>
            {register ? 'Back to sign in' : 'Create an account'}
          </button>
        </fieldset>
      </form>
    </section>
  )
}
