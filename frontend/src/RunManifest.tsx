type DocumentSource = {
  document_id: number
  filename: string
  content_sha256: string
  revision: string
}
type Span = {
  page: number
  source: string
  chunk_index: number
  start: number | null
  end: number | null
}
export type Snapshot = {
  manifest?: {
    terms: string[]
    expansions?: { label: string; phrase: string; language?: string }[]
    language: string
    resolved_language?: string
    generated_at?: string
    scope: DocumentSource[]
    mode: string
    thresholds: Record<string, number>
    models: Record<string, { name: string; revision: string }>
    prompts: Record<string, string>
    rules: Record<string, string>
  } | null
  evidence?: {
    reference: number
    document_id: number
    excerpt: string
    matches: Record<string, string[]>
    spans: Span[]
  }[] | null
}

function pairs(values: Record<string, string | number>) {
  return Object.entries(values).map(([name, value]) => name + ' ' + value).join(' · ')
}

export default function RunManifest({ manifest, evidence }: Snapshot) {
  if (!manifest) return null
  return <details className="run-manifest">
    <summary>Run manifest</summary>
    {manifest.generated_at && <p>Generated {new Date(manifest.generated_at).toLocaleString()}</p>}
    <p>Terms: {manifest.terms.join(', ')}</p>
    <p>Language: {manifest.language} → {manifest.resolved_language ?? 'unresolved'}</p>
    <p>Search: {manifest.mode} · {pairs(manifest.thresholds)}</p>
    <h3>Search phrases</h3>
    {manifest.expansions?.map((q, i) => <p key={i}>{q.label} → {q.phrase} ({q.language ?? 'unavailable'})</p>)}
    <h3>Models and revisions</h3>
    {Object.entries(manifest.models).map(([role, model]) =>
      <p key={role}>{role}: {model.name} · revision {model.revision}</p>)}
    <p>Prompt versions: {pairs(manifest.prompts)}</p>
    <p>Rule versions: {pairs(manifest.rules)}</p>
    <h3>Confirmed PDFs</h3>
    {manifest.scope.map(doc => <p key={doc.document_id}>
      <strong>#{doc.document_id} {doc.filename}</strong><br />
      Index: {doc.revision}<br />SHA-256: {doc.content_sha256}
    </p>)}
    {!!evidence?.length && <h3>Saved evidence</h3>}
    {evidence?.map(item => <section key={item.reference}>
      <strong>Reference {item.reference} · PDF #{item.document_id}</strong>
      {Object.entries(item.matches).map(([term, types]) => <p key={term}>{term}: {types.join(', ')}</p>)}
      {item.spans.map((span, i) => <p key={i}>
        Page {span.page} · {span.source === 'ocr' ? 'OCR' : 'Text'} · chunk {span.chunk_index}
        {span.start == null ? ' · offsets unavailable' : ' · characters [' + span.start + ', ' + span.end + ')'}
      </p>)}
      <pre>{item.excerpt}</pre>
    </section>)}
  </details>
}
