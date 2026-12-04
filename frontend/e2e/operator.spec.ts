import { readFileSync, rmSync, writeFileSync } from 'node:fs'
import { test, expect, type Page } from '@playwright/test'
// The operator API uses a local backend fixture except for the explicit temporary-error response.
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
  await page.route('**/api/conversations?*', (route) => route.fulfill({ json: { items: [], next_cursor: null } }))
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
  await page.goto('/')
  await expect(page.getByRole('button', { name: '로그아웃' })).toBeVisible()
  await expect(page.locator('aside a[href="/operator"]')).toHaveCount(0)
  await page.goto('/operator')
  await expect(page.getByRole('heading', { name: '운영자 대시보드' })).toBeVisible()
  await expect(page.getByText('준비 미완료', { exact: true })).toBeVisible()
  await expect(page.getByText('HTTP 200', { exact: true })).toBeVisible()
  const source = page.getByRole('region', { name: '서버 상태 점검' })
  await expect(source.getByText('대기열 실행기')).toBeVisible()
  await expect(source.getByText('비활성화됨')).toBeVisible()
  await expect(page.locator('.operator-toolbar time')).toContainText('KST')
  const monitor = page.getByRole('region', { name: '외부 준비 상태 모니터' })
  await expect(monitor.getByText('마지막 관측')).toBeVisible()
  await expect(monitor.locator('time')).toHaveCount(2)
  const rows = page.getByRole('row')
  await expect(rows).toHaveCount(3)
  await expect(rows.nth(1)).toContainText('복구 관측')
  await expect(rows.nth(2)).toContainText('장애 관측')
  const refreshed = page.waitForResponse((response) => new URL(response.url()).pathname === '/api/operator/status')
  await page.getByRole('button', { name: '상태 새로고침' }).click()
  expect((await refreshed).status()).toBe(200)
  await expect(rows).toHaveCount(3)
  await page.screenshot({ path: `${process.env.OPS_BROWSER_RESULTS}/operator-desktop.png`, fullPage: true })
  await page.setViewportSize({ width: 320, height: 640 })
  await expect(page.getByRole('heading', { name: '최근 장애·복구 관측' })).toBeVisible()
  await expect(source.getByText('비활성화됨')).toBeVisible()
  await expect(rows.nth(1)).toContainText('복구 관측')
  await expect(page.getByRole('button', { name: '상태 새로고침' })).toBeEnabled()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.screenshot({ path: `${process.env.OPS_BROWSER_RESULTS}/operator-mobile.png`, fullPage: true })
})
for (const viewport of [
  { width: 1280, height: 800 },
  { width: 320, height: 640 },
]) {
  test(`real API denies ordinary members and guest fetches no operator data at ${viewport.width}px`, async ({
    page,
  }) => {
    await page.setViewportSize(viewport)
    await session(page, '202')
    await page.goto('/')
    await expect(page.getByRole('button', { name: '로그아웃' })).toBeVisible()
    await expect(page.locator('aside a[href="/operator"]')).toHaveCount(0)
    await page.goto('/operator')
    await expect(page.getByRole('alert')).toHaveText('운영자 권한이 필요합니다.')
    await expect(page.getByRole('table')).toHaveCount(0)
    await expect(page.getByRole('button')).toHaveCount(0)
    await expect(page.getByRole('link')).toHaveCount(1)
    await expect(page.getByRole('link', { name: '교통법 AI 홈' })).toHaveAttribute('href', '/')
    await page.unrouteAll({ behavior: 'wait' })
    await session(page, null)
    const requests: string[] = []
    page.on('request', (request) => {
      if (request.url().includes('/api/operator/')) requests.push(request.url())
    })
    await page.reload()
    await expect(page.getByRole('alert')).toHaveText('로그인이 필요합니다.')
    await expect(page.getByRole('button')).toHaveCount(0)
    await expect(page.getByRole('link')).toHaveCount(1)
    await page.getByRole('link', { name: '교통법 AI 홈' }).click()
    await expect(page.getByRole('button', { name: '로그인', exact: true })).toBeVisible()
    await expect(page.locator('aside a[href="/operator"]')).toHaveCount(0)
    expect(requests).toEqual([])
  })
}
test('real feed stale and empty/invalid states are explicit; refresh recovers', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 })
  await session(page, '101')
  writeFileSync(feedPath, JSON.stringify(feed(601)))
  await page.goto('/operator')
  await expect(page.getByText(/모니터 자료가 10분 이상 지연/)).toBeVisible()
  await expect(page.getByText(/마지막으로 확보한 이력입니다/)).toBeVisible()
  await expect(page.getByRole('table')).toBeVisible()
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
  await expect(page.getByText(/모니터가 보존 범위에서 수집한 이력이 없습니다/)).toBeVisible()
  await expect(page.getByRole('table')).toHaveCount(0)
  writeFileSync(feedPath, '{"secret":"not displayed"}')
  await page.getByRole('button', { name: '상태 새로고침' }).click()
  await expect(page.getByText(/모니터 자료를 검증하거나 읽을 수 없습니다/)).toBeVisible()
  await expect(page.getByText(/이력 자료를 읽을 수 없어/)).toBeVisible()
  await expect(page.getByText('not displayed')).toHaveCount(0)
  rmSync(feedPath)
  await page.getByRole('button', { name: '상태 새로고침' }).click()
  await expect(page.getByText(/모니터에서 받은 이력 자료가 없습니다/)).toBeVisible()
  writeFileSync(feedPath, JSON.stringify(feed()))
  await page.getByRole('button', { name: '상태 새로고침' }).click()
  await expect(page.getByRole('table')).toBeVisible()
})

test('a temporary status failure clears the dashboard and allows a refresh', async ({ page }) => {
  await session(page, '101')
  writeFileSync(feedPath, JSON.stringify(feed()))
  await page.goto('/operator')
  await expect(page.getByRole('table')).toBeVisible()
  await page.route('**/api/operator/status', (route) => route.fulfill({ status: 503, json: {} }), { times: 1 })
  await page.getByRole('button', { name: '상태 새로고침' }).click()
  await expect(page.getByRole('alert')).toHaveText('운영 상태와 장애·복구 이력을 불러오지 못했습니다.')
  await expect(page.getByRole('table')).toHaveCount(0)
  await page.getByRole('button', { name: '상태 새로고침' }).click()
  await expect(page.getByRole('table')).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})
