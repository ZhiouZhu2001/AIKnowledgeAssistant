export type Directory = FileSystemDirectoryHandle & {
  queryPermission(options: { mode: 'readwrite' }): Promise<PermissionState>
  requestPermission(options: { mode: 'readwrite' }): Promise<PermissionState>
}
export type Destination = { handle: Directory; token: string }
export const picker = (window as Window & {
  showDirectoryPicker?: (options: { mode: 'readwrite' }) => Promise<Directory>
}).showDirectoryPicker?.bind(window)

// Directory handles are structured-cloneable in IndexedDB. Never send them to the API.
function store<T>(mode: IDBTransactionMode, action: (table: IDBObjectStore) => IDBRequest<T>) {
  return new Promise<T>((resolve, reject) => {
    const open = indexedDB.open('research-exports', 1)
    open.onupgradeneeded = () => open.result.createObjectStore('local')
    open.onerror = () => reject(open.error)
    open.onsuccess = () => {
      const db = open.result
      try {
        const tx = db.transaction('local', mode)
        const request = action(tx.objectStore('local'))
        tx.oncomplete = () => resolve(request.result)
        tx.onabort = () => reject(tx.error)
      } catch (reason) {
        reject(reason)
      } finally {
        db.close()
      }
    }
  })
}

export const destination = () => store<Destination | undefined>('readonly', table => table.get('folder'))
export const remember = (value: Destination | null) =>
  value ? store('readwrite', table => table.put(value, 'folder'))
    : store('readwrite', table => table.delete('folder'))

export type Output = {
  id: string
  attempt?: number
  status: string
  created_at: string
  keyword: string
  markdown: string | null
}

type Receipt = { status: 'Pending' | 'Saved' | 'Failed'; filename?: string }
type Identity = Pick<Output, 'id' | 'attempt'>
const receiptKey = (job: Identity) => 'copy:' + job.id + ':' + (job.attempt ?? 0)
const receipt = (job: Identity) => store<Receipt | undefined>('readonly', table => table.get(receiptKey(job)))
const running = (job: Output) => ['queued', 'running', 'awaiting_approval'].includes(job.status)

export type CopyState = {
  status: Receipt['status'] | 'Not applicable'
  filename?: string
  target?: Destination
}

export async function copyState(job: Output): Promise<CopyState> {
  if (!picker || (!running(job) && !job.markdown?.trim())) return { status: 'Not applicable' }
  const [target, previous] = await Promise.all([destination(), receipt(job)])
  if (previous?.status === 'Saved') return previous
  const status = previous?.status === 'Pending' && !target ? 'Not applicable' : previous?.status
  return { status: status ?? 'Not applicable', target: running(job) ? undefined : target }
}

export async function manualCopy(job: Output, target: Destination) {
  // Request access directly in the reader's click, before any storage work.
  if (await target.handle.requestPermission({ mode: 'readwrite' }) !== 'granted') throw new Error()
  await saveCopy(job, target)
}

function basename(job: Output) {
  const keyword = job.keyword.normalize('NFKC').replace(/[^\p{L}\p{N}]+/gu, '-')
    .slice(0, 60).replace(/^-|-$/g, '') || 'report'
  const stamp = new Date(job.created_at).toISOString().slice(0, 19).replace(/[-:]/g, '').replace('T', '_')
  return keyword + '_' + stamp + (job.status === 'completed' ? '' : '_partial')
}

async function write(folder: Directory, job: Output) {
  const base = basename(job)
  for (let i = 1; i <= 10000; i++) {
    const name = base + (i === 1 ? '' : '_' + i) + '.md'
    try {
      await folder.getFileHandle(name)
      continue
    } catch (reason) {
      if (!(reason instanceof DOMException)) throw reason
      if (reason.name === 'TypeMismatchError') continue
      if (reason.name !== 'NotFoundError') throw reason
    }
    const file = await folder.getFileHandle(name, { create: true })
    if ((await file.getFile()).size) continue
    const stream = await file.createWritable()
    try {
      await stream.write(job.markdown!)
      await stream.close()
      return name
    } catch (reason) {
      await stream.abort().catch(() => {})
      throw reason
    }
  }
  throw new Error('No unused filename available.')
}

async function saveCopy(job: Output, folder: Destination) {
  if (running(job) || !job.markdown?.trim()) return
  await navigator.locks.request('research-folder-write', async () => {
    if ((await receipt(job))?.status === 'Saved') return
    const current = await destination()
    let result: Receipt
    try {
      if (current?.token !== folder.token) throw new Error('Folder selection changed.')
      if (await folder.handle.queryPermission({ mode: 'readwrite' }) !== 'granted') throw new Error()
      result = { status: 'Saved', filename: await write(folder.handle, job) }
    } catch {
      result = { status: 'Failed' }
    }
    await store('readwrite', table => table.put(result, receiptKey(job)))
  })
  window.dispatchEvent(new Event('local-export'))
}

// Only jobs started here are automatic. Browsing history never schedules a write.
const watching = new Set<string>()
export async function watchReport(id: string, attempt = 0) {
  const key = receiptKey({ id, attempt })
  if (!picker || watching.has(key)) return
  watching.add(key)
  try {
    const folder = await destination()
    if (!folder) return
    const skip = await navigator.locks.request('research-folder-write', async () => {
      const previous = await receipt({ id, attempt })
      if (previous?.status === 'Saved') return true
      await store('readwrite', table => table.put({ status: 'Pending' }, key))
      return false
    })
    if (skip) return
    window.dispatchEvent(new Event('local-export'))
    while (true) {
      const response = await fetch('/api/reports/' + encodeURIComponent(id), { cache: 'no-store' })
      if (!response.ok) throw new Error()
      const job: Output = await response.json()
      if (job.id !== id || (job.attempt ?? 0) !== attempt) throw new Error()
      if (job.status === 'awaiting_approval') return
      if (!running(job)) {
        await saveCopy(job, folder)
        return
      }
      await new Promise(resolve => setTimeout(resolve, 1500))
    }
  } catch {
    // A manual save in another tab may have completed while the poll failed.
    try {
      await navigator.locks.request('research-folder-write', async () => {
        if ((await receipt({ id, attempt }))?.status === 'Pending') {
          await store('readwrite', table => table.put({ status: 'Failed' }, key))
        }
      })
    } catch {
      // Storage itself may be unavailable. The report remains downloadable.
    }
  } finally {
    watching.delete(key)
    window.dispatchEvent(new Event('local-export'))
  }
}
