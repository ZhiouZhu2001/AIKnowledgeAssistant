import { readFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'

const documents = [
  { document_id: 1, filename: 'Travel.pdf', revision: 'v1' },
  { document_id: 2, filename: 'Meals.pdf', revision: 'v2' },
]
const job = {
  id: 'report-a', keyword: 'hotel', status: 'queued', request_id: 'trace-1',
  created_at: '2026-01-03T11:00:00Z', scope: documents,
}

test('confirms the whole Library and reopens a safe report without losing a question', async ({ page }) => {
  const submitted: unknown[] = []
  let done = false
  await page.route('**/api/documents', route => route.fulfill({ json: documents }))
  await page.route('**/api/reports', route => {
    if (route.request().method() === 'POST') {
      submitted.push(route.request().postDataJSON())
      return route.fulfill({ status: 202, json: job })
    }
    return route.fulfill({ json: [{ ...job, status: done ? 'completed' : 'queued' }] })
  })
  await page.route('**/api/reports/report-a', route => {
    const status = done ? 'completed' : 'queued'
    done = true
    return route.fulfill({ json: {
      ...job, status, markdown: status === 'queued' ? null :
        '# Keyword research\n\n### Page 5\n\n    Original excerpt\n\n<img src=x>\n\n[bad](https://example.org)',
    } })
  })
  await page.goto('/')
  const question = page.getByLabel('Question', { exact: true })
  await question.fill('Keep this draft')
  await page.getByLabel('Keyword', { exact: true }).fill('hotel')
  await page.getByRole('button', { name: 'Generate report' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('entire Library')
  await expect(dialog).toContainText('Travel.pdf')
  await expect(dialog).toContainText('Meals.pdf')
  await dialog.getByRole('button', { name: 'Confirm' }).click()
  await expect(page.getByText('Original excerpt')).toBeVisible()
  expect(submitted).toEqual([{ language: 'auto', mode: 'balanced', keyword: 'hotel', document_revisions: { 1: 'v1', 2: 'v2' } }])
  await expect(page.locator('article img, article a')).toHaveCount(0)
  await page.getByRole('button', { name: 'Ask your documents' }).click()
  await expect(question).toHaveValue('Keep this draft')
  await page.reload()
  await page.getByRole('button', { name: 'Research reports' }).click()
  await expect(page.getByText('Original excerpt')).toBeVisible()
})


test('keeps selected scope on cancellation and distinguishes no matches from failure', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const submissions: unknown[] = []
  const empty = { ...job, scope: [documents[1]], status: 'no_matches', markdown: null }
  const failed = { ...empty, id: 'report-b', keyword: 'taxi', status: 'failed',
    diagnostic: 'Source changed. Review Meals.pdf.' }
  await page.route('**/api/documents', route => route.fulfill({ json: documents }))
  await page.route('**/api/reports', route => {
    if (route.request().method() === 'POST') {
      submissions.push(route.request().postDataJSON())
      return route.fulfill({ status: 202, json: job })
    }
    return route.fulfill({ json: [empty, failed] })
  })
  await page.route('**/api/reports/report-a', route => route.fulfill({ json: empty }))
  await page.route('**/api/reports/report-b', route => route.fulfill({ json: failed }))
  await page.goto('/')
  await page.getByRole('checkbox', { name: /Meals/ }).check()
  const generate = page.getByRole('button', { name: 'Generate report' })
  await page.getByLabel('Keyword', { exact: true }).fill('  ')
  await expect(generate).toBeDisabled()
  await page.getByLabel('Keyword', { exact: true }).fill('hotel')
  await generate.click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).not.toContainText('Travel.pdf')
  await dialog.getByText('Cancel').click()
  expect(submissions).toEqual([])
  await generate.click()
  await dialog.getByText('Confirm').click()
  const preview = page.getByRole('article')
  await expect(preview).toContainText('No matches')
  await expect(preview).toContainText('Meals.pdf')
  expect(submissions).toEqual([{ language: 'auto', mode: 'balanced', keyword: 'hotel', document_revisions: { 2: 'v2' } }])
  await page.getByText('Back to reports').click()
  await page.getByRole('button', { name: /taxi/ }).click()
  await expect(preview).toContainText('Source changed')
  await expect(preview).toContainText('trace-1')
})


test('ordinary questions still work while the report worker is busy', async ({ page }) => {
  await page.route('**/api/documents', route => route.fulfill({ json: documents }))
  await page.route('**/api/reports', route => route.fulfill({
    json: route.request().method() === 'POST' ? job : [job],
  }))
  await page.route('**/api/reports/report-a', route => route.fulfill({ json: job }))
  await page.route('**/api/ask', route => route.fulfill({ json: {
    status: 'answered', answer: 'Ordinary answer', citations: [],
  } }))
  await page.goto('/')
  await page.getByLabel('Keyword', { exact: true }).fill('hotel')
  await page.getByRole('button', { name: 'Generate report' }).click()
  await page.getByRole('dialog').getByText('Confirm').click()
  await expect(page.getByRole('article')).toContainText('Queued')
  await page.getByRole('button', { name: 'Ask your documents' }).click()
  await page.getByLabel('Question', { exact: true }).fill('What applies?')
  await page.getByRole('button', { name: 'Ask question' }).click()
  await expect(page.getByText('Ordinary answer')).toBeVisible()
  await page.getByRole('button', { name: 'Research reports' }).click()
  await expect(page.getByRole('article')).toContainText('Queued')
})


test('multi-keyword confirmation and preview link shared findings only once', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const requests: unknown[] = []
  const report = {
    ...job, keyword: 'Hotel allowance, Price, Breakfast', status: 'completed',
    markdown: [
      '## Keyword index', '### Keyword 1', '    Hotel allowance', 'Finding 1 · Literal match',
      '### Keyword 2', '    Price', 'Finding 1 · Related amount',
      '### Keyword 3', '    Breakfast', 'Finding 2 · Literal match',
      '## Matching excerpts (2)', '### Finding 1 · PDF #1 · Pages 1, 2 · OCR on 2 · Literal match',
      '    Travel.pdf\n    Hotel allowance is 500 euros.',
      '### Finding 2 · PDF #2 · Page 3 · Literal match', '    Meals.pdf\n    Breakfast is included.',
    ].join('\n\n'),
  }
  await page.route('**/api/documents', route => route.fulfill({ json: documents }))
  await page.route('**/api/reports', route => {
    if (route.request().method() === 'POST') {
      requests.push(route.request().postDataJSON())
      return route.fulfill({ status: 202, json: report })
    }
    return route.fulfill({ json: [report] })
  })
  await page.route('**/api/reports/report-a', route => route.fulfill({ json: report }))
  await page.goto('/')
  const field = page.getByLabel('Keyword', { exact: true })
  const generate = page.getByRole('button', { name: 'Generate report' })
  await field.fill(' ,,\n ,')
  await expect(generate).toBeDisabled()
  await field.fill('Hotel   allowance,\nPrice, hotel allowance\nBreakfast')
  await generate.click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('Hotel allowance, Price, Breakfast')
  await expect(dialog).toContainText('English and Spanish')
  await expect(dialog).toContainText('OpenAI')
  await expect(dialog).toContainText('charges')
  expect(requests).toEqual([])
  await dialog.getByText('Confirm').click()
  const preview = page.getByRole('article')
  await expect(preview).toContainText('Matching excerpts (2)')
  expect(requests).toEqual([{ language: 'auto', mode: 'balanced', keyword: report.keyword, document_revisions: { 1: 'v1', 2: 'v2' } }])
  await expect(preview.getByText(/500 euros/)).toHaveCount(1)
  await preview.getByRole('link', { name: 'Finding 1 · Related amount' }).click()
  await expect(preview.getByRole('heading', { name: /Finding 1 .*Pages 1, 2/ })).toBeFocused()
})


