import { LocalCopy } from './FolderExport'
import RunManifest, { type Snapshot } from './RunManifest'
import ReportUsage, { type Accounting } from './ReportUsage'
import { useEffect, useState, useRef } from 'react'
import Markdown, { type Components } from 'react-markdown'
import type { IndexedDocument } from './useLibrary'

// Only generated references can navigate, and only within this report.
const components: Components = {
  a({ href, children }) {
    if (!href || !/^#(?:reference|referencia)-[1-9]\d*$/.test(href)) return <>{children}</>
    return <a href={href}>{children}</a>
  },
  p({ children }) {
    const match = typeof children === 'string' && /^(?:Finding|Hallazgo) (\d+) · /.exec(children)
    if (!match) return <p>{children}</p>
    return <p><a href={`#finding-${match[1]}`}>{children}</a></p>
  },
  h3({ children }) {
    const ref = typeof children === 'string' && /^(Reference|Referencia) ([1-9]\d*)$/.exec(children)
    if (ref) return <h3 tabIndex={-1} id={ref[1].toLowerCase() + '-' + ref[2]}>{children}</h3>
    const match = typeof children === 'string' && /^(?:Finding|Hallazgo) (\d+) · /.exec(children)
    if (!match) return <h3>{children}</h3>
    return <h3 tabIndex={-1} id={`finding-${match[1]}`}>{children}</h3>
  },
}

const labels = {
  queued: 'Queued', running: 'Running', awaiting_approval: 'Awaiting approval',
  partial: 'Partial', cancelled: 'Cancelled', completed: 'Completed', failed: 'Failed', no_matches: 'No matches',
}
type Job = {
  id: string
  report_language?: string | null
  language?: string | null
  version?: number | null
  keyword: string
  created_at: string
  status: keyof typeof labels
  request_id: string
  stage?: string | null
  completed_count?: number | null
  total_count?: number | null
}
type Report = Job & Accounting & Snapshot & { markdown: string | null; diagnostic?: string | null; scope: IndexedDocument[] }

function inProgress(job: Job) {
  return job.status === 'queued' || job.status === 'running' || job.status === 'awaiting_approval'
}

const empty = { q: '', status: '', date_from: '', date_to: '' }
const languages: Record<string, string> = { auto: 'Auto Detect', en: 'English', es: 'Spanish' }

function language(job: Job) {
  return languages[job.report_language || job.language || ''] || 'Language unavailable'
}

function ReportFiles({ report, onDeleted }: { report: Report; onDeleted: () => void }) {
  const confirm = useRef<HTMLDialogElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)
  const path = '/api/reports/' + encodeURIComponent(report.id)

  const [downloadError, setDownloadError] = useState(false)

  async function download() {
    setDownloadError(false)
    setBusy(true)
    try {
      const result = await fetch(path + '/download', { cache: 'no-store' })
      if (!result.ok) throw new Error()
      const file = await result.blob()
      if (!file.size) throw new Error()
      const link = document.createElement('a')
      const name = result.headers.get('Content-Disposition')?.match(/filename="([a-zA-Z0-9-]+[.]md)"/)
      link.download = name?.[1] ?? 'report.md'
      link.href = URL.createObjectURL(file)
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(link.href), 60000)
    } catch {
      setDownloadError(true)
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    setBusy(true)
    setError(false)
    try {
      const result = await fetch(path, { method: 'DELETE' })
      if (!result.ok && result.status !== 404) throw new Error()
      confirm.current?.close()
      onDeleted()
    } catch {
      setBusy(false)
      setError(true)
    }
  }

  return <div className="report-files">
    <LocalCopy key={report.id + ":" + report.attempt} report={report} />
    {report.markdown?.trim() && <button disabled={busy} onClick={download}>Download Markdown</button>}
    {downloadError && <p role="alert">Could not download this report. Please try again.</p>}
    {!inProgress(report) && <button className="secondary" disabled={busy} onClick={() => confirm.current?.showModal()}>
      Delete report
    </button>}
    <dialog ref={confirm} aria-labelledby="delete-title" className="scope-dialog"
      onCancel={event => { if (busy) event.preventDefault() }}>
      <h2 id="delete-title">Delete this report?</h2>
      <p>Remove “{report.keyword}” from {new Date(report.created_at).toLocaleString()}?
        This permanently deletes this report and its saved evidence from history.
        Downloaded copies and Library PDFs stay where they are.</p>
      {error && <p role="alert">Could not delete the report. Check its status and try again.</p>}
      <div className="dialog-actions">
        <button className="secondary" disabled={busy} onClick={() => confirm.current?.close()}>Cancel</button>
        <button disabled={busy} onClick={remove}>Delete from history</button>
      </div>
    </dialog>
  </div>
}

