import { useState } from 'react'
import type { SubmitEvent } from 'react'

import { formatResponseError } from './requestError'

type UploadState =
  | { status: 'idle' | 'uploading' }
  | { status: 'ready'; filename: string }
  | { status: 'error'; message: string }

export default function UploadPdf({ onUploaded }: { onUploaded: () => void }) {
    const [upload, setUpload] = useState<UploadState>({ status: 'idle' })

  async function handleUpload(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()

    const formData = new FormData(event.currentTarget)
    const useOcr = formData.has('ocr')
    formData.set('ocr', useOcr ? 'true' : 'false')
    setUpload({ status: 'uploading' })

    try {
      const response = await fetch('/api/documents/upload', {
        method: 'POST',
        body: formData,
      })
      const data = await response.json().catch(() => null)

      if (!response.ok) {
        const detail = typeof data?.detail === 'string'
          ? data.detail
          : `Upload failed (HTTP ${response.status}).`
        const hint = detail === 'PDF has no extractable text' && !useOcr
          ? ' If this PDF is scanned, enable OCR and try again.'
          : ''
        throw new Error(formatResponseError(response, detail + hint))
      }

      if (data?.status !== 'ready' || typeof data.filename !== 'string') {
        throw new Error('The server did not confirm that the PDF is ready.')
      }

      setUpload({ status: 'ready', filename: data.filename })
      onUploaded()
    } catch (error) {
      setUpload({
        status: 'error',
        message: error instanceof Error ? error.message : 'Upload failed.',
      })
    }
  }
  return (
    <form onSubmit={handleUpload}>
      <fieldset disabled={upload.status === 'uploading'}>
        <legend>Upload PDF</legend>

        <p>
          <label htmlFor="pdf-file">PDF file </label>
          <input
            id="pdf-file"
            name="file"
            type="file"
            accept=".pdf,application/pdf"
            required
          />
        </p>

        <p>
          <label>
            <input name="ocr" type="checkbox" />
            Use OCR for scanned pages
          </label>
        </p>

        <button type="submit">Upload</button>
      </fieldset>
      <p role="status">
        {upload.status === 'uploading' ? 'Uploading and indexing…' : null}
        {upload.status === 'ready' ? `${upload.filename} is ready.` : null}
      </p>
      {upload.status === 'error' ? <p role="alert">{upload.message}</p> : null}
    </form>
  )
}