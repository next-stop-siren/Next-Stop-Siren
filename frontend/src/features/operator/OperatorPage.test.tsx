// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import OperatorPage from './OperatorPage'
const state = vi.hoisted(() => ({ status: 'authenticated', accessToken: 'operator-token', user: { id: '101' } }))
vi.mock('../auth/AuthContext', () => ({ useAuth: () => state }))
const now = Math.floor(Date.now() / 1000)
const body = {
  checked_at: now,
  health: 'ok',
  ready: false,
  checks: { database: 'ok', auth: 'ok', schema: 'ok', worker: 'disabled' },
  monitor: {
    status: 'fresh',
    data: {
      generated_at: now,
      observed_at: now - 20,
      probe_result: 'HTTP_200',
      consecutive_failures: 0,
      active_incident: false,
      window_started_at: now - 300,
      events: [
        { at: now - 200, kind: 'incident' },
        { at: now - 20, kind: 'recovery' },
      ],
    },
  },
}
function withRuntimeFixture(status: () => Promise<Response>) {
  return vi.fn((path: string, _request?: RequestInit) => {
    if (path === '/api/operator/status') return status()
    // Runtime UI is exercised by the operator browser fixture.
    return new Promise<Response>(() => {})
  })
}

beforeEach(() => {
  Object.assign(state, { status: 'authenticated', accessToken: 'operator-token', user: { id: '101' } })
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})
describe('operator dashboard', () => {
  it('requires login before fetching and offers only the home link', () => {
    state.status = 'guest'
    const fetcher = vi.fn()
    vi.stubGlobal('fetch', fetcher)
    render(<OperatorPage />)
    expect(screen.getByRole('alert').textContent).toBe('로그인이 필요합니다.')
    expect(screen.getByRole('link', { name: '교통법 AI 홈' }).getAttribute('href')).toBe('/')
    expect(screen.queryByRole('button')).toBeNull()
    expect(fetcher).not.toHaveBeenCalled()
  })
  it('shows real contract readiness and newest-first observed history', async () => {
    const fetcher = withRuntimeFixture(async () => Response.json(body))
    vi.stubGlobal('fetch', fetcher)
    render(<OperatorPage />)
    await screen.findByText('준비 미완료')
    expect(screen.getByText('HTTP 200')).toBeTruthy()
    expect(screen.getByText('비활성화됨')).toBeTruthy()
    expect(screen.getByText('상태 조회 시각').querySelector('time')?.dateTime).toBe(new Date(now * 1000).toISOString())
    expect(screen.getAllByRole('row')[1].textContent).toContain('복구 관측')
    expect(fetcher.mock.calls[0][1]?.headers).toEqual({ Authorization: 'Bearer operator-token' })
    fireEvent.click(screen.getByRole('button', { name: '상태 새로고침' }))
    await waitFor(() => expect(fetcher.mock.calls.filter(([path]) => path === '/api/operator/status')).toHaveLength(2))
  })
  it.each([
    ['missing', '모니터에서 받은 이력 자료가 없습니다.'],
    ['empty', '모니터가 보존 범위에서 수집한 이력이 없습니다.'],
    ['invalid', '이력 자료를 읽을 수 없어 기록을 표시할 수 없습니다.'],
    ['stale', '마지막으로 확보한 이력입니다. 더 최근 기록은 확인할 수 없습니다.'],
  ])('labels %s without fabricated history', async (status, historyMessage) => {
    vi.stubGlobal(
      'fetch',
      withRuntimeFixture(async () => Response.json({ ...body, monitor: { status, data: null } })),
    )
    render(<OperatorPage />)
    await screen.findByText('준비 미완료')
    expect(screen.queryByRole('table')).toBeNull()
    expect(screen.getByText(historyMessage)).toBeTruthy()
    expect(screen.getAllByRole('status').some((node) => node.textContent === '최근 모니터 관측 자료입니다.')).toBe(
      false,
    )
  })
  it.each([
    [401, '로그인 세션을 확인해 주세요.'],
    [403, '운영자 권한이 필요합니다.'],
  ])('offers home only after an HTTP %s denial', async (status, message) => {
    const fetcher = vi.fn().mockResolvedValue(new Response('', { status }))
    vi.stubGlobal('fetch', fetcher)
    render(<OperatorPage />)
    expect((await screen.findByRole('alert')).textContent).toBe(message)
    expect(screen.queryByRole('table')).toBeNull()
    expect(screen.queryByRole('button')).toBeNull()
    expect(screen.getByRole('link', { name: '교통법 AI 홈' })).toBeTruthy()
    expect(fetcher).toHaveBeenCalledTimes(1)
  })
  it('allows retry after network failure', async () => {
    const status = vi
      .fn()
      .mockRejectedValueOnce(new Error('offline'))
      .mockImplementation(async () => Response.json(body))
    vi.stubGlobal('fetch', withRuntimeFixture(status))
    render(<OperatorPage />)
    expect((await screen.findByRole('alert')).textContent).toBe('운영 상태와 장애·복구 이력을 불러오지 못했습니다.')
    expect(screen.queryByRole('table')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: '상태 새로고침' }))
    await screen.findByText('준비 미완료')
  })
  it('clears data across identities and ignores a late previous-account response', async () => {
    let resolve: (value: Response) => void = () => {}
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockImplementationOnce(
          () =>
            new Promise<Response>((done) => {
              resolve = done
            }),
        )
        .mockResolvedValue(new Response('', { status: 403 })),
    )
    const view = render(<OperatorPage />)
    state.user = { id: '202' }
    state.accessToken = 'other-token'
    view.rerender(<OperatorPage />)
    await screen.findByText('운영자 권한이 필요합니다.')
    await act(async () => resolve(Response.json(body)))
    expect(screen.queryByRole('table')).toBeNull()
    state.status = 'guest'
    view.rerender(<OperatorPage />)
    expect(screen.queryByText('운영자 권한이 필요합니다.')).toBeNull()
  })
})