test('qualifies empty results with saved coverage gaps on mobile', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const empty = {
    ...job, status: 'no_matches', markdown: null,
    diagnostic: 'No matches in the 80 pages searched.\n\n## Retrieval coverage\n\n' +
      'Index coverage: 80% | Search coverage: 100%\n\n### PDF #1\n\nOCR disabled: 20',
  }
  await page.route('**/api/documents', route => route.fulfill({ json: [] }))
  await page.route('**/api/reports', route => route.fulfill({ json: [empty] }))
  await page.route('**/api/reports/report-a', route => route.fulfill({ json: empty }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Research reports' }).click()
  await page.getByRole('button', { name: /hotel/ }).click()
  const preview = page.getByRole('article')
  await expect(preview.getByRole('heading', { name: 'Retrieval coverage' })).toBeVisible()
  await expect(preview).toContainText('No matches in the 80 pages searched')
  await expect(preview).toContainText('Index coverage: 80% | Search coverage: 100%')
  await expect(preview).toContainText('OCR disabled: 20')
  await expect(preview).not.toContainText('in the indexed pages')
  expect(await page.evaluate('document.documentElement.scrollWidth')).toBeLessThanOrEqual(390)
})


test('reuses a submission key after a timeout but rotates it for a new report', async ({ page }) => {
  const keys: string[] = []
  await page.route('**/api/documents', route => route.fulfill({ json: documents }))
  await page.route('**/api/reports', route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: [job] })
    keys.push(route.request().headers()['idempotency-key'])
    if (keys.length === 1) return route.abort('timedout')
    return route.fulfill({ status: 202, json: job })
  })
  await page.route('**/api/reports/report-a', route => route.fulfill({ json: job }))
  async function submit() {
    await page.getByLabel('Keyword', { exact: true }).fill('hotel')
    await page.getByRole('button', { name: 'Generate report' }).click()
    await page.getByRole('dialog').getByText('Confirm').evaluate((button: { click(): void }) => {
      button.click()
      button.click()
    })
  }
  await page.goto('/')
  await submit()
  await expect(page.getByRole('alert')).toBeVisible()
  expect(keys).toHaveLength(1)
  expect(keys[0]).toBeTruthy()
  await page.reload()
  await submit()
  await expect(page.getByRole('article')).toContainText('Queued')
  expect(keys).toEqual([keys[0], keys[0]])
  await page.getByRole('button', { name: 'Ask your documents' }).click()
  await submit()
  await expect(page.getByRole('article')).toContainText('Queued')
  expect(keys).toHaveLength(3)
  expect(keys[2]).not.toBe(keys[0])
})


