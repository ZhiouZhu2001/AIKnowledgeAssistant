import { useEffect, useState } from 'react'

import FileBrowser from './FileBrowser'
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
        if (!controller.signal.aborted) {
          setList({
            status: 'error',
            message: error instanceof Error ? error.message : 'Could not load PDFs.',
          })
        }
      }
    }

    void loadDocuments()
    return () => controller.abort()
  }, [revision])

  const rows = list.status === 'ready'
    ? list.documents.map((document) => ({ id: document.document_id, name: document.filename }))
    : []

  return (
    <>
      <h2 id="library-heading">
        Library {list.status === 'ready' && <span className="count">{rows.length}</span>}
      </h2>
      {list.status === 'loading' && <p role="status">Loading PDFs…</p>}
      {list.status === 'error' && <p role="alert">{list.message}</p>}
      {list.status === 'ready' && (rows.length === 0
        ? <p>Add your first PDF to start asking questions.</p>
        : <FileBrowser label="Find a document" rows={rows} />)}
    </>
  )
}
