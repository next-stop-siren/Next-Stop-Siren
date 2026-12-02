import { readFileSync, writeFileSync } from 'node:fs'
import { test, expect, type Page } from '@playwright/test'
// Runtime is an explicitly launched local backend fixture; API is never mocked.
// Session restoration and backend DB-flag lookup are synthetic; signed JWT/API/feed are real.
// Actual database grant/revoke and normal proof signup are covered by backend DB integration.
const enabled = process.env.OPS_BROWSER_FIXTURE === 'synthetic-local-only'
test.skip(!enabled, 'Requires explicitly isolated synthetic operator runtime')
const feedPath = process.env.OPS_BROWSER_FEED ?? ''
const tokens = enabled ? JSON.parse(readFileSync(process.env.OPS_BROWSER_TOKENS ?? '', 'utf8')) : {}
const now = Math.floor(Date.now() / 1000)
function feed(age = 0) {
  return {
    schema_version: 1,
    generated_at: now - age,
    observed_at: now - age - 10,
    probe_result: 'HTTP_200',
    consecutive_failures: 0,
    active_incident: false,
    window_started_at: now - age - 500,
    events: [
      { at: now - age - 300, kind: 'incident' },
      { at: now - age - 10, kind: 'recovery' },
    ],
  }
}
async function session(page: Page, member: string | null) {
  await page.route('**/api/auth/csrf', (route) => route.fulfill({ json: { csrf_token: 'fixture-csrf' } }))
  await page.route('**/api/auth/refresh', (route) =>
    member === null
      ? route.fulfill({
          status: 401,
          json: {
            error: { code: 'unauthenticated', message: '로그인이 필요합니다.', fields: {}, trace_id: 'fixture' },
          },
        })
      : route.fulfill({
          json: { access_token: tokens[member], token_type: 'Bearer', expires_in: 600, csrf_token: 'fixture-csrf' },
        }),
  )
  await page.route('**/api/me', (route) =>
    route.fulfill({
      json: { user: { id: member, email: 'synthetic@example.test', created_at: '2026-01-01T00:00:00Z' } },
    }),
  )
}
test('real authorized API renders readiness and sanitized incident/recovery history on desktop and mobile', async ({
  page,
}) => {
  writeFileSync(feedPath, JSON.stringify(feed()), { mode: 0o640 })
  await session(page, '101')
  await page.goto('/operator')
  await expect(page.getByRole('heading', { name: '운영자 대시보드' })).toBeVisible()
  await expect(page.getByText('준비 미완료', { exact: true })).toBeVisible()
  await expect(page.getByText('HTTP_200', { exact: true })).toBeVisible()
  const rows = page.getByRole('row')
  await expect(rows).toHaveCount(3)
  await expect(rows.nth(1)).toContainText('복구 관측')
  await expect(rows.nth(2)).toContainText('장애 관측')
  await page.getByRole('button', { name: '상태 새로고침' }).click()
  await expect(rows).toHaveCount(3)
  await page.screenshot({ path: `${process.env.OPS_BROWSER_RESULTS}/operator-desktop.png`, fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.getByRole('heading', { name: '최근 장애·복구 관측' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.screenshot({ path: `${process.env.OPS_BROWSER_RESULTS}/operator-mobile.png`, fullPage: true })
})
test('real API denies unlisted authenticated stable ID; guest fetches no operator data', async ({ page }) => {
  await session(page, '202')
  await page.goto('/operator')
  await expect(page.getByRole('alert')).toHaveText('운영자 권한이 필요합니다.')
  await expect(page.getByRole('table')).toHaveCount(0)
  await page.unrouteAll({ behavior: 'wait' })
  await session(page, null)
  const requests: string[] = []
  page.on('request', (request) => {
    if (request.url().includes('/api/operator/')) requests.push(request.url())
  })
  await page.reload()
  await expect(page.getByText('로그인이 필요합니다.', { exact: true })).toBeVisible()
  expect(requests).toEqual([])
})
test('real feed stale and empty/invalid states are explicit; refresh recovers', async ({ page }) => {
  await session(page, '101')
  writeFileSync(feedPath, JSON.stringify(feed(601)))
  await page.goto('/operator')
  await expect(page.getByText(/모니터 자료가 10분 이상 지연/)).toBeVisible()
  writeFileSync(
    feedPath,
    JSON.stringify({
      ...feed(),
      observed_at: null,
      probe_result: null,
      consecutive_failures: null,
      active_incident: null,
      window_started_at: null,
      events: [],
    }),
  )
  await page.getByRole('button', { name: '상태 새로고침' }).click()
  await expect(page.getByText(/유효한 운영 관측이 없습니다/)).toBeVisible()
  await expect(page.getByRole('table')).toHaveCount(0)
  writeFileSync(feedPath, '{"secret":"not displayed"}')
  await page.getByRole('button', { name: '상태 새로고침' }).click()
  await expect(page.getByText(/모니터 자료를 검증하거나 읽을 수 없습니다/)).toBeVisible()
  await expect(page.getByText('not displayed')).toHaveCount(0)
  writeFileSync(feedPath, JSON.stringify(feed()))
  await page.getByRole('button', { name: '상태 새로고침' }).click()
  await expect(page.getByRole('table')).toBeVisible()
})
