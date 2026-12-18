import { watchReport } from './folder'
import { useState } from 'react'

type Counts = {
  input_tokens: number | null
  output_tokens: number | null
  embedding_tokens: number | null
  requests: number
  retries: number
  elapsed_ms: number | null
}

export type Accounting = {
  available_actions?: ('approve' | 'cancel' | 'retry')[]
  attempt?: number
  cancel_requested?: boolean
  mode?: string | null
  thresholds?: { similarity: number; relevance: number } | null
  judgments?: {
    id: number; term: string; document_id: number; pages: number[]; ocr: number[]
    match_types: string[]; relation: string; explanation: string; score: number
    accepted: boolean; retained: boolean
  }[] | null
  candidate_count?: number | null
  decision?: 'approved' | 'cancelled' | null
  projection?: { passage_tokens: number; review_tokens?: number; writing_requests?: number; additional_requests: number } | null
  usage?: {
    total: Counts
    stages: Record<string, Counts>
    estimated_cost: { currency: string; amount: number } | null
    rates_per_million?: { input_tokens: number; output_tokens: number; embedding_tokens: number } | null
  } | null
}

function Metrics({ counts }: { counts: Counts }) {
  const values = [
    ['Input tokens', counts.input_tokens], ['Output tokens', counts.output_tokens],
    ['Embedding tokens', counts.embedding_tokens], ['Requests', counts.requests],
    ['Retries', counts.retries], ['Elapsed', counts.elapsed_ms == null ? null : counts.elapsed_ms + ' ms'],
  ]
  return <dl>{values.map(([label, value]) => (
    <div key={label}><dt>{label}</dt><dd>{value ?? 'Unavailable'}</dd></div>
  ))}</dl>
}

type Props = {
  report: Accounting & { id: string; status: string }
  refresh: () => void
}

export default function ReportUsage({ report, refresh }: Props) {
  const { usage, projection, candidate_count: count } = report
  const cost = usage?.estimated_cost
  const rates = usage?.rates_per_million
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)

  const active = report.status === 'running' || report.status === 'queued'
  const actions = report.available_actions ?? []
  const retryable = actions.includes('retry')

  async function decide(action: 'approve' | 'cancel' | 'retry') {
    setBusy(true)
    setError(false)
    try {
      const version = report.status === 'awaiting_approval' ? '' : '?attempt=' + (report.attempt ?? 0)
      const result = await fetch('/api/reports/' + report.id + '/' + action + version, { method: 'POST' })
      if (!result.ok) throw new Error()
      if (action !== 'cancel') {
        const updated = await result.json()
        void watchReport(report.id, updated.attempt ?? report.attempt ?? 0)
      }
      refresh()
    } catch {
      setError(true)
      setBusy(false)
    }
  }

  return <section className="report-usage" aria-label="Report usage">
    {active && (report.cancel_requested
      ? <p>Stopping after the current request. Completed findings will be kept.</p>
      : actions.includes('cancel') && <button disabled={busy} className="secondary" onClick={() => decide('cancel')}>Cancel report</button>)}
    {retryable && <div>
      <p>Completed work is kept. New model requests may incur charges.</p>
      <button disabled={busy} onClick={() => decide('retry')}>Retry unfinished work</button>
    </div>}
    {(active || retryable) && error && <p role="alert">Could not update this report. Refresh and try again.</p>}
    {report.mode && report.thresholds && <div>
      <strong>{report.mode[0].toUpperCase() + report.mode.slice(1)} mode</strong>
      <p>Minimum similarity {report.thresholds.similarity} / Minimum relevance {report.thresholds.relevance}</p>
    </div>}
    {report.judgments?.length ? <details className="judgments">
      <summary>Relevance decisions ({report.judgments.length})</summary>
      {report.judgments.map(item => (
        <div key={item.id + ':' + item.term}>
          <strong>{item.term} / PDF #{item.document_id} / Pages {item.pages.join(', ')}</strong>
          <p>{item.match_types.join(', ')}{item.ocr.length ? ' / OCR on ' + item.ocr.join(', ') : ''}</p>
          <p>{item.accepted ? 'Accepted' : item.retained ? 'Rejected for semantic search, kept by another match' : 'Rejected'}
            {' / '}{item.relation} ({item.score})</p>
          <p>{item.explanation}</p>
        </div>
      ))}
    </details> : null}
    {count != null && <strong>{count} distinct {count === 1 ? 'passage' : 'passages'}</strong>}
    {projection && <div className="projection">
      <h3>Projected additional work</h3>
      <p>About {projection.passage_tokens} passage tokens at four characters per token.
        {projection.additional_requests > 0
          ? ' OpenAI may use up to ' + projection.additional_requests +
            ' additional requests before retries, including ' + (projection.writing_requests ?? 0) +
            ' for summaries and citation checks.'
          : ' No additional model requests are planned.'}</p>
    </div>}
    {usage ? <>
      <h3>Recorded usage</h3>
      <Metrics counts={usage.total} />
      {cost && rates ? <p>Estimated cost {cost.currency} {cost.amount}. Rates per million tokens
        in {cost.currency} for input, output and embeddings are {rates.input_tokens}, {rates.output_tokens}
        {' '}and {rates.embedding_tokens} respectively.</p> : <p>Estimated cost unavailable</p>}
      <details>
        <summary>Usage by stage</summary>
        {Object.entries(usage.stages).map(([name, counts]) =>
          <div key={name}><h3>{name}</h3><Metrics counts={counts} /></div>)}
      </details>
    </> : <p>Recorded usage unavailable</p>}
    {report.decision && <p>Decision recorded as {report.decision}.</p>}
    {actions.includes('approve') && projection && <>
      <p>More than 100 passages matched. Approve to continue or cancel this report.</p>
      <div className="decision-actions">
        <button disabled={busy} onClick={() => decide('approve')}>Approve</button>
        <button disabled={busy} className="secondary" onClick={() => decide('cancel')}>Cancel report</button>
      </div>
      {error && <p role="alert">Could not confirm your decision. Check the report status and try again.</p>}
    </>}
  </section>
}
