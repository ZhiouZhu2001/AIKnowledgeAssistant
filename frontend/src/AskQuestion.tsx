import { useRef, useState } from 'react'
import type { SubmitEvent } from 'react'

import FileBrowser from './FileBrowser'
import { useScopeReview, type Library } from './useLibrary'
import { formatResponseError } from './requestError'

type AskResponse = {
  status: 'answered' | 'empty_knowledge_base' | 'insufficient_evidence'
  answer: string
  citations: { chunk_id: number; document_id: number; filename: string; page_number: number }[]
}

type AskState =
  | { status: 'idle' | 'asking' }
  | { status: 'done'; result: AskResponse }
  | { status: 'error'; message: string }

function groupCitations(citations: AskResponse['citations']) {
  const sources = new Map<number, { name: string; pages: Set<number> }>()
  for (const { document_id, filename, page_number } of citations) {
    const source = sources.get(document_id) ?? { name: filename, pages: new Set<number>() }
    source.pages.add(page_number)
    sources.set(document_id, source)
  }
  return Array.from(sources, ([id, { name, pages }]) => {
    const pageNumbers = [...pages].sort((a, b) => a - b)
    const label = pageNumbers.length === 1 ? 'Page' : 'Pages'
    return { id, name, detail: `#${id} · ${label} ${pageNumbers.join(', ')}` }
  })
}

export default function AskQuestion({ library }: { library: Library }) {
  const { selection, blocked } = library
  const review = useScopeReview(library)
  const confirm = useRef<HTMLDialogElement>(null)
  const [pending, setPending] = useState('')
  const [ask, setAsk] = useState<AskState>({ status: 'idle' })

  function handleAsk(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    if (blocked) return

    const question = String(new FormData(event.currentTarget).get('question') ?? '').trim()
    if (!question) {
      setAsk({ status: 'error', message: 'Enter a question.' })
      return
    }

    if (selection.length) {
      review.capture()
      setPending(question)
      confirm.current?.showModal()
    } else {
      void submit(question)
    }
  }

  async function submit(question: string, scoped = false) {
    setAsk({ status: 'asking' })
    const scope = scoped ? {
      document_ids: review.documents.map(doc => doc.document_id),
      document_revisions: review.revisions,
    } : {}

    try {
      const response = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question, ...scope }),
      })
      const data = await response.json().catch(() => null)

      if (response.status === 409) {
        library.refresh()
        setAsk({ status: 'idle' })
        return
      }

      if (!response.ok) {
        const message = typeof data?.detail === 'string'
          ? data.detail
          : 'Question failed (HTTP ' + response.status + ').'
        throw new Error(formatResponseError(response, message))
      }

      if (typeof data?.answer !== 'string' || !Array.isArray(data.citations)) {
        throw new Error('The server returned an unexpected answer.')
      }

      setAsk({ status: 'done', result: data })
    } catch (error) {
      setAsk({
        status: 'error',
        message: error instanceof Error ? error.message : 'Question failed.',
      })
    }
  }

  const result = ask.status === 'done' ? ask.result : null
  const sources = result?.status === 'answered' ? groupCitations(result.citations) : []

  return (
    <>
      <form onSubmit={handleAsk}>
        <fieldset disabled={ask.status === 'asking'}>
          <legend>Ask your documents</legend>
          <textarea
            aria-label="Question"
            placeholder="What would you like to find in your PDFs?"
            id="question"
            name="question"
            rows={3}
            maxLength={2000}
            required
          />
          <button type="submit" className="ask-button" disabled={blocked}>
            {ask.status === 'asking' ? 'Searching…' : 'Ask question'}
          </button>
        </fieldset>
      </form>
      <dialog ref={confirm} aria-labelledby="confirm-title" className="scope-dialog">
        <h2 id="confirm-title">Ask these PDFs?</h2>
        {review.warning && <p role="alert">{review.warning}</p>}
        <ul className="files">
          {review.documents.map(doc => (
            <li key={doc.document_id}>{doc.filename} <small>#{doc.document_id}</small></li>
          ))}
        </ul>
        <div className="dialog-actions">
          <button type="button" className="secondary" onClick={() => confirm.current?.close()}>
            Cancel
          </button>
          <button type="button" disabled={review.blocked} onClick={() => {
            confirm.current?.close()
            void submit(pending, true)
          }}>Confirm</button>
        </div>
      </dialog>
      <div className="answer-region" role="status">
        {ask.status === 'asking' && <p className="answer-note">Searching the PDFs…</p>}
        {result && (
          <>
            <h2 className="answer-title">Answer</h2>
            <p className="answer">{result.answer}</p>
          </>
        )}
      </div>
      {ask.status === 'error' && <p role="alert">{ask.message}</p>}
      {sources.length > 0 && (
        <details className="sources">
          <summary>Sources <span className="count">{sources.length}</span></summary>
          <FileBrowser rows={sources} label="Find a cited file" />
        </details>
      )}
    </>
  )
}
