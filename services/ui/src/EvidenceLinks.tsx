import type { Request } from './domain'
import { useEffect, useState } from 'react'

let snapshotIndex: Promise<Record<string, string>> | undefined

function loadIndex() {
  snapshotIndex ??= fetch('/evidence-index.json').then((response) => {
    if (!response.ok) throw new Error('Evidence index unavailable')
    return response.json() as Promise<Record<string, string>>
  }).catch(() => {
    snapshotIndex = undefined
    return {}
  })
  return snapshotIndex
}

export function EvidenceLinks({ ids, request }: { ids: string[]; request: Request }) {
  const [urls, setUrls] = useState<Record<string, string>>({})
  const citationIds = [...new Set(ids.filter((id) => !id.startsWith('profile#')))].sort().join('\n')

  useEffect(() => {
    if (!citationIds) return
    const controller = new AbortController()
    const { signal } = controller
    void loadIndex().then(async (index) => {
      if (signal.aborted) return
      setUrls(index)
      const missing = citationIds.split('\n').filter((id) => !index[id])
      if (!missing.length) return
      const batches = Array.from({ length: Math.ceil(missing.length / 50) }, (_, index) =>
        missing.slice(index * 50, (index + 1) * 50))
      const sources = await Promise.allSettled(batches.map((batch) => {
        const query = new URLSearchParams(batch.map((id) => ['ids', id]))
        return request<Record<string, string>>(`/evidence/sources?${query}`, { signal })
      }))
      if (signal.aborted) return
      setUrls(Object.assign({}, index, ...sources.flatMap((result) =>
        result.status === 'fulfilled' ? [result.value] : [])))
    })
    return () => controller.abort()
  }, [citationIds, request])

  if (!ids.length) return null
  return <div className="evidence-list">{ids.map((id, index) => {
    if (id.startsWith('profile#')) return <a href="#profile" key={index}>{id}</a>
    const url = urls[id]
    return url && /^https?:\/\//i.test(url)
      ? <a href={url} target="_blank" rel="noreferrer" key={index}>{id} ↗</a>
      : <code key={index}>{id}</code>
  })}</div>
}
