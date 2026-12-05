import { readFileSync } from 'node:fs'
import { gunzipSync } from 'node:zlib'
import { defineConfig, type Plugin } from 'vite'

function publicEvidenceIndex(): Plugin {
  const snapshot = new URL('../../jobs/ingestion/snapshot/kb_snapshot.jsonl.gz', import.meta.url)
  let index: string | undefined

  function buildIndex() {
    if (index !== undefined) return index
    const cardUrls = new Map<string, string>()
    const chunks = new Map<string, string>()

    for (const line of gunzipSync(readFileSync(snapshot)).toString('utf8').split('\n')) {
      if (!line.trim()) continue
      const { table, row } = JSON.parse(line)
      if (table === 'cards' && /^https?:\/\//i.test(row.url)) cardUrls.set(row.id, row.url)
      if (table === 'evidence_chunks') chunks.set(row.id, row.card_id)
    }
    index = JSON.stringify(Object.fromEntries([...chunks].flatMap(([id, cardId]) => {
      const url = cardUrls.get(cardId)
      return url ? [[id, url]] : []
    })))
    return index
  }

  return {
    name: 'public-evidence-index',
    configureServer(server) {
      server.middlewares.use('/evidence-index.json', (_request, response) => {
        response.setHeader('Content-Type', 'application/json')
        response.end(buildIndex())
      })
    },
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: 'evidence-index.json', source: buildIndex() })
    },
  }
}

export default defineConfig({
  plugins: [publicEvidenceIndex()],
  server: {
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
