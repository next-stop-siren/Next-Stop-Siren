import { useEffect, useState } from 'react'
import { useAuth } from '../auth/AuthContext'
import AuthModal from '../auth/AuthModal'
import './operator.css'

type MonitorData = {
  generated_at: number
  observed_at: number | null
  probe_result: string | null
  consecutive_failures: number | null
  active_incident: boolean | null
  window_started_at: number | null
  events: { at: number; kind: 'incident' | 'recovery' }[]
}
type OperatorStatus = {
  checked_at: number
  health: 'ok'
  ready: boolean
  checks: Record<string, string>
  monitor: { status: 'missing' | 'invalid' | 'empty' | 'stale' | 'fresh'; data: MonitorData | null }
}
const monitorCopy = {
  missing: '모니터 자료가 없습니다. 내보내기 설정과 파일을 확인해 주세요.',
  invalid: '모니터 자료를 검증하거나 읽을 수 없습니다. 현재 상태로 간주하지 않습니다.',
  empty: '내보내기는 실행됐지만 보존 범위에 유효한 운영 관측이 없습니다.',
  stale: '모니터 자료가 10분 이상 지연됐습니다. 현재 상태를 보장하지 않습니다.',
  fresh: '최근 모니터 관측 자료입니다.',
}
const checkNames: Record<string, string> = {
  database: '데이터베이스',
  auth: '인증 설정',
  schema: '제품 스키마',
  worker: '대기열 실행기',
}
class OperatorHttpError extends Error {}

function time(at: number | null) {
  return at === null ? '관측 없음' : new Date(at * 1000).toLocaleString('ko-KR', { timeZoneName: 'short' })
}

