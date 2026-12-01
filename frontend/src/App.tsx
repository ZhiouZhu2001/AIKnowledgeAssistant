import { useState } from 'react'

import './App.css'
import UploadPdf from './UploadPdf'
import AskQuestion from './AskQuestion'
import DocumentList from './DocumentList'

const healthLabels = {
  idle: 'not checked',
  checking: 'checking...',
  healthy: 'backend is healthy',
  error: 'backend is not healthy',
}


function App() {
  const [health, setHealth] = useState<keyof typeof healthLabels>('idle')
  const [revision, setRevision] = useState(0)
  async function checkHealth() {
    setHealth('checking')
    try {
      const response = await fetch('/api/health')
      if (!response.ok) {
        setHealth('error')
        return
      }
      const data = await response.json()
      setHealth(data?.status === 'healthy' ? 'healthy' : 'error')
    } catch (error) {
      setHealth('error')
    }
  }

  return (
    <main id="center">
      <h1>AI Knowledge Assistant</h1>
      <UploadPdf onUploaded={() => setRevision((value) => value + 1)} />
      <DocumentList revision={revision} />
      <AskQuestion />
      <button
        type="button"
        className="counter"
        onClick={checkHealth}
        disabled={health === 'checking'}
      >
        Check backend health
      </button>
      <p role="status">{healthLabels[health]}</p>
    </main>
  )
}

export default App
