import { useEffect, useState } from 'react'

import { formatResponseError } from './requestError'

export type Coverage = {
  total_pages: number | null
  indexed_pages: number
  unindexed_pages: number | null
  pages: Record<string, number[]>
}

export type IndexedDocument = { document_id: number; filename: string; revision: string }
type LibraryDocument = IndexedDocument & { coverage?: Coverage }

type ListState =
  | { status: 'loading' }
  | { status: 'ready'; documents: LibraryDocument[] }
  | { status: 'error'; message: string }

const selectionKey = 'reading-room.pdf-selection.v1'

function readSelection(): IndexedDocument[] | null {
  try {
    const saved = JSON.parse(localStorage.getItem(selectionKey) ?? '[]')
    if (Array.isArray(saved) && saved.every(doc =>
      Number.isSafeInteger(doc?.document_id) && doc.document_id > 0 &&
      typeof doc.filename === 'string' && typeof doc.revision === 'string'
    )) return saved
  } catch {
    // Storage may be disabled in private browsing.
  }
  return null
}

export function useLibrary() {
  const [saved, setSelection] = useState(readSelection)
  const selection = saved ?? []
  const restoreError = saved === null
  const [revision, setRevision] = useState(0)
  const [list, setList] = useState<ListState>({ status: 'loading' })
  const [storageError, setStorageError] = useState(false)

  function updateSelection(next: IndexedDocument[]) {
    setSelection(next)
    try {
      localStorage.setItem(selectionKey, JSON.stringify(next.map(({ document_id, filename, revision }) =>
        ({ document_id, filename, revision }))))
      setStorageError(false)
    } catch {
      setStorageError(true)
    }
  }

  useEffect(() => {
    const controller = new AbortController()

    async function loadDocuments() {
      try {
        const response = await fetch('/api/documents', { signal: controller.signal, cache: 'no-store' })
        if (!response.ok) throw new Error(formatResponseError(response, 'Could not load PDFs.'))

        const documents: LibraryDocument[] = await response.json()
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

  function refresh() {
    setList({ status: 'loading' })
    setRevision(value => value + 1)
  }

  const byId = new Map(list.status === 'ready'
    ? list.documents.map(doc => [doc.document_id, doc])
    : [])
  const stale = list.status === 'ready' ? selection.filter(doc =>
    byId.get(doc.document_id)?.revision !== doc.revision
  ) : []

  const blocked = restoreError || (list.status === 'ready'
    ? list.documents.length === 0 || stale.length > 0
    : selection.length > 0)

  return { list, selection, updateSelection, storageError, restoreError, refresh, byId, stale, blocked }
}
