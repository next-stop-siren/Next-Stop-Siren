// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import OperatorPage from './OperatorPage'
const state = vi.hoisted(() => ({ status: 'authenticated', accessToken: 'operator-token', user: { id: '101' } }))
vi.mock('../auth/AuthContext', () => ({ useAuth: () => state }))
vi.mock('../auth/AuthModal', () => ({ default: () => <div>로그인 모달</div> }))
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
beforeEach(() => {
  Object.assign(state, { status: 'authenticated', accessToken: 'operator-token', user: { id: '101' } })
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})
describe('operator dashboard', () => {
  it('requires login before fetching and opens existing login UI', () => {
    state.status = 'guest'
    const fetcher = vi.fn()
    vi.stubGlobal('fetch', fetcher)
    render(<OperatorPage />)
    fireEvent.click(screen.getByRole('button', { name: '로그인' }))
    expect(screen.getByText('로그인 모달')).toBeTruthy()
    expect(fetcher).not.toHaveBeenCalled()
  })
  it('shows real contract readiness and newest-first observed history', async () => {
    const fetcher = vi.fn().mockResolvedValue(Response.json(body))
    vi.stubGlobal('fetch', fetcher)
    render(<OperatorPage />)
    await screen.findByText('준비 미완료')
    expect(screen.getByText('HTTP_200')).toBeTruthy()
    expect(screen.getAllByRole('row')[1].textContent).toContain('복구 관측')
    expect(fetcher.mock.calls[0][1].headers.Authorization).toBe('Bearer operator-token')
    fireEvent.click(screen.getByRole('button', { name: '상태 새로고침' }))
    await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(2))
  })
  it.each(['missing', 'empty', 'invalid', 'stale'])('labels %s without fabricated history', async (status) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ ...body, monitor: { status, data: null } })))
    render(<OperatorPage />)
    await screen.findByText('준비 미완료')
    expect(screen.queryByRole('table')).toBeNull()
    expect(screen.getByText(/표시할 장애·복구 관측 기록이 없습니다/)).toBeTruthy()
    expect(screen.getByRole('status').textContent).not.toBe('최근 모니터 관측 자료입니다.')
  })
  it('rejects unauthorized and allows retry after network failure', async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(new Response('', { status: 403 }))
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValue(Response.json(body))
    vi.stubGlobal('fetch', fetcher)
    render(<OperatorPage />)
    await screen.findByText('운영자 권한이 필요합니다.')
    expect(screen.queryByRole('table')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: '상태 새로고침' }))
    await screen.findByRole('alert')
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
