import FileBrowser from './FileBrowser'
import type { useLibrary } from './useLibrary'

export default function DocumentList({ library }: { library: ReturnType<typeof useLibrary> }) {
  const { list, selection, updateSelection: onChange, byId, stale } = library
  const rows = list.status === 'ready'
    ? list.documents.map(doc => ({ id: doc.document_id, name: doc.filename, doc }))
    : []
  const selected = new Set(selection.map(doc => doc.document_id))

  return (
    <>
      <h2 id="library-heading">
        Library {list.status === 'ready' && <span className="count">{rows.length}</span>}
      </h2>
      {list.status === 'loading' && <p role="status">Loading PDFs…</p>}
      {list.status === 'error' && (
        <p role="alert">{list.message} <button onClick={library.refresh}>Retry</button></p>
      )}
      {library.restoreError && (
        <p role="alert">Could not restore your selection. Choose PDFs or clear the selection to search the whole Library.</p>
      )}
      {library.storageError && <p role="alert">Could not save your selection in this browser.</p>}
      {stale.length > 0 && (
        <div className="scope-review" role="alert">
          <strong>Review your selection before asking.</strong>
          {stale.map(doc => {
            const updated = byId.get(doc.document_id)
            return (
              <div key={doc.document_id}>
                <p>{updated ? 'Changed' : 'Missing'}: {doc.filename} #{doc.document_id}</p>
                <button type="button" className="secondary" onClick={() => onChange(
                  updated ? selection.map(item => item === doc ? updated : item)
                    : selection.filter(item => item !== doc)
                )}>{updated ? 'Use updated PDF' : 'Remove missing PDF'}</button>
              </div>
            )
          })}
        </div>
      )}
      {list.status === 'ready' && (
        <FileBrowser label="Find a document" rows={rows}
          emptyMessage="Add your first PDF to start asking questions."
          renderTools={matches => (
            <div className="selection-tools">
              <span role="status">{selection.length} selected</span>
              <button type="button" disabled={matches.every(row => selected.has(row.id))}
                onClick={() => onChange([
                  ...selection, ...matches.filter(row => !selected.has(row.id)).map(row => row.doc),
                ])}>Select all</button>
              <button type="button" disabled={!selection.length && !library.restoreError}
                onClick={() => onChange([])}>Clear selection</button>
            </div>
          )}
          renderRow={({ id, name, doc }) => (
            <label className="pdf-choice">
              <input type="checkbox" checked={selected.has(id)}
                onChange={event => onChange(event.target.checked
                  ? [...selection, doc]
                  : selection.filter(item => item.document_id !== id))} />
              <span>{name} <small>#{id}</small></span>
            </label>
          )}
        />
      )}
    </>
  )
}
