import { readFileSync, rmSync, writeFileSync } from 'node:fs'
import { test, expect, type Page } from '@playwright/test'
// Readiness uses a local backend fixture except for the explicit temporary-error response.
// Runtime trend and detail responses are intercepted for deterministic browser behavior.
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
const counts = { submitted: 4, completed: 2, failed: 1, interrupted: 0, canceled: 0, expired: 0 }
const lastSlot = Math.floor(now / 300) * 300
function runtimeFixture() {
  return {
    snapshot: { pending: 5, running: 1, oldest_wait_seconds: 61 },
    window: {
      started_at: new Date((now - 3600) * 1000).toISOString(),
      ended_at: new Date(now * 1000).toISOString(),
      buckets: Array.from({ length: 12 }, (_, index) => ({
        started_at: new Date((now - (12 - index) * 300) * 1000).toISOString(),
        ...(index === 11 ? counts : { submitted: 0, completed: 0, failed: 0, interrupted: 0, canceled: 0, expired: 0 }),
      })),
      counts,
    },
    host: {
      status: 'fresh',
      data: {
        schema_version: 1,
        samples: [
          {
            sampled_at: lastSlot - 600,
            cpu: { status: 'failed', percent: null, interval_seconds: null },
            memory: { status: 'ok', used_bytes: 2 ** 30, total_bytes: 4 * 2 ** 30 },
            disk: { status: 'failed', used_bytes: null, total_bytes: null },
          },
          {
            sampled_at: lastSlot,
            cpu: { status: 'ok', percent: 72.5, interval_seconds: 300 },
            memory: { status: 'ok', used_bytes: 2 ** 30, total_bytes: 2 * 2 ** 30 },
            disk: { status: 'ok', used_bytes: 2 ** 30, total_bytes: 8 * 2 ** 30 },
          },
        ],
      },
    },
  }
}
test.beforeEach(async ({ page }) => {
  await page.route('**/api/operator/runtime', (route) => route.fulfill({ json: runtimeFixture() }))
  await page.route('**/api/operator/jobs**', (route) => route.fulfill({ json: { items: [], next_cursor: null } }))
})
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
  const rows = page.getByRole('region', { name: '최근 장애·복구 관측' }).getByRole('row')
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
    // 작은 화면에서는 로그아웃 버튼이 접힌 ☰ 메뉴 안에 숨겨져 있다(#149). 회원 화면인지만 확인한다.
    await expect(page.getByRole('button', { name: '로그아웃', includeHidden: true })).toBeAttached()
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
  await expect(page.getByRole('region', { name: '최근 장애·복구 관측' }).getByRole('table')).toBeVisible()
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
  await expect(page.getByRole('region', { name: '최근 장애·복구 관측' }).getByRole('table')).toHaveCount(0)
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
  await expect(page.getByRole('region', { name: '최근 장애·복구 관측' }).getByRole('table')).toBeVisible()
})

