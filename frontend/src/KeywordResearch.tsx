import { watchReport } from './folder'
import { FolderChoice } from './FolderExport'
import { useRef, useState, type SubmitEvent } from 'react'
import { useScopeReview, type Library } from './useLibrary'
import { formatResponseError } from './requestError'

type Props = {
  library: Library
  onSubmitted: (id: string) => void
}

const languages = { auto: 'Auto Detect', en: 'English', es: 'Spanish' }

const modes = {
  strict: 'Prioritize precision and keep the strongest semantic evidence.',
  balanced: 'Balance precision and coverage.',
  broad: 'Include weaker connections for wider coverage.',
}

function normalizeKeywords(value: string) {
  const labels = new Map<string, string>()
  for (const part of value.split(/[,\r\n]/)) {
    const label = part.trim().replace(/\s+/g, ' ')
    const key = label.toLowerCase()
    if (key && !labels.has(key)) labels.set(key, label)
  }
  return [...labels.values()].join(', ')
}

export default function KeywordResearch({ library, onSubmitted }: Props) {
  const confirm = useRef<HTMLDialogElement>(null)
  const [existing, setExisting] = useState<{ id: string; version: number; created_at: string } | null>(null)
  const [input, setInput] = useState('')
  const [language, setLanguage] = useState<keyof typeof languages>('auto')
  const [mode, setMode] = useState<keyof typeof modes>('balanced')
  const keyword = normalizeKeywords(input)
  const scope = useScopeReview(library)
  const submitting = useRef(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const { selection, list } = library
  const blocked = busy || library.blocked || list.status !== 'ready'

  function review(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    if (blocked || !keyword) return
    setError('')
    setExisting(null)
    scope.capture()
    confirm.current?.showModal()
  }

  async function submit() {
    if (scope.blocked || submitting.current || !confirm.current?.open) return
    submitting.current = true
    confirm.current.close()
    setBusy(true)
    try {
      const body = JSON.stringify({
        keyword, mode, language,
        document_revisions: scope.revisions,
      })
      // Keep uncertain submissions across reloads without storing keywords or PDF names.
      const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(body))
      const slot = 'pending-report:' + Array.from(new Uint8Array(hash)).join('-')
      const key = sessionStorage.getItem(slot) ?? crypto.randomUUID()
      sessionStorage.setItem(slot, key)
      const response = await fetch('/api/reports', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key,
          'Report-Policy': existing ? 'fresh' : 'offer' },
        signal: AbortSignal.timeout(30000),
        body,
      })
      const data = await response.json().catch(() => null)
      if (response.ok && data?.existing) {
        sessionStorage.removeItem(slot)
        setExisting(data.existing)
        confirm.current?.showModal()
        return
      }
      if (response.status === 409) library.refresh()
      if (!response.ok || !data?.id) {
        const message = typeof data?.detail === 'string' ? data.detail : 'Could not start research.'
        throw new Error(formatResponseError(response, message))
      }
      sessionStorage.removeItem(slot)
      void watchReport(data.id, data.attempt ?? 0)
      onSubmitted(data.id)
    } catch (reason) {
      setError(reason instanceof TypeError || (reason instanceof Error && reason.name === 'TimeoutError')
        ? 'Submission unconfirmed. Submit the same search again in this tab to recover the report.'
        : reason instanceof Error ? reason.message : 'Could not start research.')
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }

  return (
    <section className="research">
      <form onSubmit={review}>
        <fieldset disabled={busy}>
          <legend>Keyword research</legend>
          <p>Separate words or phrases with commas or new lines. Direct matches are always kept.</p>
          <div className="mode-choice">
            <label htmlFor="search-mode">Search mode</label>
            <select id="search-mode" value={mode} onChange={event => setMode(event.target.value as keyof typeof modes)}>
              <option value="strict">Strict</option>
              <option value="balanced">Balanced</option>
              <option value="broad">Broad</option>
            </select>
            <span>{modes[mode]}</span>
          </div>
          <div className="mode-choice">
            <label htmlFor="report-language">Report language</label>
            <select id="report-language" value={language}
              onChange={event => setLanguage(event.target.value as keyof typeof languages)}>
              <option value="auto">Auto Detect</option>
              <option value="en">English</option>
              <option value="es">Spanish</option>
            </select>
            <span>Quotations stay in the original language.</span>
          </div>
          <div className="research-input">
            <textarea aria-label="Keyword" placeholder="Hotel allowance, price, breakfast" required
              rows={2} maxLength={200} value={input} onChange={event => setInput(event.target.value)} />
            <button disabled={blocked || !keyword}>{busy ? 'Submitting…' : 'Generate report'}</button>
          </div>
          <FolderChoice />
        </fieldset>
      </form>
      {error && <p role="alert">{error}</p>}
      <dialog ref={confirm} aria-labelledby="research-title" className="scope-dialog">
        {scope.warning && <p role="alert">{scope.warning}</p>}
        {existing ? <>
          <h2 id="research-title">Matching report available</h2>
          <p>Version {existing.version} · {new Date(existing.created_at).toLocaleString()}</p>
          <p>“{keyword}” has a completed report for the same PDFs and settings.
            Open it without new charges or keep both versions by running the search again.</p>
          <p>A new version may incur OpenAI charges.</p>
          <div className="dialog-actions">
            <button className="secondary" onClick={() => confirm.current?.close()}>Cancel</button>
            <button className="secondary" disabled={busy || scope.blocked} onClick={submit}>Generate new version</button>
            <button onClick={() => { confirm.current?.close(); onSubmitted(existing.id) }}>View existing report</button>
          </div>
        </> : <>
        <h2 id="research-title">{selection.length ? 'Search selected PDFs?' : 'Search the entire Library?'}</h2>
        <p>Search for “{keyword}” in {scope.documents.length} indexed PDF{scope.documents.length === 1 ? '' : 's'}.</p>
        <p><strong>{mode[0].toUpperCase() + mode.slice(1)} mode</strong> · {modes[mode]}</p>
        <p>Report language: {languages[language]}</p>
        <p>OpenAI processes your keywords, English and Spanish variants, and matching PDF and OCR
          passages for semantic review, summaries and citation checks. API charges may apply. More than 100 distinct passages
          require another approval before review and summarization.</p>
        <ul className="files">
          {scope.documents.map(doc => <li key={doc.document_id}>{doc.filename} <small>#{doc.document_id}</small></li>)}
        </ul>
        <div className="dialog-actions">
          <button className="secondary" onClick={() => confirm.current?.close()}>Cancel</button>
          <button disabled={busy || scope.blocked} onClick={submit}>Confirm</button>
        </div>
        </>}
      </dialog>
    </section>
  )
}
