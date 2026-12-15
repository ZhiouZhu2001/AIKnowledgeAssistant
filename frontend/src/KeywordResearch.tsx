import { useRef, useState, type SubmitEvent } from 'react'
import type { IndexedDocument, useLibrary } from './useLibrary'
import { formatResponseError } from './requestError'

type Props = {
  library: ReturnType<typeof useLibrary>
  onSubmitted: (id: string) => void
}

export default function KeywordResearch({ library, onSubmitted }: Props) {
  const confirm = useRef<HTMLDialogElement>(null)
  const [keyword, setKeyword] = useState('')
  const [scope, setScope] = useState<IndexedDocument[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const { selection, list } = library
  const blocked = busy || library.blocked || list.status !== 'ready'

  function review(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    if (blocked || !keyword.trim()) return
    setError('')
    setScope(selection.length ? selection : list.documents)
    confirm.current?.showModal()
  }

  async function submit() {
    confirm.current?.close()
    setBusy(true)
    try {
      const response = await fetch('/api/reports', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          keyword: keyword.trim(),
          document_revisions: Object.fromEntries(scope.map(d => [d.document_id, d.revision])),
        }),
      })
      const data = await response.json().catch(() => null)
      if (response.status === 409) library.refresh()
      if (!response.ok || !data?.id) {
        const message = typeof data?.detail === 'string' ? data.detail : 'Could not start research.'
        throw new Error(formatResponseError(response, message))
      }
      onSubmitted(data.id)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not start research.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="research">
      <form onSubmit={review}>
        <fieldset disabled={busy}>
          <legend>Keyword research</legend>
          <p>Find a word or phrase in indexed text, including OCR pages.</p>
          <div className="research-input">
            <input aria-label="Keyword" placeholder="Enter a keyword or phrase" required
              maxLength={200} value={keyword} onChange={event => setKeyword(event.target.value)} />
            <button disabled={blocked || !keyword.trim()}>{busy ? 'Submitting…' : 'Generate report'}</button>
          </div>
        </fieldset>
      </form>
      {error && <p role="alert">{error}</p>}
      <dialog ref={confirm} aria-labelledby="research-title" className="scope-dialog">
        <h2 id="research-title">{selection.length ? 'Search selected PDFs?' : 'Search the entire Library?'}</h2>
        <p>Search for “{keyword.trim()}” in {scope.length} indexed PDF{scope.length === 1 ? '' : 's'}.</p>
        <ul className="files">
          {scope.map(doc => <li key={doc.document_id}>{doc.filename} <small>#{doc.document_id}</small></li>)}
        </ul>
        <div className="dialog-actions">
          <button className="secondary" onClick={() => confirm.current?.close()}>Cancel</button>
          <button disabled={blocked} onClick={submit}>Confirm</button>
        </div>
      </dialog>
    </section>
  )
}