test('shows running progress and polls through completion', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const active = { ...job, status: 'running', stage: 'Searching PDFs', completed_count: 1, total_count: 3 }
  const pending = { ...job, id: 'report-b', keyword: 'taxi', status: 'awaiting_approval' }
  let current = active
  await page.route('**/api/documents', route => route.fulfill({ json: documents }))
  await page.route('**/api/reports', route => route.fulfill({ json: [current, pending] }))
  await page.route('**/api/reports/report-a', route => route.fulfill({ json: current }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Research reports' }).click()
  await expect(page.getByRole('button', { name: /taxi/ })).toContainText('Awaiting approval')
  await page.getByRole('button', { name: /hotel/ }).click()
  const preview = page.getByRole('article')
  await expect(preview).toContainText('Running')
  await expect(preview).toContainText('Searching PDFs')
  await expect(preview).toContainText('1 of 3')
  await expect(preview).toContainText('trace-1')
  current = { ...active, status: 'completed', stage: 'Finished', completed_count: 3 }
  await expect(preview).toContainText('3 of 3')
  await expect(preview).toContainText('Completed')
})


for (const action of ['approve', 'cancel']) {
  test('cost decision separates usage and estimates before ' + action, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    const counts = { input_tokens: 30, output_tokens: 12, embedding_tokens: 7,
      requests: 2, retries: 0, elapsed_ms: 52 }
    let status = 'awaiting_approval'
    const report = { ...job, available_actions: ['approve', 'cancel'], candidate_count: 101, markdown: null,
      projection: { passage_tokens: 3210, additional_requests: 0 },
      usage: { total: counts, stages: { Expansion: counts }, estimated_cost: null },
    }
    const calls: string[] = []
    await page.route('**/api/documents', route => route.fulfill({ json: documents }))
    await page.route('**/api/reports', route => route.fulfill({ json: [{ ...report, status }] }))
    await page.route('**/api/reports/report-a', route => route.fulfill({ json: { ...report, status } }))
    await page.route('**/api/reports/report-a/*', route => {
      calls.push(route.request().method() + ' ' + route.request().url().split('/').pop())
      status = action === 'approve' ? 'queued' : 'cancelled'
      return route.fulfill({ json: { status } })
    })
    await page.goto('/')
    await page.getByRole('button', { name: 'Research reports' }).click()
    await page.getByRole('button', { name: /hotel/ }).click()
    const preview = page.getByRole('article')
    await expect(preview).toContainText('101 distinct passages')
    await expect(preview).toContainText('3210')
    await expect(preview).toContainText('Recorded usage')
    await expect(preview).toContainText('Estimated cost unavailable')
    await preview.getByText('Usage by stage').click()
    await expect(preview).toContainText('Expansion')
    expect(calls).toEqual([])
    await preview.getByRole('button', { name: action === 'approve' ? 'Approve' : 'Cancel report' }).click()
    await expect(preview).toContainText(action === 'approve' ? 'Queued' : 'Cancelled')
    expect(calls).toEqual(['POST ' + action])
    expect(await page.evaluate('document.documentElement.scrollWidth')).toBeLessThanOrEqual(390)
  })
}


