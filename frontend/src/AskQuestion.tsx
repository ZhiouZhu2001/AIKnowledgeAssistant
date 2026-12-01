import { useState } from 'react'
import type { SubmitEvent } from 'react'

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
          : `Question failed (HTTP ${response.status}).`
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
  return (
    <form onSubmit={handleAsk}>
      <fieldset disabled={ask.status === 'asking'}>
        <legend>Ask a question</legend>

        <p><label htmlFor="question">Question</label></p>
        <textarea id="question" name="question" rows={3} maxLength={2000} required />

        <p><button type="submit">Ask</button></p>
      </fieldset>
          <p role="status">
        {ask.status === 'asking' ? 'Searching the PDFs…' : null}
        {ask.status === 'done' ? ask.result.answer : null}
      </p>
      {ask.status === 'error' ? <p role="alert">{ask.message}</p> : null}
      {ask.status === 'done' && ask.result.citations.length > 0 ? (
        <section>
          <h2>Sources</h2>
          <ul>
            {ask.result.citations.map((citation, index) => (
              <li key={`${citation.chunk_id}-${index}`}>
                {citation.filename} · Page {citation.page_number}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </form>
  )
}