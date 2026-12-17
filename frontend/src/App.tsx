import { useState } from 'react'

import './App.css'
import KeywordResearch from './KeywordResearch'
import Reports from './Reports'
import AskQuestion from './AskQuestion'
import DocumentList from './DocumentList'
import { useLibrary } from './useLibrary'
import UploadPdf from './UploadPdf'

const healthLabels = {
  idle: '',
  checking: 'Checking…',
  healthy: 'Backend is healthy.',
  error: 'Could not connect to the backend.',
}

function App() {
  const [health, setHealth] = useState<keyof typeof healthLabels>('idle')
  const library = useLibrary()
  const [showReports, setShowReports] = useState(false)
  const [reportId, setReportId] = useState<string | null>(null)

  async function checkHealth() {
    setHealth('checking')
    try {
      const response = await fetch('/api/health')
      const data = response.ok ? await response.json() : null
      setHealth(data?.status === 'healthy' ? 'healthy' : 'error')
    } catch {
      setHealth('error')
    }
  }

  return (
    <>
      <header className="mast">
        <div className="page-width brand">
          <span className="brand-mark" aria-hidden="true" />
          AI Knowledge Assistant
        </div>
      </header>

      <main>
        <section className="intro" aria-labelledby="room-heading">
          <div className="page-width intro-inner">
            <h1 id="room-heading">Reading room</h1>
            <p>Ask a question and trace the answer back to your PDFs.</p>
          </div>
          <div className="folio" aria-hidden="true">
            <span className="folio-sheet" />
            <span className="folio-sheet" />
            <span className="folio-sheet" />
            <span className="folio-sheet" />
            <span className="folio-sheet" />
            <span className="folio-bookmark" />
          </div>
        </section>

        <nav className="page-width room-nav" aria-label="Reading room">
          <button aria-pressed={!showReports} onClick={() => { setReportId(null); setShowReports(false) }}>Ask your documents</button>
          <button aria-pressed={showReports} onClick={() => setShowReports(true)}>Research reports</button>
        </nav>
        {showReports && <div className="page-width"><Reports initial={reportId} /></div>}
        <div className="page-width workspace" hidden={showReports}>
          <section className="question-panel" aria-label="PDF questions">
            <AskQuestion
              selection={library.selection}
              onConflict={library.refresh}
              blocked={library.blocked}
            />
            <KeywordResearch library={library} onSubmitted={id => {
              setReportId(id)
              setShowReports(true)
            }} />
          </section>
          <aside className="library-panel" aria-labelledby="library-heading">
            <DocumentList library={library} />
            <details className="add-pdf">
              <summary>Add a PDF</summary>
              <UploadPdf onUploaded={library.refresh} />
            </details>
          </aside>
        </div>
      </main>

      <footer className="page-width connection">
        <button type="button" onClick={checkHealth} disabled={health === 'checking'}>
          Check connection
        </button>
        <span role="status">{healthLabels[health]}</span>
      </footer>
    </>
  )
}

export default App