// Keyed by identity AND token: old data disappears immediately on logout/account
// change/token replacement, before a new request can complete.
function StatusPanel({ token }: { token: string }) {
  const [data, setData] = useState<OperatorStatus | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(true)
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let active = true
    const timeout = window.setTimeout(() => controller.abort(), 10_000)
    setData(null)
    setError('')
    setBusy(true)
    fetch('/api/operator/status', {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store',
      signal: controller.signal,
    })
      .then(async (response) => {
        if (!response.ok) {
          throw new OperatorHttpError(
            response.status === 403
              ? '운영자 권한이 필요합니다.'
              : response.status === 401
                ? '로그인 세션을 확인해 주세요.'
                : '운영 상태를 불러오지 못했습니다.',
          )
        }
        const body: OperatorStatus = await response.json()
        if (active) setData(body)
      })
      .catch((failure: unknown) => {
        if (active)
          setError(
            controller.signal.aborted
              ? '조회 시간이 초과됐습니다. 다시 시도해 주세요.'
              : failure instanceof OperatorHttpError
                ? failure.message
                : '운영 상태를 불러오지 못했습니다.',
          )
      })
      .finally(() => {
        window.clearTimeout(timeout)
        if (active) setBusy(false)
      })
    return () => {
      active = false
      controller.abort()
      window.clearTimeout(timeout)
    }
  }, [token, revision])
  const monitor = data?.monitor.data
  // A page left open does not silently continue to claim current health.
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30_000)
    return () => window.clearInterval(timer)
  }, [])
  const aged = data !== null && now / 1000 - data.checked_at > 60
  const monitorState =
    data?.monitor.status === 'fresh' && monitor && now / 1000 - (monitor.observed_at ?? 0) > 600
      ? 'stale'
      : data?.monitor.status
  return (
    <>
      <button type="button" disabled={busy} onClick={() => setRevision((value) => value + 1)}>
        {busy ? '조회 중…' : '상태 새로고침'}
      </button>
      {error && <p role="alert">{error}</p>}
      {data && (
        <>
          <p>조회 시각: {time(data.checked_at)} · 자동 갱신하지 않습니다.</p>
          {aged && <p role="status">조회 후 1분이 지났습니다. 현재 상태는 새로고침해 확인해 주세요.</p>}
          <section aria-labelledby="current-heading">
            <h2 id="current-heading">조회 시점 서비스 상태</h2>
            <div className="operator-cards">
              <p>
                API 프로세스 <strong>응답 중</strong>
              </p>
              <p>
                요청 처리 준비 <strong>{data.ready ? '준비 완료' : '준비 미완료'}</strong>
              </p>
            </div>
            <dl>
              {Object.entries(data.checks).map(([key, value]) => (
                <div key={key}>
                  <dt>{checkNames[key] ?? key}</dt>
                  <dd>{value === 'ok' ? '정상' : value}</dd>
                </div>
              ))}
            </dl>
          </section>
          <section aria-labelledby="monitor-heading">
            <h2 id="monitor-heading">외부 준비 상태 모니터</h2>
            <p role="status">{monitorState && monitorCopy[monitorState]}</p>
            {monitor && (
              <dl>
                <div>
                  <dt>내보낸 시각</dt>
                  <dd>{time(monitor.generated_at)}</dd>
                </div>
                <div>
                  <dt>마지막 관측</dt>
                  <dd>{time(monitor.observed_at)}</dd>
                </div>
                <div>
                  <dt>관측 결과</dt>
                  <dd>{monitor.probe_result ?? '관측 없음'}</dd>
                </div>
                <div>
                  <dt>연속 실패</dt>
                  <dd>{monitor.consecutive_failures ?? '관측 없음'}</dd>
                </div>
                <div>
                  <dt>관측된 장애</dt>
                  <dd>
                    {monitor.active_incident === null ? '관측 없음' : monitor.active_incident ? '진행 중' : '없음'}
                  </dd>
                </div>
              </dl>
            )}
          </section>
          <section aria-labelledby="history-heading">
            <h2 id="history-heading">최근 장애·복구 관측</h2>
            <p>
              내보내기 기준 최근 7일의 최대 100건입니다. 모니터 관측 시각이며 정확한 장애 시작·종료 또는 알림 전송 확인
              시각이 아닙니다. journal 보존·조회 상한으로 일부 기록이 없을 수 있습니다.
            </p>
            {monitor && <p>관측 범위 시작: {time(monitor.window_started_at)}</p>}
            {monitor && monitor.events.length > 0 ? (
              <table>
                <caption>최근 관측부터 표시</caption>
                <thead>
                  <tr>
                    <th scope="col">관측 시각</th>
                    <th scope="col">변화</th>
                  </tr>
                </thead>
                <tbody>
                  {[...monitor.events].reverse().map((event) => (
                    <tr key={`${event.at}-${event.kind}`}>
                      <td>{time(event.at)}</td>
                      <td>{event.kind === 'incident' ? '장애 관측' : '복구 관측'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p>표시할 장애·복구 관측 기록이 없습니다. 장애가 없었다는 의미는 아닙니다.</p>
            )}
          </section>
        </>
      )}
    </>
  )
}

export default function OperatorPage() {
  const { status, accessToken, user } = useAuth()
  const [loginOpen, setLoginOpen] = useState(false)
  return (
    <main className="operator-page">
      <header>
        <a href="/">교통법 AI 홈</a>
        <h1>운영자 대시보드</h1>
        <p>서버에서 허용한 회원만 운영 상태를 조회할 수 있습니다.</p>
      </header>
      {status === 'checking' ? (
        <p role="status">로그인 확인 중…</p>
      ) : status === 'authenticated' && accessToken ? (
        <StatusPanel key={`${user?.id}:${accessToken}`} token={accessToken} />
      ) : (
        <>
          <p>로그인이 필요합니다.</p>
          <button type="button" onClick={() => setLoginOpen(true)}>
            로그인
          </button>
        </>
      )}
      {loginOpen && status === 'guest' && <AuthModal onClose={() => setLoginOpen(false)} />}
    </main>
  )
}
