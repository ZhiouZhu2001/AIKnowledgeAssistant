import { useState } from 'react'

type FileRow = { id: string | number; name: string; detail?: string }

const PAGE_SIZE = 5

export default function FileBrowser({ rows, label }: { rows: FileRow[]; label: string }) {
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)

  const search = query.trim().toLowerCase()
  const matchingRows = rows.filter((row) => row.name.toLowerCase().includes(search))
  const pageCount = Math.ceil(matchingRows.length / PAGE_SIZE)
  const currentPage = Math.min(page, Math.max(1, pageCount))
  const firstIndex = (currentPage - 1) * PAGE_SIZE
  const visibleRows = matchingRows.slice(firstIndex, firstIndex + PAGE_SIZE)

  return (
    <div className="file-browser">
      {(rows.length > PAGE_SIZE || query !== '') && (
        <input
          type="search"
          aria-label={label}
          placeholder={label}
          value={query}
          onChange={(event) => {
            setQuery(event.target.value)
            setPage(1)
          }}
        />
      )}
      {visibleRows.length > 0 ? (
        <ul className="files" role="list">
          {visibleRows.map((row) => (
            <li key={row.id}>
              <span className="file-icon" aria-hidden="true" />
              <div>
                {row.name}
                {row.detail && <small>{row.detail}</small>}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p role="status">No matching files.</p>
      )}
      {pageCount > 1 && (
        <div className="pager">
          <button type="button" aria-label="Previous page" disabled={currentPage === 1}
            onClick={() => setPage(currentPage - 1)}>‹</button>
          <span role="status">Page {currentPage} of {pageCount}</span>
          <button type="button" aria-label="Next page" disabled={currentPage === pageCount}
            onClick={() => setPage(currentPage + 1)}>›</button>
        </div>
      )}
    </div>
  )
}
