import { useEffect, useState } from 'react'
import { destination, picker, remember, manualCopy, copyState, type CopyState, type Output, type Destination } from './folder'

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
  const [copy, setCopy] = useState<CopyState>()
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    let revision = 0
    async function check() {
      const current = ++revision
      try {
        const state = await copyState(report)
        if (revision === current) setCopy(state)
      } catch {
        if (revision === current) setCopy({ status: 'Failed' })
      }
    }
    void check()
    window.addEventListener('local-export', check)
    return () => { revision++; window.removeEventListener('local-export', check) }
  }, [report])

  async function retry(target: Destination) {
    setSaving(true)
    try {
      await manualCopy(report, target)
    } catch {
      setCopy({ status: 'Failed', target })
    } finally {
      setSaving(false)
    }
  }

  if (!copy) return null
  const { target: folder, status } = copy
  return <div className="local-copy">
    <p>Local copy: {status}{status === 'Saved' && ' · ' + copy.filename}</p>
    {status === 'Failed' && <p>Check the connection, folder access and free space, or download the report.</p>}
    {folder && (status === 'Failed' || status === 'Pending') && <p>Current folder: {folder.handle.name}</p>}
    {folder && <button className="secondary" disabled={saving} onClick={() => retry(folder)}>
      {saving ? 'Saving…' : status === 'Not applicable' ? 'Save to ' + folder.handle.name : 'Save again'}
    </button>}
  </div>
}