export default function Reports({ initial }: { initial: string | null }) {
  const [jobs, setJobs] = useState<Job[]>([])
  const [selected, select] = useState(initial)
  const [report, setReport] = useState<Report | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  const [revision, refresh] = useState(0)
  const [filters, setFilters] = useState(empty)
  const [page, setPage] = useState(1)
  const [pages, setPages] = useState(1)
  const lastRow = useRef<HTMLButtonElement | null>(null)
  const scroll = useRef(0)
  const list = useRef<HTMLDivElement>(null)
  const back = useRef<HTMLButtonElement>(null)
  const invalid = !!filters.date_to && filters.date_from > filters.date_to
  const filtered = Object.values(filters).some(Boolean)

  function change(values: Partial<typeof empty>, next = 1) {
    setFilters({ ...filters, ...values })
    select(null)
    setReport(null)
    setPage(next)
    setJobs([])
    setLoading(true)
    setError(false)
    if (list.current) list.current.scrollTop = 0
  }

  function goBack() {
    select(null)
    requestAnimationFrame(() => {
      lastRow.current?.focus({ preventScroll: true })
      window.scrollTo(0, scroll.current)
    })
  }

  useEffect(() => {
    if (invalid) return
    const controller = new AbortController()
    const { signal } = controller
    let timer: number | undefined
    async function load() {
      try {
        const params = new URLSearchParams()
        for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value)
        if (page > 1) params.set('page', String(page))
        const options = { signal, cache: 'no-store' as const }
        const response = await fetch('/api/reports' + (params.size ? '?' + params : ''), options)
        if (!response.ok) throw new Error()
        const history: Job[] = await response.json()
        const count = Number(response.headers.get('X-Total-Count') ?? history.length)
        const last = Math.max(1, Math.ceil(count / 10))
        if (signal.aborted) return
        if (page > last) { setPage(last); return }
        const id = selected ?? history[0]?.id
        let current: Report | null = null
        if (id) {
          const detail = await fetch('/api/reports/' + id, options)
          if (detail.status === 404 && selected && !signal.aborted) { select(null); return }
          if (!detail.ok) throw new Error()
          current = await detail.json()
        }
        if (signal.aborted) return
        setPages(last)
        setLoading(false)
        setJobs(history)
        setReport(current)
        setError(false)
        if (history.some(inProgress) || (current && inProgress(current))) {
          timer = window.setTimeout(load, 1500)
        }
      } catch {
        if (!signal.aborted) setError(true)
      }
    }
    void load()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [selected, revision, filters, page, invalid])

  useEffect(() => {
    if (selected && report?.id === selected && window.matchMedia('(max-width: 740px)').matches) {
      back.current?.focus()
      back.current?.scrollIntoView({ block: 'start' })
    }
  }, [selected, report?.id])

  const preview = report?.markdown ?? (report?.status === 'no_matches'
    ? report.diagnostic ?? 'No matches. Page coverage was not recorded for this search.'
    : null)
  return (
    <section className={'reports' + (selected ? ' detail-open' : '')} aria-label="Research history">
      {error && <p role="alert">Could not load reports. <button onClick={() => refresh(revision + 1)}>Retry</button></p>}
      <div className="archive">
        <h2>Research reports</h2>
        <div className="archive-filters">
          <label>Search reports<input type="search" maxLength={200} placeholder="Keywords"
            value={filters.q} onChange={e => change({ q: e.target.value })} /></label>
          <div className="archive-dates">
            <label>From (UTC)<input type="date" value={filters.date_from}
              onChange={e => change({ date_from: e.target.value })} /></label>
            <label>To (UTC)<input type="date" value={filters.date_to}
              onChange={e => change({ date_to: e.target.value })} /></label>
          </div>
          <label>Report status<select value={filters.status} onChange={e => change({ status: e.target.value })}>
            <option value="">All statuses</option>
            {Object.entries(labels).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
          </select></label>
          {filtered && <button className="secondary" onClick={() => change(empty)}>Clear filters</button>}
        </div>
        {invalid ? <p role="alert">Choose an end date on or after the start date.</p>
          : loading && !error ? <p role="status">Loading reports…</p>
          : !jobs.length && !error && <p role="status">{filtered ? 'No reports match these filters.'
            : 'No reports yet. Start a keyword search in Ask your documents.'}</p>}
        <div className="history" ref={list}>
          {jobs.map(job => (
            <button key={job.id} aria-pressed={report?.id === job.id} onClick={event => {
              lastRow.current = event.currentTarget
              scroll.current = window.scrollY
              if (job.id !== report?.id) setReport(null)
              select(job.id)
            }}>
              {job.keyword}
              <small>{job.version && <>Version {job.version} · </>}{labels[job.status]} · {language(job)}</small>
              <small>{new Date(job.created_at).toLocaleString()}</small>
            </button>
          ))}
        </div>
        {!!jobs.length && <div className="archive-pages">
          <button className="secondary" aria-label="Previous page" disabled={page === 1}
            onClick={() => change({}, page - 1)}>←</button>
          <span>Page {page} of {pages}</span>
          <button className="secondary" aria-label="Next page" disabled={page >= pages}
            onClick={() => change({}, page + 1)}>→</button>
        </div>}
      </div>
      <div className="report-pane">
        <button className="secondary archive-back" ref={back} onClick={goBack}>Back to reports</button>
        {report && <article>
          <h2>{report.keyword}{report.version && <> · Version {report.version}</>}</h2>
          <p role="status">{labels[report.status]} · {language(report)} · {new Date(report.created_at).toLocaleString()}</p>
          {report.total_count != null && report.completed_count != null && (
            <div>
              <p>{report.stage} · {report.completed_count} of {report.total_count} stages complete</p>
              {inProgress(report) && <progress aria-label="Report stages" value={report.completed_count}
                max={report.total_count} />}
            </div>
          )}
          <ReportFiles key={'files-' + report.id} report={report} onDeleted={() => {
            change({}, page)
            refresh(value => value + 1)
          }} />
          <p>Request ID: <code>{report.request_id}</code></p>
          {(report.status === 'queued' || report.status === 'running') && <p>You can keep asking questions while this report is prepared.</p>}
          {!report.markdown && (
            <ul>{report.scope.map(doc => (
              <li key={doc.document_id}>{doc.filename} #{doc.document_id}</li>
            ))}</ul>
          )}
          <RunManifest key={report.id} {...report} />
          <ReportUsage key={[report.id, report.status, report.attempt, report.cancel_requested].join(':')} report={report} refresh={() => refresh(value => value + 1)} />
          {['failed', 'partial', 'cancelled'].includes(report.status) && report.diagnostic && (
            <div role="alert">{report.diagnostic}</div>
          )}
          {preview && (
            <Markdown skipHtml components={components} allowedElements={['h1', 'h2', 'h3', 'p', 'pre', 'code', 'a']}>
              {preview}
            </Markdown>
          )}
        </article>}
      </div>
    </section>
  )
}
