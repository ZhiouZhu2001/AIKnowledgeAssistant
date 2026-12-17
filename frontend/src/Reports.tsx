import RunManifest, { type Snapshot } from './RunManifest'
import ReportUsage, { type Accounting } from './ReportUsage'
import { useEffect, useState } from 'react'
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

async function read<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch('/api/reports' + path, { signal, cache: 'no-store' })
  if (!response.ok) throw new Error('Could not load reports.')
  return response.json()
}

export default function Reports({ initial }: { initial: string | null }) {
  const [jobs, setJobs] = useState<Job[]>([])
  const [selected, select] = useState(initial)
  const [report, setReport] = useState<Report | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  const [revision, refresh] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let timer: number | undefined
    async function load() {
      try {
        const history = await read<Job[]>('', signal)
        const id = selected ?? history[0]?.id
        const current = id ? await read<Report>('/' + id, signal) : null
        if (signal.aborted) return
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
  }, [selected, revision])

  if (error) return <p role="alert">Could not load reports. <button onClick={() => refresh(revision + 1)}>Retry</button></p>
  if (loading) return <p role="status">Loading reports…</p>
  if (!report) return <p role="status">No reports yet. Start a keyword search in Ask your documents.</p>
  const preview = report.markdown ?? (report.status === 'no_matches'
    ? report.diagnostic ?? 'No matches. Page coverage was not recorded for this search.'
    : null)
  return (
    <section className="reports" aria-label="Research history">
      <div className="history">
        <h2>Research reports</h2>
        {jobs.map(job => (
          <button key={job.id} aria-pressed={report.id === job.id} onClick={() => select(job.id)}>
            {job.keyword}
            <small>{job.version && <>Version {job.version} · </>}{labels[job.status]} · {new Date(job.created_at).toLocaleString()}</small>
          </button>
        ))}
      </div>
      <article>
        <h2>{report.keyword}{report.version && <> · Version {report.version}</>}</h2>
        <p role="status">{labels[report.status]} · {new Date(report.created_at).toLocaleString()}</p>
        {report.total_count != null && report.completed_count != null && (
          <div>
            <p>{report.stage} · {report.completed_count} of {report.total_count} stages complete</p>
            {inProgress(report) && <progress aria-label="Report stages" value={report.completed_count}
              max={report.total_count} />}
          </div>
        )}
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
      </article>
    </section>
  )
}
