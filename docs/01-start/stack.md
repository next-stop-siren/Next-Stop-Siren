# 기술 구성과 실행 경계

**Rev 2 · 2026-12-02 (KST)** · 코드 대조 기준: [`4c0ba560`](https://github.com/next-stop-siren/Next-Stop-Siren/tree/4c0ba560ab14df8db69dd97ff8f43bb86aeaf606) · B71-DOC-032 후속 정합성 수정

[서비스 범위와 가치](service-scope.md)를 실제 코드와 연결해 읽는 안내다. 아래 선택 이유는 현재 기능·운영 규모에 대한 설계 설명이며 프레임워크 비교 벤치마크나 미래 수용량을 입증한 결과가 아니다. HTTP 계약은 [API](../04-reference/api.md), 저장 구조는 [DB 설계](../04-reference/database.md)가 기준이다.

## 현재 구성과 선택의 근거

| 구성 | 현재 역할과 맞는 이유 | 선택에 따르는 제약 |
| --- | --- | --- |
| React·TypeScript·Vite | 로그인·홈·대화·구독 상태를 컴포넌트/훅으로 관리하고 API 형식을 타입으로 연결한다. 정적 빌드를 Nginx로 제공한다. | 타입만으로 실제 HTTP·회원 전환·접근성을 보장하지 않아 단위/브라우저 검사가 필요하다. |
| FastAPI·Pydantic | 요청 검증·오류·인증 의존성을 API 경계에 두고 라우터/서비스/저장소를 나눈다. | DB는 동기 Session, 생성은 별도 thread 기반 worker다. 앱 전체를 비동기 I/O로 구현한 것은 아니다. |
| PostgreSQL·SQLAlchemy 2.x | 사용자 소유권·관계/FK·질문 키·실행권·예약/정산을 트랜잭션과 잠금으로 처리하고 작업을 재시작 뒤에도 읽는다. | 외부 제공자 호출 중에는 DB 세션·잠금을 유지하지 않는다. 기존 스키마 변경은 별도 절차가 필요하다. |
| SSE + HTTP 접수/조회 | 질문 접수와 생성 수명을 분리하고 서버가 진행 조각·작업/한도 변경을 단방향으로 전달한다. | access 갱신·재연결 snapshot이 필요하며 놓친 delta 전체 재생은 제공하지 않는다. |
| PyJWT·Authlib·Argon2id | access/refresh 구분, Google OIDC 검증, 비밀번호 해시를 전용 라이브러리로 수행한다. | 서명 키·client·쿠키/Origin·실제 provider 확인은 운영 책임이며 패키지 존재만으로 보안을 검증했다고 보지 않는다. |
| 단일 EC2·Docker Compose·Nginx | 파일럿에서 정적 웹·API·DB를 한 호스트에 두고 HTTPS·프록시·이미지 버전을 관리한다. | 호스트 장애의 공통 영향, DB 볼륨/백업, 프로세스 메모리 상태와 자원 제약을 함께 관리해야 한다. 고가용성 구성은 아니다. |

의존성의 정확한 고정 버전은 [`frontend/package.json`](../../frontend/package.json)·잠금 파일과 [`backend/pyproject.toml`](../../backend/pyproject.toml)·`uv.lock`을 따른다. 실제 제공자는 기본 mock이며 서버의 명시적 Codyssey 선택은 [AI 기준](../04-reference/ai.md#서버-제공자-선택-b71-obs-026)을 따른다.

## 실제 요청 경로

다음은 운영 Compose 구성의 요청 경로다. 로컬 개발에서는 Nginx 대신 Vite 프록시가 API로 전달하고 개발·테스트 PostgreSQL을 별도로 사용한다.

```mermaid
flowchart LR
  B["브라우저 · React"]
  N["Nginx · HTTPS / 정적 파일"]
  A["FastAPI · 인증/소유권 · 접수/조회"]
  D[("PostgreSQL · 대화/작업/예약")]
  W["앱 내부 ChatJobWorker"]
  P["MockProvider 기본 / Codyssey 명시 선택"]
  E["회원별 ChatEvents · 프로세스 메모리"]
  B -->|"정적 웹 · POST 질문 · GET 구독/조회"| N
  N -->|"/api 요청"| A
  A -->|"질문/작업/두 기간 예약 · commit"| D
  A -->|"새 접수 202 · 조회 응답 · SSE"| N
  N -->|"응답 · SSE 전달"| B
  A -->|"GET events 별도 구독 등록"| E
  D -->|"대기 작업 읽기 · 실행권 확보"| W
  W -->|"세션 밖 생성 요청"| P
  P -->|"조각 / 종료 / 오류"| W
  W -->|"최종 상태/답변/정산 · commit"| D
  W -->|"임시 delta · 최종 결과는 commit 뒤"| E
  E -->|"snapshot / job / delta / limits"| A
```

1. [`conversations.py`](../../backend/app/api/conversations.py)는 검증한 사용자와 소유 대화를 기준으로 질문·작업·예약을 저장한다. 새 접수는 생성 완료를 기다리지 않고 `202`를 반환한다. 같은 키의 재조회는 기존 작업을 반환하며 종결 뒤에는 `200`일 수 있다.
2. [`main.py`](../../backend/app/main.py)가 앱 수명과 함께 [`ChatJobWorker`](../../backend/app/services/chat_runner.py)를 시작한다. worker는 DB에서 실행권을 얻고 완료 쌍 문맥을 읽은 뒤 세션 밖에서 제공자를 호출한다. 결과 저장·정산은 다시 짧은 트랜잭션으로 처리한다.
3. [`ChatEvents`](../../backend/app/api/chat_events.py)와 [`/api/chat/events`](../../backend/app/api/chat.py)는 회원별 구독에 임시 delta와 저장된 결과를 전달한다. 저장 실패를 완료 알림으로 바꾸지 않는다. 화면은 재접속 snapshot·작업 조회·저장 이력을 대조한다. DB의 영속 대기열과 프로세스 메모리의 실시간 구독은 별개다.
4. [`nginx.conf`](../../deploy/nginx/nginx.conf)는 `/api`를 backend로 전달하고 SSE buffering/cache를 끈다. [`useMemberChat`](../../frontend/src/features/member-chat/useMemberChat.ts)과 [`useChatEvents`](../../frontend/src/features/member-chat/useChatEvents.ts)가 접수 결과·구독·재조회와 화면 수명을 연결한다.

## 자주 묻는 설계 질문

| 질문 | 현재 답과 검증 경계 |
| --- | --- |
| 사용자가 늘면 worker 수만 늘리면 되는가? | 현재 배포 구성의 기본은 Uvicorn 1개, 내부 worker의 `max_members=4`, 회원당 실행 1개다. 이는 사용자 수용량이 아니다. 여러 프로세스로 늘리기 전 메모리 기반 구독·로그인/가입 제한 공유와 DB 연결/잠금, 배포 교체 경로를 검토해야 한다. |
| 캐시를 쓰는가? | Nginx는 해시 정적 asset을 오래 캐시하고 index는 재검증하게 한다. API/SSE 응답 캐시는 끄며, 답변 재사용용 공유 캐시는 현재 구성에 없다. 같은 키의 재조회는 DB의 기존 작업 반환이지 AI 답변 캐시가 아니다. 향후 캐시는 사용자 격리·법령 변경·만료/무효화 기준부터 정한다. |
| 외부 AI가 실패하거나 느리면? | 생성 기한은 30초이고 실패·불완전 종료는 완료 답변으로 저장하지 않는다. 결과 불명은 조정 전 예약을 유지한다. 자동 재시도·다른 모델 대체는 하지 않으며 수동 재시도와 같은 키 재조회를 구분한다. 제공자 쪽 생성·요금 차감 중단까지 보장하지 않는다. |
| 회원 한도가 비용도 제한하는가? | 일일 400회·6시간 100회, 시도 간격 10초, 입력 문맥 16,000자는 서로 다른 제한이다. 호출/문자 수는 제공자 토큰·비용의 확정 상한이 아니다. 파일럿 예산·중단 기준은 [AI 운영 기준](../04-reference/ai.md#개인-키와-파일럿-예산)을 따른다. |
| 비동기 작업은 무엇이 다른가? | HTTP 접수·DB 영속 작업·제공자 생성·회원 구독의 수명을 나눈다. 화면 연결이 끊겨도 작업은 계속되고 결과는 재조회한다. SSE endpoint의 비동기 응답과 동기 ORM/thread worker를 구분하며, 실행 중 취소 기능이 있다고 설명하지 않는다. |
| 보안은 어떤 경계로 지키는가? | 서버가 JWT와 소유권을 확인하고 refresh는 HttpOnly 쿠키·Origin/CSRF로 보호하고 운영 HTTPS에서는 Secure를 필수로 한다. access는 화면 메모리에 두며 logout 뒤 기존 access의 잔여 유효 시간은 남을 수 있다. 비밀값을 frontend로 전달하지 않고 Nginx가 전달 IP를 덮어쓴다. 상세 [인증 계약](../04-reference/authentication.md)·[프록시 경계](../../deploy/README.md#프록시로그)를 지키되 별도 보안 감사 완료를 주장하지 않는다. |
| 기다리거나 실패할 때 UX는? | 대기/정지/실행 상태·한도·허용 동작을 보여 주고 임시 출력과 저장 답변을 구분한다. 응답 유실에는 같은 요청 키로 확인하며 로그아웃/회원 전환의 늦은 응답이 이전 기록을 노출하지 않게 한다. 홈에서 대화를 자동 선택하지 않고 사용자의 명시적 선택을 따른다. |
| 접근성은 어떻게 확인하는가? | 이름 있는 입력·버튼, 상태/오류 안내, 모달 초점·Tab 순환·Escape/초점 복귀를 구현하고 [키보드 E2E](../../frontend/e2e/auth-modal-keyboard.spec.ts)와 [Home fixture](../../frontend/e2e/home.spec.ts)가 있다. 전체 보조기기·WCAG 적합성 검증을 마친 것은 아니다. |
| 품질을 무엇으로 판단하는가? | Biome·TypeScript·Ruff·mypy와 단위/전용 DB/Playwright 검사를 CI에서 수행하도록 정의한다. 테스트 파일·fixture 존재, 특정 실행 통과, 운영 성공은 별개다. 변경마다 실제 명령·source·성공/실패/skip과 독립 검토를 남기며 [품질 지침](../03-development/quality.md)을 따른다. 이번 문서 변경은 코드 대조·링크/diff 검사이며 앱 테스트를 재실행하지 않았다. |
| 현재 인프라로 몇 명까지 가능한가? | 단일 EC2와 내부 API/DB, 외부 Nginx 구성이다. [#76 로컬 리허설](../../deploy/README.md#76-로컬-3인-mock-리허설-2026-11-25)의 합성 3인·짧은 mock 측정은 EC2 수용량·실제 AI 지연·가동률을 보장하지 않는다. CPU credit·메모리·디스크·장시간 구독·백업/복구를 실제 대상에서 측정해야 한다. |
| 다음 성장은 어떤 순서로 판단하는가? | 먼저 대상 사용자·답변 정확도/출처 평가·운영 목표와 병목을 측정한다. 그 결과로 공유 이벤트/제한 저장소, worker 분리·수평 확장, DB 연결/조회 최적화, 캐시·가용성 구성을 검토한다. 아직 채택·구현·검증하지 않은 설계를 현재 기능이나 확정 계획으로 표시하지 않는다. |

## 개발과 초기 DB

로컬은 Vite/Uvicorn을 호스트에서 실행하고 루트 Compose의 분리된 개발·테스트 PostgreSQL을 쓴다. [환경](environment.md)·[온보딩](onboarding.md)에 고정 도구와 테스트 DB 보호를 정리했다. `setup` → 인증 설정 → `db-init` → `dev` 순서이며, `create_all()` 자체는 등록 모델 12개의 누락 테이블만 생성한다. 현재 `db-init`·`db-init-test`는 이어서 같은 트랜잭션에서 기존 `lower(users.email)` 점유를 채우고 `users_email_guard` 트리거를 설치한다. 이메일 점유·확인 대기 2개를 포함한 구성과 기존 사용자·신원·세션·대화 이력을 보존하는 명시적 이행은 [DB 기준](../04-reference/database.md#이메일-소유-확인-스키마기존-db-이행-b71-obs-064)을 따른다. 운영/기존 DB에서 자동 시작 작업으로 초기화를 실행하지 않으며 변경 전 백업·쓰기 중지·승인된 적용/재점검이 필요하다. 그 밖의 기존 스키마 컬럼·제약 변경은 [데이터 보존·복구 절차](../../deploy/data-recovery.md)를 따른다. [DDL 참고안](../04-reference/database-reference.sql)은 12개 현재 모델의 완전한 실행 DDL이 아니다.

## 선택한 배포 구성

[`deploy/compose.yaml`](../../deploy/compose.yaml)은 Nginx만 80/443을 공개하고 backend는 proxy/database 네트워크, DB는 내부 database 네트워크에 연결한다. PostgreSQL 볼륨은 영속 저장소이며 별도 백업을 대신하지 않는다. 수동 Actions·GHCR digest·OIDC/SSM 배포, source별 gate/readiness·실패 중단·수동 복구는 [운영 지침](../../deploy/README.md)과 [Actions 절차](../../deploy/actions/README.md)를 따른다. `/api/ready`는 DB·앱 인증/가입 설정·제품 테이블/컬럼·활성 이메일 가드 트리거·worker를 읽기 전용으로 검사하며 실제 Google/AI·로그인/채팅 전체 성공 검사가 아니다.

단일 호스트 장애·메모리 기반 구독/요청 제한·재시작 초기화와 worker 종료 대기는 남는 운영 제약이다. 준비·시험 배포·운영 보고와 독립 검증, 최신 main·배포 workflow·실제 이미지 source를 구별한다. 날짜가 있는 기존 [운영 인계](../../deploy/README.md#현재-운영-인계-2026-11-25-kst)의 미실행 항목을 이번 문서에서 완료로 바꾸지 않는다.

## 변경 이력

| Rev | 일자 (KST) | 변경과 근거 |
| --- | --- | --- |
| 1 | 2026-11-30 | B71-DOC-032. 기존 기술 구성 문서에 실제 접수/DB/worker/구독 흐름도, 선택 근거와 제약, 설계 Q&A를 정리했다. 코드 `aea1bf13`과 기존 #76 기록을 대조했으며 최초 문서 Rev를 기록한다. |
| 2 | 2026-12-02 | `4c0ba560`과 대조해 등록 모델 12개와 `db-init`의 누락 테이블 생성 후 이메일 점유/트리거 설치, 기존 DB 이행·readiness 경계를 정정했다. 과거 Rev와 요청 흐름도는 유지했다. |
