import { useEffect, useState } from 'react'
import { useAuth } from '../auth/AuthContext'
import OperatorRuntime from './OperatorRuntime'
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
const checkStatus: Record<string, string> = {
  ok: '정상',
  not_configured: '설정되지 않음',
  unavailable: '연결할 수 없음',
  unknown: '확인할 수 없음',
  missing_tables: '필수 테이블 누락',
  missing_columns: '필수 열 누락',
  missing_email_guard: '이메일 보호 검사 누락',
  invalid_admin_flag: '운영자 권한 설정 오류',
  disabled: '비활성화됨',
  not_started: '시작되지 않음',
  stopped: '중지됨',
  starting: '시작 중',
  stalled: '최근 실행 확인 없음',
}
const probeStatus: Record<string, string> = {
  TIMEOUT: '응답 시간 초과',
  NETWORK_OR_TLS_ERROR: '네트워크 또는 TLS 오류',
}
const timestamp = new Intl.DateTimeFormat('ko-KR', {
  timeZone: 'Asia/Seoul',
  dateStyle: 'medium',
  timeStyle: 'medium',
})

class OperatorHttpError extends Error {
  constructor(readonly status: number) {
    super()
  }
}

function Time({ at }: { at: number | null }) {
  if (at === null) return '관측 없음'

  const date = new Date(at * 1000)
  return <time dateTime={date.toISOString()}>{timestamp.format(date)} KST</time>
}

function probeLabel(result: string | null) {
  if (result === null) return '관측 없음'
  if (result.startsWith('HTTP_')) return `HTTP ${result.slice(5)}`
  return probeStatus[result] ?? '확인할 수 없음'
}

// Keyed by identity AND token: old data disappears immediately on logout/account
// change/token replacement, before a new request can complete.
function StatusPanel({ token }: { token: string }) {
  const [data, setData] = useState<OperatorStatus | null>(null)
  const [error, setError] = useState('')
  const [denied, setDenied] = useState('')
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
        if (!response.ok) throw new OperatorHttpError(response.status)
        const body: OperatorStatus = await response.json()
        if (active) setData(body)
      })
      .catch((failure: unknown) => {
        if (!active) return
        if (failure instanceof OperatorHttpError && (failure.status === 401 || failure.status === 403)) {
          setDenied(failure.status === 401 ? '로그인 세션을 확인해 주세요.' : '운영자 권한이 필요합니다.')
          return
        }
        setError(
          controller.signal.aborted
            ? '조회 시간이 초과됐습니다. 다시 시도해 주세요.'
            : '운영 상태와 장애·복구 이력을 불러오지 못했습니다.',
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
    data?.monitor.status === 'fresh' &&
    monitor &&
    now / 1000 - Math.min(monitor.generated_at, monitor.observed_at ?? 0) > 600
      ? 'stale'
      : data?.monitor.status
  if (denied) return <p role="alert">{denied}</p>
  if (!data && !error && revision === 0) return <p role="status">운영 상태 조회 중…</p>

  return (
    <>
      <div className="operator-toolbar">
        {data && (
          <p>
            상태 조회 시각 <Time at={data.checked_at} />
          </p>
        )}
        <button
          type="button"
          aria-disabled={busy}
          onClick={() => {
            if (busy) return
            setBusy(true)
            setRevision((value) => value + 1)
          }}
        >
          상태 새로고침
        </button>
        {busy && <p role="status">운영 상태 조회 중…</p>}
      </div>
      {error && <p role="alert">{error}</p>}
      {data && (
        <>
          {aged && <p role="status">조회 후 1분이 지났습니다. 현재 상태는 새로고침해 확인해 주세요.</p>}
          <section aria-labelledby="current-heading">
            <h2 id="current-heading">서버 상태 점검</h2>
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
                  <dd>{checkStatus[value] ?? '확인할 수 없음'}</dd>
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
                  <dd>
                    <Time at={monitor.generated_at} />
                  </dd>
                </div>
                <div>
                  <dt>마지막 관측</dt>
                  <dd>
                    <Time at={monitor.observed_at} />
                  </dd>
                </div>
                <div>
                  <dt>관측 결과</dt>
                  <dd>{probeLabel(monitor.probe_result)}</dd>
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
            {monitor?.window_started_at != null && (
              <p>
                관측 범위 시작 <Time at={monitor.window_started_at} />
              </p>
            )}
            {monitorState === 'stale' && <p>마지막으로 확보한 이력입니다. 더 최근 기록은 확인할 수 없습니다.</p>}
            {monitorState === 'missing' && <p>모니터에서 받은 이력 자료가 없습니다.</p>}
            {monitorState === 'invalid' && <p>이력 자료를 읽을 수 없어 기록을 표시할 수 없습니다.</p>}
            {monitorState === 'empty' && <p>모니터가 보존 범위에서 수집한 이력이 없습니다.</p>}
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
                      <td>
                        <Time at={event.at} />
                      </td>
                      <td>{event.kind === 'incident' ? '장애 관측' : '복구 관측'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              monitorState !== 'empty' && monitor && <p>이 자료에 기록된 장애·복구 관측이 없습니다.</p>
            )}
          </section>
          <OperatorRuntime now={now} token={token} onDenied={setDenied} />
        </>
      )}
    </>
  )
}

export default function OperatorPage() {
  const { status, accessToken, user } = useAuth()
  return (
    <main className="operator-page">
      <header>
        <a href="/">교통법 AI 홈</a>
        <h1>운영자 대시보드</h1>
      </header>
      {status === 'checking' ? (
        <p role="status">로그인 확인 중…</p>
      ) : status === 'authenticated' && accessToken ? (
        <StatusPanel key={`${user?.id}:${accessToken}`} token={accessToken} />
      ) : (
        <p role="alert">로그인이 필요합니다.</p>
      )}
    </main>
  )
}
