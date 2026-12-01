import { useEffect, useState } from 'react'

import { formatResponseError } from './requestError'

type IndexedDocument = { document_id: number; filename: string }

type ListState =
  | { status: 'loading' }
  | { status: 'ready'; documents: IndexedDocument[] }
  | { status: 'error'; message: string }

export default function DocumentList({ revision }: { revision: number }) {
  const [list, setList] = useState<ListState>({ status: 'loading' })

  useEffect(() => {
    const controller = new AbortController()

    async function loadDocuments() {
      try {
        const response = await fetch('/api/documents', { signal: controller.signal })
        if (!response.ok) throw new Error(formatResponseError(response, 'Could not load PDFs.'))

        const documents: IndexedDocument[] = await response.json()
        if (!controller.signal.aborted) {
          setList({ status: 'ready', documents })
        }
      } catch (error) {
        if (!controller.signal.aborted) setList({ status: 'error', message: error instanceof Error ? error.message : 'Could not load PDFs.' })
      }
    }

    void loadDocuments()
    return () => controller.abort()
  }, [revision])

  return (
    <section>
      <h2>Ready PDFs</h2>
      {list.status === 'loading' ? <p role="status">Loading PDFs…</p> : null}
      {list.status === 'error' ? <p role="alert">{list.message}</p> : null}
      {list.status === 'ready' && (
        list.documents.length === 0 ? <p>No PDFs uploaded yet.</p> : (
          <ul>
            {list.documents.map((document) => (
              <li key={document.document_id}>
                {document.filename} · ID {document.document_id}
              </li>
            ))}
          </ul>
        )
      )}
    </section>
  )
}