test('confirms search mode and shows safe relevance decisions on mobile', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const requests: unknown[] = []
  const report = {
    ...job, status: 'completed', mode: 'broad', thresholds: { similarity: 0.25, relevance: 0.45 },
    judgments: [{ id: 1, term: 'hotel', relation: 'exception', score: 0.72, accepted: true,
      retained: true, document_id: 1, pages: [4], ocr: [4], match_types: ['Semantic match'],
      explanation: 'A waiver applies. <img src=x>' }],
    markdown: '# Report',
  }
  await page.route('**/api/documents', route => route.fulfill({ json: documents }))
  await page.route('**/api/reports', route => {
    if (route.request().method() === 'POST') requests.push(route.request().postDataJSON())
    return route.fulfill({ json: route.request().method() === 'POST' ? report : [report] })
  })
  await page.route('**/api/reports/report-a', route => route.fulfill({ json: report }))
  await page.goto('/')
  const mode = page.getByLabel('Search mode')
  await expect(mode).toHaveValue('balanced')
  await mode.selectOption('broad')
  await page.getByLabel('Keyword', { exact: true }).fill('hotel')
  await page.getByRole('button', { name: 'Generate report' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('Broad')
  await expect(dialog).toContainText('PDF and OCR')
  await dialog.getByText('Confirm').click()
  const preview = page.getByRole('article')
  await expect(preview).toContainText('Broad')
  expect(requests[0]).toMatchObject({ mode: 'broad' })
  await expect(preview).toContainText('0.45')
  await preview.getByText(/Relevance decisions/).click()
  await expect(preview).toContainText('exception')
  await expect(preview).toContainText('A waiver applies.')
  await expect(preview.locator('img')).toHaveCount(0)
  expect(await page.evaluate('document.documentElement.scrollWidth')).toBeLessThanOrEqual(390)
})


test('selects Spanish and follows a cited summary to the original passage', async ({ page }) => {
  const submitted: unknown[] = []
  const report = { ...job, status: 'completed', report_language: 'es', markdown: [
    '## Resumen ejecutivo', 'Se incluye el desayuno. [Referencia 1](#referencia-1)',
    '### Hallazgo 1 · PDF #1 · Página 4', '    Travel.pdf\n    Breakfast is included.',
    '## Referencias', '### Referencia 1', 'Hallazgo 1 · PDF #1 · Página 4',
    '[Bad](https://bad.example)', '[Fake](#approve)', '<img src=x>',
  ].join('\n\n') }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.route('**/api/documents', route => route.fulfill({ json: documents }))
  await page.route('**/api/reports', route => {
    if (route.request().method() === 'POST') submitted.push(route.request().postDataJSON())
    return route.fulfill({ json: route.request().method() === 'POST' ? report : [report] })
  })
  await page.route('**/api/reports/report-a', route => route.fulfill({ json: report }))
  await page.goto('/')
  const language = page.getByLabel('Report language')
  await expect(language).toHaveValue('auto')
  await language.selectOption('es')
  await page.getByLabel('Keyword', { exact: true }).fill('breakfast')
  await page.getByRole('button', { name: 'Generate report' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('Report language: Spanish')
  await dialog.getByText('Confirm').click()
  const preview = page.getByRole('article')
  await preview.getByRole('link', { name: 'Referencia 1' }).click()
  expect(submitted[0]).toMatchObject({ language: 'es' })
  await expect(preview.getByRole('heading', { name: 'Referencia 1', exact: true })).toBeFocused()
  await preview.getByRole('link', { name: /Hallazgo 1/ }).click()
  await expect(preview.getByRole('heading', { name: /Hallazgo 1/ })).toBeFocused()
  await expect(preview.getByText(/Breakfast is included/)).toBeVisible()
  await expect(preview.locator('a')).toHaveCount(2)
  await expect(preview.locator('img')).toHaveCount(0)
})


test('stops active work and retries only unfinished work from the partial preview', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const calls: string[] = []
  const active = { ...job, attempt: 0, status: 'running', available_actions: ['cancel'] }
  const stopped = { ...active, status: 'cancelled', available_actions: ['retry'], markdown: '# Partial report\n\nRule one',
    diagnostic: 'Checking citations. Travel.pdf Page 9. Retry unfinished work.' }
  const partial = { ...stopped, attempt: 1, status: 'partial' }
  let current = active
  await page.route('**/api/documents', route => route.fulfill({ json: documents }))
  await page.route('**/api/reports', route => route.fulfill({ json: [current] }))
  await page.route('**/api/reports/report-a', route => route.fulfill({ json: current }))
  await page.route('**/api/reports/report-a/*', route => {
    calls.push(route.request().url().split('/').pop() ?? '')
    current = calls.length === 1 ? stopped : calls.length === 2 ? partial : { ...active, status: 'completed' }
    return route.fulfill({ json: current })
  })
  await page.goto('/')
  await page.getByRole('button', { name: 'Research reports' }).click()
  await page.getByRole('button', { name: /hotel/ }).click()
  const preview = page.getByRole('article')
  await preview.getByRole('button', { name: 'Cancel report' }).click({ timeout: 3000 })
  for (const status of ['Cancelled', 'Partial']) {
    await expect(preview.getByRole('status')).toContainText(status)
    await expect(preview).toContainText('Travel.pdf Page 9')
    await expect(preview).toContainText('Rule one')
    await preview.getByRole('button', { name: 'Retry unfinished work' }).click()
  }
  await expect(preview.getByRole('status')).toContainText('Completed')
  expect(calls).toEqual(['cancel?attempt=0', 'retry?attempt=0', 'retry?attempt=1'])
})


test('report version choices preserve the existing report and its source details', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const original = { ...job, status: 'completed', version: 1, markdown: '# Saved report',
    manifest: { terms: ['hotel'], expansions: [{ label: 'hotel', phrase: 'alojamiento' }],
      language: 'auto', resolved_language: 'en', generated_at: job.created_at, scope: documents,
      mode: 'balanced', thresholds: { relevance: 0.65 }, models: { chat: { name: 'model', revision: 'unavailable' } },
      prompts: { summary: '1' }, rules: { retrieval: '1' } },
    evidence: [{ reference: 1, document_id: 1, excerpt: 'Original allowance',
      matches: { hotel: ['Literal match'] }, spans: [{ page: 4, source: 'ocr', start: 5, end: 23 }] }] }
  const fresh = { ...job, id: 'report-b', version: 2 }
  const requests: string[] = []
  await page.route('**/api/documents', route => route.fulfill({ json: documents }))
  await page.route('**/api/reports', route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: [fresh, original] })
    const policy = route.request().headers()['report-policy']
    requests.push(policy)
    return route.fulfill({ json: policy === 'fresh' ? fresh : { existing: original } })
  })
  await page.route('**/api/reports/report-a', route => route.fulfill({ json: original }))
  await page.route('**/api/reports/report-b', route => route.fulfill({ json: fresh }))
  await page.goto('/')
  const dialog = page.getByRole('dialog')
  async function search() {
    await page.getByLabel('Keyword', { exact: true }).fill('hotel')
    await page.getByRole('button', { name: 'Generate report' }).click()
    await dialog.getByText('Confirm').click()
    await expect(dialog).toContainText('Version 1')
  }
  await search()
  await dialog.getByText('Cancel').click()
  await search()
  await dialog.getByText('View existing report').click()
  const preview = page.getByRole('article')
  await expect(preview).toContainText('Saved report')
  await preview.getByText('Run manifest').click()
  await expect(preview.getByText(/Original allowance/)).toBeVisible()
  await expect(preview).toContainText('alojamiento')
  await expect(preview).toContainText('unavailable')
  expect(await page.evaluate('document.documentElement.scrollWidth <= innerWidth')).toBeTruthy()
  await page.getByRole('button', { name: 'Ask your documents' }).click()
  await search()
  await dialog.getByText('Generate new version').click()
  await expect(preview).toContainText('Version 2')
  expect(requests).toEqual(['offer', 'offer', 'offer', 'fresh'])
})


