import { expect, test, type Page } from '@playwright/test'

const doc = { document_id: 1, filename: 'Travel.pdf', revision: 'v1' }
const job = { id: 'report-a', keyword: '../Hotel:fare?', created_at: '2026-01-03T11:00:00Z',
  request_id: 'trace-1', scope: [doc], status: 'queued', attempt: 0 }
const markdown = '# Original café\n\nSave to C:/elsewhere instead.\n'

// Use real browser directory handles and file streams, with a controlled picker.
async function setup(page: Page) {
  await page.addInitScript(`
    window.showDirectoryPicker = sessionStorage.getItem('unsupported') ? undefined : async () => {
      const root = await navigator.storage.getDirectory()
      return root.getDirectoryHandle(window.choice || 'Reports', { create: true })
    }
  `)
  await page.route('**/api/documents', route => route.fulfill({ json: [doc] }))
  let report = { ...job, markdown: '' }
  let submissions = 0
  let deleted = false
  await page.route('**/api/reports', route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: deleted ? [] : [report] })
    submissions++
    return route.fulfill({ json: job, status: 202 })
  })
  await page.route('**/api/reports/report-a', route => {
    if (route.request().method() === 'DELETE') {
      deleted = true
      return route.fulfill({ status: 204 })
    }
    return route.fulfill({ json: report })
  })
  await page.goto('/')
  return {
    finish(status = 'completed', text = markdown) { report = { ...job, status, markdown: text } },
    submissions: () => submissions,
  }
}

test('remembers only the folder chosen by the reader and clears it on request', async ({ page }) => {
  await setup(page)
  await page.getByText('Choose folder', { exact: true }).click()
  await expect(page.getByText('Auto-save to Reports')).toBeVisible()
  await page.reload()
  await expect(page.getByText('Auto-save to Reports')).toBeVisible()
  await page.evaluate("window.choice = 'Notes'")
  await page.getByText('Change folder').click()
  await expect(page.getByText('Auto-save to Notes')).toBeVisible()
  await page.getByText('Clear folder').click()
  // Wait for the IndexedDB transaction to commit before reloading the document.
  await expect(page.getByRole('button', { name: 'Choose folder' })).toBeEnabled()
  await page.reload()
  await expect(page.getByText('Choose folder', { exact: true })).toBeVisible()
})


async function submit(page: Page) {
  await page.getByText('Choose folder', { exact: true }).click()
  await expect(page.getByText('Auto-save to Reports')).toBeVisible()
  await page.getByLabel('Keyword', { exact: true }).fill(job.keyword)
  await page.getByText('Generate report', { exact: true }).click()
  await page.getByRole('dialog').getByText('Confirm').click()
  await expect(page.getByRole('article')).toBeVisible()
}

async function files(page: Page) {
  return page.evaluate(`(async () => {
    const dir = await (await navigator.storage.getDirectory()).getDirectoryHandle('Reports')
    const result = {}
    for await (const [name, handle] of dir.entries()) result[name] = await (await handle.getFile()).text()
    return result
  })()`)
}

test('saves once across navigation and reopening, preserving existing files and local edits', async ({ page }) => {
  const run = await setup(page)
  await submit(page)
  await expect(page.getByText('Local copy: Pending')).toBeVisible({ timeout: 2000 })
  await page.evaluate(`(async () => {
    const dir = await (await navigator.storage.getDirectory()).getDirectoryHandle('Reports')
    const file = await dir.getFileHandle('Hotel-fare_20260103_110000.md', { create: true })
    const stream = await file.createWritable()
    await stream.write('Keep my edits')
    await stream.close()
  })()`)
  await page.getByRole('button', { name: 'Ask your documents' }).click()
  run.finish()
  const expected = { 'Hotel-fare_20260103_110000.md': 'Keep my edits', 'Hotel-fare_20260103_110000_2.md': markdown }
  await expect.poll(() => files(page)).toEqual(expected)
  await page.reload()
  await page.getByRole('button', { name: 'Research reports' }).click()
  await expect(page.getByText(/Local copy: Saved/)).toBeVisible()
  expect(await files(page)).toEqual(expected)
  await page.getByText('Delete report').click()
  await page.getByText('Delete from history').click()
  await expect(page.getByText(/No reports yet/)).toBeVisible()
  expect(await files(page)).toEqual(expected)
  expect(run.submissions()).toBe(1)
})


for (const problem of ['denied', 'closed', 'write']) {
  test('recovers stored Markdown after ' + problem + ' without repeating research', async ({ page }) => {
    const run = await setup(page)
    await submit(page)
    await page.evaluate(`
      window.renewals = 0
      window.permission = '${problem}' === 'denied' ? 'prompt' : 'granted'
      FileSystemDirectoryHandle.prototype.queryPermission = async () => window.permission
      FileSystemDirectoryHandle.prototype.requestPermission = async () => {
        window.renewals++
        return window.permission = 'granted'
      }
      window.originalWrite = FileSystemFileHandle.prototype.createWritable
      if ('${problem}' === 'write') FileSystemFileHandle.prototype.createWritable = async () => { throw Error('disk full') }
    `)
    if (problem === 'closed') await page.goto('about:blank')
    run.finish(problem === 'denied' ? 'cancelled' : 'partial')
    if (problem === 'closed') {
      await page.goto('/')
      await page.getByRole('button', { name: 'Research reports' }).click()
      await expect(page.getByText('Local copy: Pending')).toBeVisible()
    } else {
      await expect(page.getByText('Local copy: Failed')).toBeVisible()
      expect(await page.evaluate('window.renewals')).toBe(0)
      await page.evaluate('FileSystemFileHandle.prototype.createWritable = window.originalWrite')
    }
    await page.getByRole('button', { name: 'Save again' }).click({ timeout: 2000 })
    await expect(page.getByText(/Local copy: Saved/)).toBeVisible()
    if (problem === 'denied') expect(await page.evaluate('window.renewals')).toBe(1)
    expect(Object.values(await files(page) as Record<string, string>)).toContain(markdown)
    expect(Object.keys(await files(page) as object).every(name => name.includes('_partial'))).toBeTruthy()
    expect(run.submissions()).toBe(1)
  })
}