test('a temporary status failure clears the dashboard and allows a refresh', async ({ page }) => {
  await session(page, '101')
  writeFileSync(feedPath, JSON.stringify(feed()))
  await page.goto('/operator')
  await expect(page.getByRole('region', { name: '최근 장애·복구 관측' }).getByRole('table')).toBeVisible()
  await page.route('**/api/operator/status', (route) => route.fulfill({ status: 503, json: {} }), { times: 1 })
  await page.getByRole('button', { name: '상태 새로고침' }).click()
  await expect(page.getByRole('alert')).toHaveText('운영 상태와 장애·복구 이력을 불러오지 못했습니다.')
  await expect(page.getByRole('region', { name: '최근 장애·복구 관측' }).getByRole('table')).toHaveCount(0)
  await page.getByRole('button', { name: '상태 새로고침' }).click()
  await expect(page.getByRole('region', { name: '최근 장애·복구 관측' }).getByRole('table')).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('renders runtime outcome buckets and resource gaps and filters 20-row job pages at 320px', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 })
  await session(page, '101')
  writeFileSync(feedPath, JSON.stringify(feed()))
  const detailQueries: URLSearchParams[] = []
  await page.route('**/api/operator/jobs**', (route) => {
    const params = new URL(route.request().url()).searchParams
    detailQueries.push(params)
    const next = params.has('cursor')
    const items =
      params.get('outcome') === 'failed'
        ? Array.from({ length: next ? 1 : 20 }, (_, index) => ({
            id: `fixture-${next ? 'next' : index}`,
            kind: 'question',
            state: 'failed',
            accepted_at: new Date(now * 1000).toISOString(),
            started_at: null,
            provider_started_at: null,
            first_visible_text_at: null,
            finished_at: null,
            failure_category: 'provider_timeout',
          }))
        : []
    return route.fulfill({ json: { items, next_cursor: items.length === 20 ? 'fixture-next' : null } })
  })
  await page.goto('/operator')
  const queue = page.getByRole('region', { name: '채팅 대기열과 요청 추이' })
  await expect(queue.getByText('61초')).toBeVisible()
  await expect(queue.getByRole('row')).toHaveCount(14)
  await expect(queue.getByText('5건')).toBeVisible()
  await expect(queue.getByRole('row', { name: '합계 4 2 1 0 0 0' })).toBeVisible()
  const host = page.getByRole('region', { name: '호스트 자원 추이' })
  const rows = host.getByRole('row')
  await expect(rows).toHaveCount(13)
  await expect(rows.nth(1)).toContainText('72.5%')
  await expect(rows.nth(1)).toContainText('300초 평균')
  await expect(rows.nth(1)).toContainText('50%')
  await expect(rows.nth(1)).toContainText('12.5%')
  await expect(rows.nth(2).getByRole('cell', { name: '수집 공백' })).toHaveCount(3)
  await expect(rows.nth(3).getByRole('cell', { name: '측정 실패' })).toHaveCount(2)
  await expect(rows.nth(3)).toContainText('25%')

  const jobs = page.getByRole('region', { name: '요청 상세 이력' })
  await expect(jobs.getByText('조건에 맞는 요청이 없습니다.')).toBeVisible()
  await jobs.getByLabel('시작 (KST, 포함)').fill('2026-12-09T10:20')
  await jobs.getByLabel('끝 (KST, 제외)').fill('2026-12-09T11:20')
  await jobs.getByLabel('상태', { exact: true }).selectOption('failed')
  await jobs.getByLabel('실패 유형').selectOption('provider_timeout')
  await jobs.getByRole('button', { name: '이력 조회' }).click()
  await expect(jobs.getByRole('row')).toHaveCount(21)
  expect(detailQueries.at(-1)?.get('from')).toBe('2026-12-09T01:20:00.000Z')
  expect(detailQueries.at(-1)?.get('to')).toBe('2026-12-09T02:20:00.000Z')
  expect(detailQueries.at(-1)?.get('failure_category')).toBe('provider_timeout')
  await jobs.getByRole('button', { name: '다음' }).click()
  await expect(jobs.getByRole('row')).toHaveCount(2)
  await expect(jobs.getByText('fixture-next')).toBeVisible()
  expect(detailQueries.at(-1)?.get('cursor')).toBe('fixture-next')
  expect(detailQueries.at(-1)?.get('failure_category')).toBe('provider_timeout')
  await jobs.getByRole('button', { name: '이전' }).click()
  await expect(jobs.getByRole('row')).toHaveCount(21)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})

test('labels stale resource data and clears all operator data on later permission denial', async ({ page }) => {
  await session(page, '101')
  writeFileSync(feedPath, JSON.stringify(feed()))
  await page.route('**/api/operator/runtime', (route) =>
    route.fulfill({
      json: { ...runtimeFixture(), host: { ...runtimeFixture().host, status: 'stale' } },
    }),
  )
  await page.goto('/operator')
  await expect(page.getByText('마지막 수집이 10분 넘게 지연됐습니다.')).toBeVisible()
  await page.route('**/api/operator/jobs**', (route) => route.fulfill({ status: 403 }))
  await page.getByRole('button', { name: '이력 조회' }).click()
  await expect(page.getByRole('alert')).toHaveText('운영자 권한이 필요합니다.')
  await expect(page.getByRole('table')).toHaveCount(0)
  await expect(page.getByRole('button')).toHaveCount(0)
})