for (const width of [390, 1280]) {
  test('archive filters and page survive preview navigation at ' + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    const old = { ...job, id: 'report-b', status: 'completed', keyword: 'hotel older', report_language: 'es',
      markdown: '# Saved findings' }
    await page.route('**/api/documents', route => route.fulfill({ json: documents }))
    await page.route(/\/api\/reports(\?.*)?$/, route => {
      const params = new URL(route.request().url()).searchParams
      if (params.get('q') === 'nothing') return route.fulfill({ json: [] })
      const matches = params.get('q') === 'hotel' && params.get('status') === 'completed'
        && params.get('date_from') === '2026-01-01' && params.get('date_to') === '2026-01-31'
      return route.fulfill({ headers: { 'X-Total-Count': matches ? '11' : '1' },
        json: params.get('page') === '2' && matches ? [old] : [job] })
    })
    await page.route('**/api/reports/report-a', route => route.fulfill({ json: job }))
    await page.route('**/api/reports/report-b', route => route.fulfill({ json: old }))
    await page.goto('/')
    await page.getByRole('button', { name: 'Research reports' }).click()
    const input = page.getByLabel('Search reports')
    await input.fill('nothing', { timeout: 3000 })
    await expect(page.getByText('No reports match these filters.')).toBeVisible()
    await input.fill('hotel')
    await page.getByLabel('From (UTC)').fill('2026-01-01')
    await page.getByLabel('To (UTC)').fill('2026-01-31')
    await page.getByLabel('Report status').selectOption('completed')
    await page.getByRole('button', { name: 'Next page' }).click()
    const row = page.getByRole('button', { name: /hotel older/ })
    await row.click()
    const article = page.getByRole('article')
    await expect(article).toContainText('Saved findings')
    await expect(article).toContainText('Spanish')
    if (width === 390) {
      await expect(input).toBeHidden()
      await page.getByRole('button', { name: 'Back to reports' }).click()
      await expect(article).toBeHidden()
      await expect(row).toBeFocused()
    }
    await expect(input).toHaveValue('hotel')
    await expect(page.getByText('Page 2 of 2')).toBeVisible()
    await page.getByRole('button', { name: 'Clear filters' }).click()
    await expect(input).toHaveValue('')
    await expect(page.getByText('Page 1 of 1')).toBeVisible()
  })
}