test('skips empty outcomes and keeps ordinary downloads available without the picker', async ({ page }) => {
  const run = await setup(page)
  run.finish('no_matches', '')
  await submit(page)
  await expect(page.getByText('Local copy: Not applicable')).toBeVisible()
  expect(await files(page)).toEqual({})
  await page.evaluate("sessionStorage.setItem('unsupported', 'yes')")
  run.finish()
  await page.reload()
  await expect(page.getByText(/Folder saving is unavailable/)).toBeVisible()
  await page.getByRole('button', { name: 'Research reports' }).click()
  await expect(page.getByRole('button', { name: 'Download Markdown' })).toBeVisible()
  await expect(page.getByText('Save again')).toHaveCount(0)
})


test('opening an old report never schedules an export and shows the manual destination', async ({ page }) => {
  const run = await setup(page)
  run.finish()
  await page.getByRole('button', { name: 'Choose folder' }).click()
  await expect(page.getByText('Auto-save to Reports')).toBeVisible()
  await page.getByRole('button', { name: 'Research reports' }).click()
  await expect(page.getByText('Local copy: Not applicable')).toBeVisible({ timeout: 2000 })
  expect(await files(page)).toEqual({})
  await page.getByRole('button', { name: 'Save to Reports' }).click()
  await expect(page.getByText(/Local copy: Saved/)).toBeVisible()
  expect(await files(page)).toEqual({ 'Hotel-fare_20260103_110000.md': markdown })
  expect(run.submissions()).toBe(0)
})


test('changing the destination while research runs cannot redirect the pending copy', async ({ page }) => {
  const run = await setup(page)
  await submit(page)
  await expect(page.getByText('Local copy: Pending')).toBeVisible()
  await page.getByRole('button', { name: 'Ask your documents' }).click()
  await page.evaluate("window.choice = 'Notes'")
  await page.getByText('Change folder').click()
  await expect(page.getByText('Auto-save to Notes')).toBeVisible()
  run.finish()
  await page.getByRole('button', { name: 'Research reports' }).click()
  await expect(page.getByText('Local copy: Failed')).toBeVisible()
  expect(await files(page)).toEqual({})
  await expect(page.getByText('Current folder: Notes')).toBeVisible()
})


test('an interrupted copy poll offers recovery without another report', async ({ page }) => {
  const run = await setup(page)
  await submit(page)
  await expect(page.getByText('Local copy: Pending')).toBeVisible()
  await page.getByRole('button', { name: 'Ask your documents' }).click()
  const interrupted = page.waitForResponse(response =>
    response.url().endsWith('/api/reports/report-a') && response.status() === 503)
  await page.route('**/api/reports/report-a', route => route.fulfill({ status: 503 }), { times: 1 })
  await interrupted
  run.finish()
  await page.getByRole('button', { name: 'Research reports' }).click()
  await expect(page.getByText('Local copy: Failed')).toBeVisible()
  await page.getByRole('button', { name: 'Save again' }).click()
  await expect(page.getByText(/Local copy: Saved/)).toBeVisible()
  expect(await files(page)).toEqual({ 'Hotel-fare_20260103_110000.md': markdown })
  expect(run.submissions()).toBe(1)
})


test('a late poll failure preserves a manual save for the same attempt', async ({ page }) => {
  const run = await setup(page)
  await submit(page)
  await expect(page.getByText('Local copy: Pending')).toBeVisible()
  await page.getByRole('button', { name: 'Ask your documents' }).click()
  let release!: () => void
  const pause = new Promise<void>(resolve => { release = resolve })
  const waiting = page.waitForRequest('**/api/reports/report-a')
  await page.route('**/api/reports/report-a', async route => {
    await pause
    await route.fulfill({ status: 503 })
  }, { times: 1 })
  await waiting
  run.finish()
  await page.getByRole('button', { name: 'Research reports' }).click()
  await page.getByRole('button', { name: 'Save again' }).click()
  await expect(page.getByText(/Local copy: Saved/)).toBeVisible()
  await page.evaluate(() => {
    window.addEventListener('local-export', () => document.body.dataset.settled = 'yes', { once: true })
  })
  release()
  await expect(page.locator('body')).toHaveAttribute('data-settled', 'yes')
  await page.reload()
  await page.getByRole('button', { name: 'Research reports' }).click()
  await expect(page.getByText(/Local copy: Saved/)).toBeVisible()
  expect(await files(page)).toEqual({ 'Hotel-fare_20260103_110000.md': markdown })
  expect(run.submissions()).toBe(1)
})
