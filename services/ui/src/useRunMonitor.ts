import { useEffect, useState } from 'react'
import { apiResponse, ApiError } from './api'
import type { Request, Run, Step } from './domain'

export const active = (status: string) => status === 'queued' || status === 'running'

async function readSteps(runId: string, token: string, signal: AbortSignal, onStep: (step: Step) => void) {
  const response = await apiResponse(`/runs/${runId}/events?timeout_s=30`, { signal }, token)
  const reader = response.body?.pipeThrough(new TextDecoderStream()).getReader()
  if (!reader) return
  let rest = ''
  try {
    while (true) {
      const chunk = await reader.read()
      if (chunk.done) break
      rest += chunk.value
      let boundary = rest.indexOf('\n\n')
      while (boundary >= 0) {
        const frame = rest.slice(0, boundary)
        rest = rest.slice(boundary + 2)
        if (frame.startsWith('event: step\n')) {
          const data = frame.split('\n').find((line) => line.startsWith('data: '))
          if (data) onStep(JSON.parse(data.slice(6)) as Step)
        }
        boundary = rest.indexOf('\n\n')
      }
    }
  } finally {
    await reader.cancel().catch(() => undefined)
    reader.releaseLock()
  }
}

/** Follows one run: its status, its live agent steps, and answering or approving when it pauses. */
export function useRunMonitor(runId: string, token: string, request: Request, onUnauthorized: () => void) {
  const [run, setRun] = useState<Run>()
  const [steps, setSteps] = useState<Step[]>([])
  const [revision, setRevision] = useState(0)
  const [error, setError] = useState('')
  const [streamError, setStreamError] = useState('')
  const [busy, setBusy] = useState(false)
  const path = `/runs/${runId}`

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let timer: ReturnType<typeof setTimeout>
    async function monitor() {
      try {
        const current = await request<Run>(path, { signal })
        if (signal.aborted) return
        setRun(current)
        try {
          await readSteps(runId, token, signal, (step) => {
            if (!signal.aborted) setSteps((list) => list.some((item) => item.step_id === step.step_id) ? list : [...list, step])
          })
          if (!signal.aborted) setStreamError('')
        } catch (failure) {
          if (signal.aborted) return
          if (failure instanceof ApiError && failure.status === 401) {
            onUnauthorized()
            return
          }
          setStreamError('Live activity is temporarily unavailable. Run status will still refresh.')
        }
        if (signal.aborted) return
        // A stream opened while active may close after a pause or completion.
        const latest = active(current.status) ? await request<Run>(path, { signal }) : current
        if (signal.aborted) return
        setRun(latest)
        if (active(latest.status)) timer = setTimeout(monitor, 2500)
      } catch (failure) {
        if (!signal.aborted) setError((failure as Error).message)
      }
    }
    void monitor()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [path, request, revision, runId, token, onUnauthorized])

  function refresh() {
    setError('')
    setRevision((previous) => previous + 1)
  }

  /** Sends the answer to a clarifying question, or the decision on an approval. */
  async function reply(body: { answer: string } | { decision: string }) {
    setBusy(true)
    setError('')
    try {
      const next = await request<Run>(`${path}/${'answer' in body ? 'answer' : 'approve'}`, {
        method: 'POST',
        body: JSON.stringify('answer' in body ? body
          : { ...body, action: run?.pending_approval_action ?? 'deep_search' }),
      })
      setRun(next)
      setRevision((previous) => previous + 1)
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return { run, steps, error, streamError, busy, refresh, reply }
}
