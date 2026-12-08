import { type FormEvent, type ReactNode, useEffect, useState } from 'react'
import './operatorRuntime.css'

const FIVE_MINUTES = 300
const requestCounts = {
  submitted: '접수',
  completed: '완료',
  failed: '실패',
  interrupted: '중단',
  canceled: '취소',
  expired: '만료',
} as const

const jobStates = {
  queued: '대기',
  running: '실행',
  paused: '정지',
  completed: '완료',
  failed: '실패',
  interrupted: '중단',
  canceled: '취소',
  expired: '만료',
} as const

const failureCategories = {
  provider_failure: '제공자 실패',
  provider_timeout: '제공자 시간 초과',
  provider_error: '제공자 오류',
  provider_http_429: '제공자 요청 제한',
  provider_stream_interrupted: '제공자 스트림 중단',
  worker_interrupted: '실행기 중단',
  queue_expired: '대기 기한 만료',
} as const

type RequestCounts = Record<keyof typeof requestCounts, number>
type Usage = {
  status: 'ok' | 'failed'
  used_bytes: number | null
  total_bytes: number | null
}
type HostSample = {
  sampled_at: number
  cpu: { status: 'ok' | 'gap' | 'failed'; percent: number | null; interval_seconds: number | null }
  memory: Usage
  disk: Usage
}
type HostMetrics = {
  status: 'missing' | 'invalid' | 'stale' | 'fresh'
  data: { schema_version: 1; samples: HostSample[] } | null
}
type Runtime = {
  snapshot: { pending: number; running: number; oldest_wait_seconds: number | null }
  window: {
    started_at: string
    ended_at: string
    buckets: ({ started_at: string } & RequestCounts)[]
    counts: RequestCounts
  }
  host: HostMetrics
}
type OperatorJob = {
  id: string
  kind: 'question' | 'retry'
  state: keyof typeof jobStates
  accepted_at: string
  started_at: string | null
  provider_started_at: string | null
  first_visible_text_at: string | null
  finished_at: string | null
  failure_category: keyof typeof failureCategories | null
}
type JobPage = { items: OperatorJob[]; next_cursor: string | null }
type AccessProps = { token: string; onDenied: (message: string) => void }
type Resource<T> = { path: string; revision: number; value?: T; failure?: string }

const timestamp = new Intl.DateTimeFormat('ko-KR', {
  timeZone: 'Asia/Seoul',
  month: 'numeric',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23',
})
const percent = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 1 })
const requestEntries = Object.entries(requestCounts) as [keyof typeof requestCounts, string][]

function RuntimeTime({ at }: { at: string | null }) {
  if (at === null) return '—'
  return <time dateTime={at}>{timestamp.format(new Date(at))}</time>
}

