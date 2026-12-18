import { expect, test, type Page } from '@playwright/test'

const documents = Array.from({ length: 8 }, (_, index) => ({
  document_id: index + 1,
  filename: index < 6 ? `Policy ${index + 1}.pdf` : 'Receipts.pdf',
  revision: `original-${index + 1}`,
}))

type LibraryRow = typeof documents[number] & { coverage?: Record<string, unknown> }

async function openLibrary(page: Page, library: LibraryRow[] = documents) {
  await page.route('**/api/documents', route => route.fulfill({ json: library }))
  await page.goto('/')
}

test('asks only after confirming the selected PDF, even with identical filenames', async ({ page }) => {
  const requests: unknown[] = []
  await page.route('**/api/ask', route => {
    requests.push(route.request().postDataJSON())
    return route.fulfill({ json: { status: 'answered', answer: 'Selected rule', citations: [] } })
  })
  await openLibrary(page)
  await page.getByRole('button', { name: 'Next page' }).click()
  await page.getByRole('checkbox', { name: /Receipts.pdf.*#8/ }).check()
  await page.getByLabel('Question', { exact: true }).fill('What is covered?')
  const ask = page.getByRole('button', { name: 'Ask question' })
  await ask.click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('Receipts.pdf')
  await expect(dialog).toContainText('#8')
  await expect(dialog).not.toContainText('#7')
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog).not.toBeVisible()
  expect(requests).toEqual([])
  await ask.click()
  await dialog.getByRole('button', { name: 'Confirm' }).click()
  await expect(page.getByText('Selected rule')).toBeVisible()
  expect(requests).toEqual([{
    question: 'What is covered?', document_ids: [8], document_revisions: { 8: 'original-8' },
  }])
})

test('keeps filtered selections across pages and browser restarts, then clears hidden PDFs',
  async ({ playwright, baseURL }, testInfo) => {
    const launch = () => playwright.chromium.launchPersistentContext(testInfo.outputPath('profile'), {
      baseURL, viewport: { width: 390, height: 844 },
    })
    let context = await launch()
    try {
      const first = await context.newPage()
      await openLibrary(first)
      const search = first.getByRole('searchbox')
      await search.fill('Receipts')
      await first.getByRole('checkbox', { name: /#7/ }).check()
      await search.fill('Policy')
      await first.getByRole('button', { name: 'Select all' }).click({ timeout: 5000 })
      await expect(first.getByText('7 selected')).toBeVisible()
      await first.getByRole('button', { name: 'Next page' }).click()
      await expect(first.getByRole('checkbox', { name: /#6/ })).toBeChecked()
      await first.reload()
      await expect(first.getByText('7 selected')).toBeVisible()
      await context.close()

      context = await launch()
      const reopened = await context.newPage()
      await openLibrary(reopened)
      await expect(reopened.getByText('7 selected')).toBeVisible()
      await reopened.getByRole('searchbox').fill('Receipts')
      await expect(reopened.getByRole('checkbox', { name: /#7/ })).toBeChecked()
      await expect(reopened.getByRole('checkbox', { name: /#8/ })).not.toBeChecked()
      await reopened.getByRole('button', { name: 'Clear selection' }).click()
      await reopened.reload()
      await expect(reopened.getByText('0 selected')).toBeVisible()
      await expect(reopened.getByRole('checkbox', { checked: true })).toHaveCount(0)
    } finally {
      await context.close()
    }
  })

test('requires named review of changed and missing PDFs after a confirmation race', async ({ page }) => {
  let library = documents
  const requests: unknown[] = []
  await page.route('**/api/documents', route => route.fulfill({ json: library }))
  await page.route('**/api/ask', route => {
    requests.push(route.request().postDataJSON())
    if (requests.length === 1) {
      library = [{ ...documents[0], revision: 'updated' }, ...documents.slice(2)]
      return route.fulfill({ status: 409, json: { detail: { stale_document_ids: [1, 2] } } })
    }
    return route.fulfill({ json: { status: 'answered', answer: 'Updated rule', citations: [] } })
  })
  await page.goto('/')
  await page.getByRole('checkbox', { name: /Policy 1/ }).check()
  await page.getByRole('checkbox', { name: /Policy 2/ }).check()
  await page.getByLabel('Question', { exact: true }).fill('What is covered?')
  const ask = page.getByRole('button', { name: 'Ask question' })
  const confirm = page.getByRole('button', { name: 'Confirm' })
  await ask.click()
  await confirm.click()
  await expect(page.getByText('Changed: Policy 1.pdf', { exact: false })).toBeVisible()
  await expect(page.getByText('Missing: Policy 2.pdf', { exact: false })).toBeVisible()
  await expect(ask).toBeDisabled()
  await page.getByRole('button', { name: 'Remove missing PDF' }).click()
  await page.getByRole('button', { name: 'Use updated PDF' }).click()
  await ask.click()
  await expect(page.getByRole('dialog')).not.toContainText('Policy 2.pdf')
  expect(requests).toHaveLength(1)
  await confirm.click()
  await expect(page.getByText('Updated rule')).toBeVisible()
  expect(requests[1]).toEqual({
    question: 'What is covered?', document_ids: [1], document_revisions: { 1: 'updated' },
  })
})

test('asks the whole Library immediately and distinguishes same-name citations', async ({ page }) => {
  const requests: unknown[] = []
  await page.route('**/api/ask', route => {
    requests.push(route.request().postDataJSON())
    return route.fulfill({ json: {
      status: 'answered', answer: 'Both rules apply.',
      citations: [7, 8].map(id => ({
        document_id: id, filename: 'Receipts.pdf', page_number: id, chunk_id: id,
      })),
    } })
  })
  await openLibrary(page)
  await page.getByLabel('Question', { exact: true }).fill('What applies?')
  await page.getByRole('button', { name: 'Ask question' }).click()
  await expect(page.getByText('Both rules apply.')).toBeVisible()
  expect(requests).toEqual([{ question: 'What applies?' }])
  await page.getByText('Sources', { exact: false }).click()
  const sources = page.getByRole('region', { name: 'PDF questions' }).getByRole('listitem')
  await expect(sources).toHaveCount(2)
  await expect(sources.first()).toContainText('#7')
  await expect(sources.last()).toContainText('#8')
})

test('keeps an unavailable selection visible when the Library becomes empty', async ({ page }) => {
  const library = documents.slice(0, 2)
  await openLibrary(page, library)
  await page.getByRole('button', { name: 'Select all' }).click()
  library.length = 0
  await page.reload()
  await expect(page.getByText('Add your first PDF', { exact: false })).toBeVisible()
  await expect(page.getByText('Missing: Policy 1.pdf', { exact: false })).toBeVisible()
  await expect(page.getByText('2 selected')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Ask question' })).toBeDisabled()
  await page.getByRole('button', { name: 'Clear selection' }).click()
  await expect(page.getByText('0 selected')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Ask question' })).toBeDisabled()
})

test('requires a new choice when the saved selection cannot be read', async ({ page }) => {
  await openLibrary(page)
  await page.getByRole('checkbox', { name: /Policy 1/ }).check()
  await page.evaluate(() => {
    for (const key of Object.keys(localStorage)) localStorage.setItem(key, 'invalid')
  })
  await page.reload()
  await expect(page.getByRole('alert')).toContainText('Could not restore')
  const ask = page.getByRole('button', { name: 'Ask question' })
  await expect(ask).toBeDisabled()
  await page.getByRole('button', { name: 'Clear selection' }).click()
  await expect(ask).toBeEnabled()
})

test('shows index coverage and original page numbers without changing PDF selection', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const coverage = {
    total_pages: 5, indexed_pages: 2, unindexed_pages: 3,
    pages: { text: [1], no_text: [2], extraction_failed: [3], ocr: [4], ocr_disabled: [5] },
  }
  await openLibrary(page, [{ ...documents[0], coverage }])
  await expect(page.getByText('2 of 5 pages indexed (40%)')).toBeVisible()
  await page.getByText('Page details').click()
  for (const label of ['3 unindexed', 'Text · 1', 'OCR · 4', 'No text · 2',
    'Extraction failed · 3', 'OCR disabled · 5']) {
    await expect(page.getByText(label, { exact: true })).toBeVisible()
  }
  await expect(page.getByRole('checkbox', { name: /Policy 1/ })).not.toBeChecked()
})

test('legacy coverage shows unknown totals instead of guessing from the last page', async ({ page }) => {
  await openLibrary(page, [{ ...documents[0], coverage: {
    total_pages: null, indexed_pages: 1, unindexed_pages: null, pages: { unknown_source: [9] },
  } }])
  await expect(page.getByText('1 page indexed · Total unknown')).toBeVisible()
  await page.getByText('Page details').click()
  await expect(page.getByText('Unknown source · 9')).toBeVisible()
  await expect(page.getByText('Unindexed pages unknown', { exact: false })).toBeVisible()
  await expect(page.getByText(/\d+%/)).toHaveCount(0)
})


for (const flow of ['question', 'research']) {
  test(flow + ' requires renewed review when OCR completes during confirmation', async ({ page }) => {
    const library = documents.slice(6)
    const calls: unknown[] = []
    let finish!: () => void
    const upload = new Promise<void>(resolve => { finish = resolve })
    await page.route('**/api/documents/upload', async route => {
      await upload
      library[1] = { ...library[1], revision: 'ocr' }
      await route.fulfill({ json: { status: 'ready', filename: library[1].filename } })
    })
    await page.route(flow === 'question' ? '**/api/ask' : '**/api/reports', route => {
      calls.push(route.request().postDataJSON())
      return route.fulfill({ status: 422, json: { detail: 'End of test' } })
    })
    await openLibrary(page, library)
    await page.getByRole('checkbox', { name: /Receipts.pdf.*#8/ }).check()
    await page.getByText('Add a PDF', { exact: true }).click()
    await page.getByLabel('PDF file').setInputFiles({
      name: 'Receipts.pdf', mimeType: 'application/pdf', buffer: Buffer.from('scan'),
    })
    await page.getByLabel('Use OCR for scanned pages').check()
    await page.getByRole('button', { name: 'Upload', exact: true }).click()
    const question = flow === 'question'
    await page.getByLabel(question ? 'Question' : 'Keyword', { exact: true }).fill('receipts')
    const start = page.getByRole('button', { name: question ? 'Ask question' : 'Generate report' })
    await start.click()
    const dialog = page.getByRole('dialog')
    await expect(dialog).toContainText('#8')
    await expect(dialog).not.toContainText('#7')
    finish()
    await expect(dialog.getByRole('alert')).toContainText('Receipts.pdf #8')
    const confirm = dialog.getByRole('button', { name: 'Confirm' })
    await expect(confirm).toBeDisabled()
    await dialog.getByRole('button', { name: 'Cancel' }).click()
    await page.getByRole('button', { name: 'Use updated PDF' }).click()
    expect(calls).toHaveLength(0)
    await start.click()
    await confirm.click()
    await expect.poll(() => calls.length).toBe(1)
    expect(calls[0]).toMatchObject({ document_revisions: { 8: 'ocr' } })
  })
}
