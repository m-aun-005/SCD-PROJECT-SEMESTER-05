import { useEffect, useState, type FormEvent } from 'react'
import { api, ApiError } from './api'

type ProfileData = {
  skills: string[]
  interests: string[]
  hours_per_week: number
  weeks_available: number
  team_size: number
  compute: 'laptop' | 'free_gpu' | 'paid'
  goal: 'startup' | 'portfolio' | 'course_project'
  version: number
}

export function Profile({ token, onUnauthorized }: { token: string; onUnauthorized: () => void }) {
  const [profile, setProfile] = useState<ProfileData>()
  const [loadError, setLoadError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    api<ProfileData>('/profile', { signal: controller.signal }, token).then((data) => {
      if (!controller.signal.aborted) setProfile(data)
    }).catch((error: Error) => {
      if (controller.signal.aborted) return
      if (error instanceof ApiError && error.status === 401) onUnauthorized()
      else setLoadError(error.message)
    })
    return () => controller.abort()
  }, [token, attempt, onUnauthorized])

  return (
    <section className="panel profile-panel" aria-labelledby="profile-title">
      <h1 id="profile-title">Student profile</h1>
      <p className="intro">Your skills, time and compute help determine which ideas are feasible.</p>
      {profile ? <ProfileForm initial={profile} token={token} onUnauthorized={onUnauthorized} /> :
        loadError ? <>
          <p className="error" role="alert">{loadError}</p>
          <button className="secondary" onClick={() => {
            setLoadError('')
            setAttempt(attempt + 1)
          }}>Retry profile</button>
        </> : <p role="status">Loading your profile…</p>}
    </section>
  )
}

function ProfileForm({ initial, token, onUnauthorized }: {
  initial: ProfileData
  token: string
  onUnauthorized: () => void
}) {
  const [profile, setProfile] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const list = (name: string) => String(fields.get(name)).split(',').map((item) => item.trim()).filter(Boolean)
    setBusy(true)
    setError('')
    setSaved(false)
    try {
      const updated = await api<ProfileData>('/profile', {
        method: 'PUT',
        body: JSON.stringify({
          skills: list('skills'),
          interests: list('interests'),
          hours_per_week: Number(fields.get('hours_per_week')),
          weeks_available: Number(fields.get('weeks_available')),
          team_size: Number(fields.get('team_size')),
          compute: fields.get('compute'),
          goal: fields.get('goal'),
        }),
      }, token)
      setProfile(updated)
      setSaved(true)
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onUnauthorized()
      else setError((error as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form key={profile.version} onSubmit={save} onChange={() => setSaved(false)}>
      <fieldset disabled={busy}>
        <div className="profile-grid">
          <label>Skills<input name="skills" defaultValue={profile.skills.join(', ')} placeholder="Python, React" /></label>
          <label>Interests<input name="interests" defaultValue={profile.interests.join(', ')} placeholder="Education, developer tools" /></label>
        </div>
        <small>Separate skills and interests with commas.</small>
        <div className="profile-grid numbers">
          <label>Hours per week<input name="hours_per_week" type="number" required step="any" min="0"
            max="168" defaultValue={profile.hours_per_week} onInput={(event) => {
              const input = event.currentTarget
              input.setCustomValidity(input.valueAsNumber === 0 ? 'Enter more than zero hours.' : '')
            }} /></label>
          <label>Weeks available<input name="weeks_available" type="number" required min="1" max="104"
            defaultValue={profile.weeks_available} /></label>
          <label>Team size<input name="team_size" type="number" required min="1" max="20"
            defaultValue={profile.team_size} /></label>
        </div>
        <div className="profile-grid">
          <label>Compute<select name="compute" defaultValue={profile.compute}>
            <option value="laptop">Laptop</option>
            <option value="free_gpu">Free GPU</option>
            <option value="paid">Paid compute</option>
          </select></label>
          <label>Goal<select name="goal" defaultValue={profile.goal}>
            <option value="startup">Startup</option>
            <option value="portfolio">Portfolio</option>
            <option value="course_project">Course project</option>
          </select></label>
        </div>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="form-footer">
          <button className="primary" type="submit">{busy ? 'Saving…' : 'Save profile'}</button>
          {saved && <span className="saved" role="status">Profile saved.</span>}
        </div>
      </fieldset>
    </form>
  )
}
