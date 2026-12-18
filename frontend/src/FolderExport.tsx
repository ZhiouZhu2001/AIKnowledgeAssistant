import { useEffect, useState } from 'react'
import { destination, picker, remember, saveCopy, receipt, running, type Output, type Destination } from './folder'

export function FolderChoice() {
  const [folder, setFolder] = useState<Destination | null>(null)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState(false)

  useEffect(() => {
    if (!picker) return
    let active = true
    destination().then(value => {
      if (active) setFolder(value ?? null)
    }).catch(() => { if (active) setError(true) })
      .finally(() => { if (active) setBusy(false) })
    return () => { active = false }
  }, [])

  async function change(clear: boolean) {
    if (!picker) return
    setBusy(true)
    setError(false)
    try {
      const next = clear ? null : { handle: await picker({ mode: 'readwrite' }), token: crypto.randomUUID() }
      await remember(next)
      setFolder(next)
    } catch (reason) {
      if (!(reason instanceof DOMException && reason.name === 'AbortError')) setError(true)
    } finally {
      setBusy(false)
    }
  }

  return <div className="folder-choice">
    {picker ? <>
      <button type="button" className="secondary" disabled={busy} onClick={() => change(false)}>
        {folder ? 'Change folder' : 'Choose folder'}
      </button>
      {folder && <button type="button" className="secondary" disabled={busy} onClick={() => change(true)}>
        Clear folder
      </button>}
      <p>{folder ? 'Auto-save to ' + folder.handle.name : 'Optional · save new Markdown reports on this device.'}</p>
      {error && <p role="alert">Folder unavailable. Check access or use Download Markdown.</p>}
    </> : <p>Folder saving is unavailable in this browser. Use Download Markdown in Research reports.</p>}
  </div>
}

export function LocalCopy({ report }: { report: Output }) {
  const [folder, setFolder] = useState<Destination>()
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState('')
  useEffect(() => {
    let active = true
    async function check() {
      if (!picker) { setMessage('Not applicable'); return }
      try {
        const folder = await destination()
        const previous = await receipt(report)
        if (!active) return
        setFolder(folder)
        if (!running(report) && !report.markdown?.trim()) setMessage('Not applicable')
        else if (previous?.status === 'Saved') setMessage('Saved · ' + previous.filename)
        else if (previous?.status === 'Failed') setMessage('Failed')
        else setMessage(previous?.status === 'Pending' && folder ? 'Pending' : 'Not applicable')
      } catch {
        if (active) setMessage('Failed')
      }
    }
    void check()
    window.addEventListener('local-export', check)
    return () => { active = false; window.removeEventListener('local-export', check) }
  }, [report])
  async function retry(target: Destination) {
    setSaving(true)
    try {
      if (await target.handle.requestPermission({ mode: 'readwrite' }) !== 'granted') throw new Error()
      await saveCopy(report, target)
    } catch {
      setMessage('Failed')
    } finally {
      setSaving(false)
    }
  }

  if (!message) return null
  return <div className="local-copy">
    <p>Local copy: {message}</p>
    {message === 'Failed' && <p>Check the selected folder, access and free space, or download the report.</p>}
    {folder && (message === 'Failed' || message === 'Pending') && <p>Current folder: {folder.handle.name}</p>}
    {folder && !running(report) && report.markdown?.trim() && !message.startsWith('Saved') &&
      <button className="secondary" disabled={saving} onClick={() => retry(folder)}>
        {saving ? 'Saving…' : message === 'Not applicable' ? 'Save to ' + folder.handle.name : 'Save again'}
      </button>}
  </div>
}