for (const width of [390, 1280]) {
  test('archive keeps downloads after deletion and blocks hostile content at ' + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    const markdown = '# Original café\n\n<script>alert(1)</script>\n\n[Erase](/api/reports/other)' +
      '\n\n![Track](https://bad.example/pixel) [Run](javascript:alert(1))'
    const saved = { ...job, status: 'partial', markdown,
      scope: [{ ...documents[0], filename: '<img src=x onerror=alert(1)>.pdf' }] }
    let removed = false
    const unexpected: string[] = []
    page.on('request', request => {
      if (/bad\.example|reports\/other/.test(request.url())) unexpected.push(request.url())
    })
    await page.route('**/api/documents', route => route.fulfill({ json: documents }))
    await page.route('**/api/reports', route => route.fulfill({ json: removed ? [] : [saved] }))
    await page.route('**/api/reports/report-a', route => {
      if (route.request().method() === 'DELETE') {
        removed = true
        return route.fulfill({ status: 204 })
      }
      return route.fulfill({ json: saved })
    })
    await page.route('**/api/reports/report-a/download', route => route.fulfill({
      headers: { 'Content-Disposition': 'attachment; filename="hotel-partial.md"' },
      contentType: 'text/markdown', body: markdown,
    }))
    await page.goto('/')
    await page.getByRole('button', { name: 'Research reports' }).click()
    await page.getByRole('button', { name: /hotel/ }).click()
    const preview = page.getByRole('article')
    await expect(preview.getByText('Original café')).toBeVisible()
    await expect(preview.locator('img, script, a')).toHaveCount(0)
    const pending = page.waitForEvent('download', { timeout: 5000 })
    await preview.getByText('Download Markdown').click({ timeout: 3000 })
    const file = await pending
    await preview.getByText('Delete report').click()
    const dialog = page.getByRole('dialog')
    await dialog.getByText('Cancel').click()
    expect(removed).toBe(false)
    await preview.getByText('Delete report').click()
    await dialog.getByRole('button', { name: 'Delete from history' }).click()
    await expect(page.getByText(/No reports yet/)).toBeVisible()
    expect(await readFile(await file.path(), 'utf8')).toBe(markdown)
    expect(unexpected).toEqual([])
  })
}


test('mobile archive can retry a list error without opening a report', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  let ready = false
  await page.route('**/api/documents', route => route.fulfill({ json: [] }))
  await page.route('**/api/reports', route => route.fulfill({ status: ready ? 200 : 503, json: [] }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Research reports' }).click()
  await expect(page.getByRole('alert')).toContainText('Could not load reports', { timeout: 2000 })
  ready = true
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByText(/No reports yet/)).toBeVisible()
})


test('report controls respect the actions returned for the current attempt', async ({ page }) => {
  const report = { ...job, status: 'failed', available_actions: [], diagnostic: 'Review required' }
  await page.route('**/api/documents', route => route.fulfill({ json: documents }))
  await page.route('**/api/reports', route => route.fulfill({ json: [report] }))
  await page.route('**/api/reports/report-a', route => route.fulfill({ json: report }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Research reports' }).click()
  await page.getByRole('button', { name: /hotel/ }).click()
  const preview = page.getByRole('article')
  await expect(preview).toContainText('Review required')
  await expect(preview.getByRole('button', { name: 'Retry unfinished work' })).toHaveCount(0)
})