function useOperatorResource<T>(path: string, revision: number, { token, onDenied }: AccessProps) {
  const [result, setResult] = useState<Resource<T>>()
  useEffect(() => {
    const controller = new AbortController()
    let active = true
    const timer = window.setTimeout(() => controller.abort(), 10_000)
    fetch(path, {
      headers: { Authorization: `Bearer ${token}` },
      signal: controller.signal,
      cache: 'no-store',
    })
      .then(async (response) => {
        if (response.status === 401 || response.status === 403) {
          if (active) onDenied(response.status === 401 ? '로그인 세션을 확인해 주세요.' : '운영자 권한이 필요합니다.')
          return
        }
        if (!response.ok) throw new Error()
        const value: T = await response.json()
        if (active) setResult({ path, revision, value })
      })
      .catch(() => {
        if (!active) return
        const failure = controller.signal.aborted ? '조회 시간이 초과됐습니다.' : '자료를 불러오지 못했습니다.'
        setResult({ path, revision, failure })
      })
      .finally(() => window.clearTimeout(timer))
    return () => {
      active = false
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [path, revision, token, onDenied])

  return result?.path === path && result.revision === revision ? result : undefined
}

function ScrollableTable({ label, children }: { label: string; children: ReactNode }) {
  return (
    // biome-ignore lint/a11y/noNoninteractiveTabindex: The scroll region needs keyboard focus for horizontal scrolling.
    <section className="operator-table-scroll" tabIndex={0} aria-label={label}>
      <table>{children}</table>
    </section>
  )
}

function HostUsage({ usage }: { usage: Usage | undefined }) {
  if (!usage) return '수집 공백'
  if (usage.status !== 'ok' || usage.used_bytes === null || !usage.total_bytes) return '측정 실패'
  return (
    <>
      {percent.format((usage.used_bytes / usage.total_bytes) * 100)}%{' '}
      <small>
        ({percent.format(usage.used_bytes / 2 ** 30)} / {percent.format(usage.total_bytes / 2 ** 30)} GiB)
      </small>
    </>
  )
}

function CpuUsage({ cpu }: { cpu: HostSample['cpu'] | undefined }) {
  if (!cpu || cpu.status === 'gap') return '수집 공백'
  if (cpu.status === 'failed' || cpu.percent === null) return '측정 실패'
  return (
    <>
      {percent.format(cpu.percent)}% <small>({cpu.interval_seconds}초 평균)</small>
    </>
  )
}

function HostTrend({ host, endedAt, now }: { host: HostMetrics; endedAt: string; now: number }) {
  const samples = host.data?.samples ?? []
  const latest = samples.at(-1)
  const stale = host.status === 'stale' || (latest !== undefined && now / 1000 - latest.sampled_at > 600)
  const bySlot = new Map(samples.map((sample) => [Math.floor(sample.sampled_at / FIVE_MINUTES), sample]))
  const lastSlot = Math.floor(Date.parse(endedAt) / 1000 / FIVE_MINUTES)
  return (
    <section aria-labelledby="operator-host-heading">
      <h2 id="operator-host-heading">호스트 자원 추이</h2>
      {host.status === 'missing' && <p>호스트 수집 자료가 없습니다.</p>}
      {host.status === 'invalid' && <p>호스트 수집 자료를 읽을 수 없습니다.</p>}
      {latest && (
        <p>
          마지막 수집 <RuntimeTime at={new Date(latest.sampled_at * 1000).toISOString()} /> KST
        </p>
      )}
      {stale && <p>마지막 수집이 10분 넘게 지연됐습니다.</p>}
      <ScrollableTable label="호스트 자원 표">
        <caption>최근 1시간의 5분 구간 시작 시각 (KST)</caption>
        <thead>
          <tr>
            <th scope="col">구간</th>
            <th scope="col">CPU 평균</th>
            <th scope="col">메모리</th>
            <th scope="col">디스크</th>
          </tr>
        </thead>
        <tbody>
          {Array.from({ length: 12 }, (_, index) => {
            const slot = lastSlot - index
            const sample = bySlot.get(slot)
            return (
              <tr key={slot}>
                <th scope="row">
                  <RuntimeTime at={new Date(slot * FIVE_MINUTES * 1000).toISOString()} />
                </th>
                <td>
                  <CpuUsage cpu={sample?.cpu} />
                </td>
                <td>
                  <HostUsage usage={sample?.memory} />
                </td>
                <td>
                  <HostUsage usage={sample?.disk} />
                </td>
              </tr>
            )
          })}
        </tbody>
      </ScrollableTable>
    </section>
  )
}

function RequestTrend({ data }: { data: Runtime }) {
  const { snapshot, window } = data
  return (
    <section aria-labelledby="operator-queue-heading">
      <h2 id="operator-queue-heading">채팅 대기열과 요청 추이</h2>
      <div className="operator-cards">
        <p>
          대기 <strong>{snapshot.pending}건</strong>
        </p>
        <p>
          실행 중 <strong>{snapshot.running}건</strong>
        </p>
        <p>
          최장 대기{' '}
          <strong>{snapshot.oldest_wait_seconds === null ? '대기 없음' : `${snapshot.oldest_wait_seconds}초`}</strong>
        </p>
      </div>
      <p>
        <RuntimeTime at={window.started_at} /> ~ <RuntimeTime at={window.ended_at} /> KST. 접수는 접수 시각, 결과는 종료
        시각의 구간에 집계합니다.
      </p>
      <ScrollableTable label="채팅 요청 추이 표">
        <caption>최근 1시간의 5분별 채팅 요청</caption>
        <thead>
          <tr>
            <th scope="col">구간 시작</th>
            {requestEntries.map(([key, label]) => (
              <th scope="col" key={key}>
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {[...window.buckets].reverse().map((bucket) => (
            <tr key={bucket.started_at}>
              <th scope="row">
                <RuntimeTime at={bucket.started_at} />
              </th>
              {requestEntries.map(([key]) => (
                <td key={key}>{bucket[key]}</td>
              ))}
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">합계</th>
            {requestEntries.map(([key]) => (
              <td key={key}>{window.counts[key]}</td>
            ))}
          </tr>
        </tfoot>
      </ScrollableTable>
    </section>
  )
}

const jobTimes = {
  accepted_at: '접수',
  started_at: '실행',
  provider_started_at: '제공자 호출',
  first_visible_text_at: '첫 텍스트 수신',
  finished_at: '종료',
} as const
const jobTimeEntries = Object.entries(jobTimes) as [keyof typeof jobTimes, string][]

function toKstInstant(value: string) {
  if (!value) return ''
  const instant = new Date(`${value}+09:00`)
  return Number.isNaN(instant.getTime()) ? null : instant.toISOString()
}

function OperatorJobs(props: AccessProps) {
  const [query, setQuery] = useState('')
  const [cursors, setCursors] = useState<(string | null)[]>([null])
  const [revision, setRevision] = useState(0)
  const [dateError, setDateError] = useState('')
  const params = new URLSearchParams(query)
  const pageCursor = cursors.at(-1)
  if (pageCursor) params.set('cursor', pageCursor)
  const result = useOperatorResource<JobPage>(`/api/operator/jobs?${params}`, revision, props)

  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const from = toKstInstant(String(fields.get('from')))
    const to = toKstInstant(String(fields.get('to')))
    if (from === null || to === null) {
      setDateError('조회 시각을 확인해 주세요.')
      return
    }
    if (from && to && from >= to) {
      setDateError('끝 시각을 시작 시각보다 늦게 입력해 주세요.')
      return
    }
    setDateError('')
    const params = new URLSearchParams()
    if (from) params.set('from', from)
    if (to) params.set('to', to)
    for (const key of ['outcome', 'failure_category']) {
      const value = fields.get(key)
      if (value) params.set(key, String(value))
    }
    setQuery(params.toString())
    setCursors([null])
    setRevision((value) => value + 1)
  }

  return (
    <section aria-labelledby="operator-jobs-heading">
      <h2 id="operator-jobs-heading">요청 상세 이력</h2>
      <p>
        접수 시각 기준입니다. 기간을 비우면 최근 1시간을 조회합니다. 첫 텍스트는 제공자에서 서버에 도착한 시각입니다.
      </p>
      <form className="operator-job-filters" onSubmit={apply}>
        <label>
          시작 (KST, 포함)
          <input type="datetime-local" name="from" />
        </label>
        <label>
          끝 (KST, 제외)
          <input type="datetime-local" name="to" />
        </label>
        <div className="operator-job-filter">
          <label htmlFor="operator-job-outcome">상태</label>
          <select id="operator-job-outcome" name="outcome">
            <option value="">전체</option>
            {Object.entries(jobStates).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div className="operator-job-filter">
          <label htmlFor="operator-job-failure">실패 유형</label>
          <select id="operator-job-failure" name="failure_category">
            <option value="">전체</option>
            {Object.entries(failureCategories).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <button type="submit">이력 조회</button>
      </form>
      {dateError && <p role="alert">{dateError}</p>}
      {!result && <p role="status">요청 이력을 조회 중입니다.</p>}
      {result?.failure && (
        <p role="alert">
          요청 이력 {result.failure}{' '}
          <button type="button" onClick={() => setRevision((value) => value + 1)}>
            다시 시도
          </button>
        </p>
      )}
      {result?.value && (
        <>
          {result.value.items.length === 0 ? (
            <p>조건에 맞는 요청이 없습니다.</p>
          ) : (
            <ScrollableTable label="요청 상세 표">
              <caption>최근 접수 순 · 한 페이지 최대 20건 · 시각 KST</caption>
              <thead>
                <tr>
                  <th scope="col">요청 ID</th>
                  <th scope="col">유형</th>
                  <th scope="col">상태</th>
                  {jobTimeEntries.map(([key, label]) => (
                    <th key={key} scope="col">
                      {label}
                    </th>
                  ))}
                  <th scope="col">실패 유형</th>
                </tr>
              </thead>
              <tbody>
                {result.value.items.map((job) => (
                  <tr key={job.id}>
                    <th scope="row">
                      <code>{job.id}</code>
                    </th>
                    <td>{job.kind === 'retry' ? '재시도' : '새 질문'}</td>
                    <td>{jobStates[job.state]}</td>
                    {jobTimeEntries.map(([key]) => (
                      <td key={key}>
                        <RuntimeTime at={job[key]} />
                      </td>
                    ))}
                    <td>{job.failure_category === null ? '—' : failureCategories[job.failure_category]}</td>
                  </tr>
                ))}
              </tbody>
            </ScrollableTable>
          )}
          <nav className="operator-job-pagination" aria-label="요청 상세 페이지">
            <button
              type="button"
              disabled={cursors.length === 1}
              onClick={() => setCursors((pages) => pages.slice(0, -1))}
            >
              이전
            </button>
            <span>{cursors.length} 페이지</span>
            <button
              type="button"
              disabled={!result.value.next_cursor}
              onClick={() => {
                const next = result.value?.next_cursor
                if (next) setCursors((pages) => [...pages, next])
              }}
            >
              다음
            </button>
          </nav>
        </>
      )}
    </section>
  )
}

export default function OperatorRuntime({ now, ...props }: AccessProps & { now: number }) {
  const [revision, setRevision] = useState(0)
  const result = useOperatorResource<Runtime>('/api/operator/runtime', revision, props)
  return (
    <>
      {!result && <p role="status">운영 지표를 조회 중입니다.</p>}
      {result?.failure && (
        <p role="alert">
          운영 지표 {result.failure}{' '}
          <button type="button" onClick={() => setRevision((value) => value + 1)}>
            다시 시도
          </button>
        </p>
      )}
      {result?.value && (
        <>
          <RequestTrend data={result.value} />
          <HostTrend host={result.value.host} endedAt={result.value.window.ended_at} now={now} />
        </>
      )}
      <OperatorJobs {...props} />
    </>
  )
}
