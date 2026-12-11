import { useState } from 'react'
import type { SubmitEvent } from 'react'

import FileBrowser from './FileBrowser'
import { formatResponseError } from './requestError'

type AskResponse = {
  status: 'answered' | 'empty_knowledge_base' | 'insufficient_evidence'
  answer: string
  citations: { chunk_id: number; filename: string; page_number: number }[]
}

type AskState =
  | { status: 'idle' | 'asking' }
  | { status: 'done'; result: AskResponse }
  | { status: 'error'; message: string }

function groupCitations(citations: AskResponse['citations']) {
  const pagesByFile = new Map<string, Set<number>>()
  for (const { filename, page_number } of citations) {
    const pages = pagesByFile.get(filename) ?? new Set<number>()
    pages.add(page_number)
    pagesByFile.set(filename, pages)
  }
  return Array.from(pagesByFile, ([name, pages]) => {
    const pageNumbers = [...pages].sort((a, b) => a - b)
    const label = pageNumbers.length === 1 ? 'Page' : 'Pages'
    return { id: name, name, detail: label + ' ' + pageNumbers.join(', ') }
  })
}

export default function AskQuestion() {
  const [ask, setAsk] = useState<AskState>({ status: 'idle' })

  async function handleAsk(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()

    const question = String(new FormData(event.currentTarget).get('question') ?? '').trim()
    if (!question) {
      setAsk({ status: 'error', message: 'Enter a question.' })
      return
    }

    setAsk({ status: 'asking' })

    try {
      const response = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question }),
      })
      const data = await response.json().catch(() => null)

      if (!response.ok) {
        const message = typeof data?.detail === 'string'
          ? data.detail
          : 'Question failed (HTTP ' + response.status + ').'
        throw new Error(formatResponseError(response, message))
      }

      if (typeof data?.answer !== 'string' || !Array.isArray(data.citations)) {
        throw new Error('The server returned an unexpected answer.')
      }

      setAsk({ status: 'done', result: data })
    } catch (error) {
      setAsk({
        status: 'error',
        message: error instanceof Error ? error.message : 'Question failed.',
      })
    }
  }

  const result = ask.status === 'done' ? ask.result : null
  const sources = result?.status === 'answered' ? groupCitations(result.citations) : []

  return (
    <>
      <form onSubmit={handleAsk}>
        <fieldset disabled={ask.status === 'asking'}>
          <legend>Ask your documents</legend>
          <textarea
            aria-label="Question"
            placeholder="What would you like to find in your PDFs?"
            id="question"
            name="question"
            rows={3}
            maxLength={2000}
            required
          />
          <button type="submit" className="ask-button">
            {ask.status === 'asking' ? 'Searching…' : 'Ask question'}
          </button>
        </fieldset>
      </form>
      <div className="answer-region" role="status">
        {ask.status === 'asking' && <p className="answer-note">Searching the PDFs…</p>}
        {result && (
          <>
            <h2 className="answer-title">Answer</h2>
            <p className="answer">{result.answer}</p>
          </>
        )}
      </div>
      {ask.status === 'error' && <p role="alert">{ask.message}</p>}
      {sources.length > 0 && (
        <details className="sources">
          <summary>Sources <span className="count">{sources.length}</span></summary>
          <FileBrowser rows={sources} label="Find a cited file" />
        </details>
      )}
    </>
  )
}
