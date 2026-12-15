# Next-Stop-Siren

파일럿은 2026년 12월 14일(KST)에 종료했다. 마지막 성공 배포는 12월 13일(KST), 커밋 `a437e9e`였다. EC2 인스턴스와 연결 디스크, DuckDNS 등록을 제거했고 파일럿 이미지 게시 및 배포 워크플로를 비활성화했다. 현재 접속할 수 있는 운영 사이트는 없다. [12월 13일 배포 기록](https://github.com/next-stop-siren/Next-Stop-Siren/actions/runs/49078690575) 로컬 실행 방법은 아래에 있다.

Next-Stop-Siren은 대한민국 교통법이 궁금한 사람이 자연어로 질문하고 본인의 대화 기록을 다시 확인하는 챗봇 프로젝트다. 기본 제공자는 무료 모의 응답이며, 서버에서 `CHAT_PROVIDER=codyssey`를 설정하면 실제 AI를 사용한다. 답변 정확성과 법령 최신성의 검증 범위는 서비스 문서에서 확인할 수 있다. [서비스 범위](docs/01-start/service-scope.md) · [기술 구성](docs/01-start/stack.md) · [API 기준](docs/04-reference/api.md) · [AI 연결 기준](docs/04-reference/ai.md)

## 파일럿 운영과 저장소 상태 (2026-12-12 KST)

아래는 12월 12일 당시의 배포·검증 기록이다.

- **배포와 `main`** — 12월 9일 성공한 파일럿 배포의 앱 소스는 `0a99363`이다. 당시 문서의 코드 기준은 그 뒤 변경이 병합된 `main`의 `078f76c`다. [12월 9일 배포](https://github.com/next-stop-siren/Next-Stop-Siren/actions/runs/48254485586) · [기준 `main` CI](https://github.com/next-stop-siren/Next-Stop-Siren/actions/runs/48848794622)
- **파일럿 사용자 확인** — 운영 담당자가 Google 가입, 새로고침 후 세션 유지, 로그아웃, 같은 계정 재로그인을 확인했다. 12월 6일 가입 확인 메일은 Gmail 받은편지함에, 재전송 메일은 스팸함에 도착했다. 메일함 도착은 서버의 SMTP 제출 결과와 별도로 운영 담당자가 확인했다. [파일럿 완료 기록 #73](https://github.com/next-stop-siren/Next-Stop-Siren/issues/73) · [메일 수신 기록 #138](https://github.com/next-stop-siren/Next-Stop-Siren/issues/138#issuecomment-7446591014)
- **AI 답변 확인** — 11월 28일 질문 1건의 답변 완료·저장, 새로고침 후 재조회, 일일·6시간 한도의 각 1회 차감을 확인했다. 배포 코드와 저장된 비모의 답변을 대조해 Codyssey `gpt-5.5` 스트림으로 판단했다. EC2 개별 요청 로그와 제공자 사용량·과금은 조회하지 않았다. [백엔드 지침의 파일럿 기록](docs/03-development/backend.md#s11-gpt-어댑터와-격리-스모크-시험)
- **완료 범위** — 회원 채팅 화면 연결 [#65](https://github.com/next-stop-siren/Next-Stop-Siren/issues/65), 인증·대기열 통합 검증 [#19](https://github.com/next-stop-siren/Next-Stop-Siren/issues/19)·[#54](https://github.com/next-stop-siren/Next-Stop-Siren/issues/54), 파일럿 운영 [#73](https://github.com/next-stop-siren/Next-Stop-Siren/issues/73)·[#74](https://github.com/next-stop-siren/Next-Stop-Siren/issues/74)·[#75](https://github.com/next-stop-siren/Next-Stop-Siren/issues/75)·[#76](https://github.com/next-stop-siren/Next-Stop-Siren/issues/76)는 닫혔다. 운영에서는 프록시로 구분된 IP를 관찰했고 로그인 제한은 격리 환경에서 검사했다. 백업 사본은 격리 DB에서 복원했다. 부하·알림 확인은 1주·2~3인 파일럿을 위한 짧은 모의 부하와 시험 알림 범위였다. [운영 절차](deploy/README.md) · [2차 마일스톤](https://github.com/next-stop-siren/Next-Stop-Siren/milestone/2)

## 당시 구현 상태 기록 (2026-10-25)

아래 표는 10월 당시 문서에 설명된 구현 범위와 남은 확인을 보존한 기록이다. 파일럿 종료 상태는 문서 첫머리에 정리했다. [당시 기준 `main` 커밋 `2d50da5`](https://github.com/next-stop-siren/Next-Stop-Siren/commit/2d50da5976548db7b85c5b0b931b7c43e622fa15)

| 영역 | 당시 구현·병합된 범위 | 당시 남은 연결·검증 |
| --- | --- | --- |
| 서버 | 인증·세션·소유권, 대기열 접수·예약·실행·복구·재시도·건너뛰기·구독 ([PR #62](https://github.com/next-stop-siren/Next-Stop-Siren/pull/62)) | 실제 화면 연결, 결함 수정과 #19·#54 통합 검증 |
| 화면 | 인증 API 연결 ([PR #50](https://github.com/next-stop-siren/Next-Stop-Siren/pull/50)), 기본 대화 생성·목록·메시지 전송·재조회 API 연결, 대기열·구독·재시도 목업 (PR #58·#60·#61) | #19·#54 독립 통합 검증, 실제 AI `stream` 답변의 화면 확인 |
| 저장 | 인증·대화 5개, 한도 2개, 대기열 3개로 총 10개 ORM 모델 등록 | 기존 DB의 명시적 스키마 변경과 운영 데이터 백업·복원 검증 |
| AI·배포 | 무료 모의 제공자, 실제 AI의 격리 `complete` 어댑터와 개발·테스트 DB Compose | 실제 어댑터의 `stream` 연결, 운영 설정·배포·전체 브라우저 검증 |

#18·#20·#21은 목업 범위로 종료됐다. 이후 #65에서 실제 질문 접수(`202`), 회원 SSE 구독, 재시도·건너뛰기·취소, 한도 표시와 사이드바 대화 목록을 연결했다. 모의 제공자를 사용한 API·DB·브라우저 검사로 확인했다. [10월 27일 병합 PR #78](https://github.com/next-stop-siren/Next-Stop-Siren/pull/78)

제품 범위는 [서비스 범위](docs/01-start/service-scope.md), 실행은 [온보딩](docs/01-start/onboarding.md), 당시 담당별 작업은 [팀 인계](docs/02-team/team-handoff.md), 검사 경계는 [품질 지침](docs/03-development/quality.md)을 따른다.

## 프런트엔드만 준비하고 실행하기

화면 작업에는 Git과 Node.js/npm만 필요하다. macOS는 저장소 루트에서 다음을 실행한다.

```sh
./local.sh frontend-setup
./local.sh frontend-dev
# 별도 터미널에서
./local.sh frontend-check
./local.sh frontend-test
./local.sh frontend-build
```

Windows PowerShell에서는 같은 명령 이름을 `.\local.ps1 frontend-setup`, `.\local.ps1 frontend-dev`, `.\local.ps1 frontend-check`, `.\local.ps1 frontend-test`, `.\local.ps1 frontend-build`로 실행한다.

`frontend-setup`은 고정 Node.js 24.21.0/npm 11.19.0을 프로젝트 캐시에 설치·검증하고 `npm ci`만 실행한다. Python·uv·백엔드·Docker·`.env`·인증 키 없이 실행하며 Playwright 브라우저는 설치하지 않는다. `B71_NODE`/`B71_NPM`으로 지정한 도구도 실행 버전이 일치해야 한다. `frontend-check`는 Biome 포맷·린트·타입, `frontend-test`는 프런트엔드 단위 검사, `frontend-build`는 정적 빌드를 수행한다.

`frontend-dev`는 http://127.0.0.1:5173 에서 실행하며 `Ctrl+C`로 이 명령이 시작한 화면 프로세스를 종료한다. 포트가 사용 중이면 다른 포트로 넘어가지 않고 실패한다. 기존 프로세스의 소유자를 확인해 수동으로 중지한다. `stop`은 DB용 명령이며 화면 종료 명령이 아니다.

현재 UI의 정적 예시·임시 상태와 단위 검사의 mock은 화면 개발용이다. 이 경로는 API 서버나 실제 로그인·저장·Google 연동을 제공하지 않는다. `/api` 요청은 기존처럼 127.0.0.1:8000으로 전달되므로 API가 없으면 실패한다. 실제 API·DB 통합은 아래 전체 `setup`/`dev` 환경에서 검증한다.

## 문서 안내

[문서 지도](docs/README.md)에서 시작하세요. 실행은 [온보딩](docs/01-start/onboarding.md), 당시 담당별 작업은 [팀 인계](docs/02-team/team-handoff.md), API·DB·인증 정책은 [참조 문서](docs/README.md)를 확인하세요.

## 전체 API·DB 환경 빠른 시작

공개 저장소 복제에는 GitHub 인증이 필요하지 않습니다. 변경 사항을 원격 저장소에 올리려면 별도 쓰기 권한이 필요합니다. Git, 실행 중인 Docker 엔진 및 Compose는 먼저 준비하세요. `setup`은 Node.js·npm·Python·uv를 프로젝트 캐시에 설치하거나 재사용하고, 잠금 파일 기준으로 React/FastAPI 의존성을 설치합니다. PostgreSQL은 Compose로 실행합니다. 화면과 API는 호스트에서 실행합니다.

### macOS 터미널

```sh
git clone https://github.com/next-stop-siren/Next-Stop-Siren.git
cd Next-Stop-Siren
./local.sh setup
# 기존 .env를 보존하고 인증 키 4개 설정: 아래 온보딩 절차 참고
./local.sh db-init
./local.sh dev
```

### Windows PowerShell

```powershell
git clone https://github.com/next-stop-siren/Next-Stop-Siren.git
Set-Location Next-Stop-Siren
.\local.ps1 setup
# 기존 .env를 보존하고 인증 키 4개 설정: 아래 온보딩 절차 참고
.\local.ps1 db-init
.\local.ps1 dev
```

`setup`은 환경과 의존성을 준비하고 DB 연결 및 기본 검사를 확인한 뒤 끝납니다. [인증 키 설정](docs/01-start/onboarding.md#2-1-인증-키-생성과-env-설정) → `db-init` → `dev` 순서로 진행하세요. `db-init`은 누락 테이블을 만들고 운영자 기본 플래그와 이메일 점유 보호를 설치합니다. 기존 DB나 복원본을 초기화하기 전에는 별도 이행 안내를 따르세요. `dev`가 시작한 API와 화면은 `Ctrl+C`, DB 컨테이너는 `stop` 명령으로 종료합니다. [DB 초기화·이행 안내](docs/01-start/onboarding.md#2-3-개발-db의-누락-테이블-생성)

회원 화면은 실제 API를 통해 로그인·질문 접수·회원 SSE 구독·저장된 대화 재조회를 처리합니다. 브라우저에서 화면과 API 문서를 열 수 있습니다. [화면](http://127.0.0.1:5173) · [Swagger API 문서](http://127.0.0.1:8000/docs)

인증 개발은 `http://127.0.0.1`을 기준으로 합니다. `.env`의 `AUTH_API_ORIGIN`은 `http://127.0.0.1:8000`, `AUTH_ALLOWED_ORIGINS`는 `http://127.0.0.1:5173,http://127.0.0.1:8000`으로 설정합니다. 화면(5173)과 Swagger UI(8000)의 실제 Origin을 모두 허용하며 `localhost`는 허용 목록에서 제외합니다. Origin에는 `/docs` 경로를 넣지 않습니다. Google 로그인 callback은 `http://127.0.0.1:8000/api/auth/google/callback`을 등록합니다.

## 실제 API 확인

Swagger에서 확인 메일 요청 `202`, 코드와 새 비밀번호를 제출한 최종 가입 `201`, 로그인 `200`을 확인합니다. **Authorize → AccessBearer**에 access 토큰을 입력해 `/api/me`, 대화 생성·메시지 전송·재조회를 확인하세요. 일반 mock 채팅은 로컬 테스트 메일 수신함과 기본 제공자로 확인할 수 있습니다. refresh·logout은 브라우저의 HttpOnly 쿠키와 최신 `X-CSRF-Token`을 함께 사용합니다. [온보딩의 API 확인 순서](docs/01-start/onboarding.md#3-1-swagger로-가입로그인과-모의-대화-확인)

`/api/health`는 프로세스 응답을 확인합니다. `/api/ready`는 DB 연결과 인증 설정, 등록된 제품 테이블 12개와 필수 컬럼, 이메일 가드와 운영자 플래그, 대기열 실행기를 확인합니다. 준비되지 않으면 503 응답의 `checks`에 실패한 항목이 표시됩니다. 실제 로그인·채팅은 위 사용자 흐름으로 확인합니다. [상태 확인](docs/04-reference/api.md#상태-확인-72) · [DB 모델](docs/04-reference/database.md)

Google callback은 `:8000`을 유지합니다. 성공 후 `:5173`으로 이동하려면 기존 `.env`에 `GOOGLE_FRONTEND_ORIGIN=http://127.0.0.1:5173`을 추가하고 API를 재시작하세요. 설정이 없으면 기존 상대 경로로 돌아옵니다. Google 인증은 브라우저에서 시작합니다. [Google 설정 절차](docs/01-start/onboarding.md#2-2-google-로그인용-env-설정)

## 저장소 구조

- `frontend/`: React·TypeScript·Vite 화면과 브라우저 검사
- `backend/app/`: FastAPI 애플리케이션
- `backend/tests/`: API 및 DB 안전성 검사
- `scripts/`, `local.sh`, `local.ps1`: macOS·Windows 개발 명령
- `compose.yaml`: 개발·테스트 PostgreSQL 서비스
- `docs/`: 제품 범위, API·DB·인증 기준, 온보딩 및 팀 지침

루트 Compose는 개발·테스트 DB 전용이며 프런트엔드와 API는 위 로컬 명령으로 호스트에서 실행합니다. 별도 `deploy/compose.yaml`과 [파일럿 배포 문서](deploy/README.md)는 종료된 단일 EC2 파일럿의 구성과 실행 기록을 담고 있습니다. 로컬 `build`는 프런트엔드 산출물만 만듭니다.

## 명령어

저장소 루트에서 macOS는 `./local.sh <명령>`, Windows PowerShell은 `.\local.ps1 <명령>`을 사용합니다. `setup` 전에는 Git과 Docker/Compose가 준비되어 있어야 합니다.

| 명령 | 동작 |
| --- | --- |
| `setup` | 프로젝트 도구·잠금 의존성과 Playwright Chromium을 준비하고 개발·테스트 DB 및 기본 검사를 확인 |
| `dev` | DB를 시작하고 API와 화면을 호스트에서 실행, `Ctrl+C`로 자식 프로세스 종료 |
| `check` | 프런트엔드 타입 검사, DB 없는 API·보호 검사, Compose 설정 검사 |
| `quality` | 프런트엔드 포맷·린트·타입 검사와 백엔드 Ruff·mypy 검사 |
| `build` | 프런트엔드 빌드 |
| `test-unit` | DB 없는 백엔드 인증·채팅·보호 검사와 프런트엔드 단위 검사 |
| `test-db` | 전용 테스트 DB의 ORM·인증·대화·메시지 통합 검사; 가짜 데이터·격리 트랜잭션 사용 |
| `db-init` | 개발 DB에 누락 테이블을 만들고 운영자 기본 플래그와 이메일 점유 보호를 설치 |
| `db-init-test` | 전용 테스트 DB 보호 검사 후 같은 제품 스키마 초기화를 적용 |
| `test-e2e` | 보호된 테스트 DB를 초기화하고 실행 전용 키·테스트 수신함·모의 제공자로 API를 실행. Chromium에서 준비 상태, 인증 모달 키보드, 가입→회원 채팅과 저장 이력을 검사 |
| `test` | `test-unit`, `test-db`, `test-e2e` 순서로 실행 |
| `stop` | 이 프로젝트의 개발·테스트 DB 컨테이너만 중지, 데이터 보존 |
| `clean` | 프런트엔드 빌드/Vite 캐시와 알려진 Python 캐시 정리 |

`test-db`, `test-e2e`, `test`, `db-init-test`에는 실제 테스트 DB 주소를 `TEST_DATABASE_URL`에 지정해야 합니다. macOS에서 URL을 만드는 명령과 자세한 테스트 절차는 [온보딩 §4 테스트와 품질 검사](docs/01-start/onboarding.md#4-테스트와-품질-검사)를 따르세요. Windows에서는 `windows-check.ps1`이 테스트 URL을 자체 구성·검증합니다.

Windows 전체 환경 검사는 저장소 루트에서 `.\windows-check.ps1`을 실행합니다. 첫 실패에서 멈추며 결과 요약은 `.cache/windows-check/report.json`에 기록됩니다. Windows 실제 실행은 아직 **NOT RUN**입니다.

`test-e2e`는 8000과 5173 포트를 사용하므로 `dev`를 먼저 중지해야 합니다. `.env`, DB 볼륨·데이터, 프로젝트 도구 캐시는 유지됩니다. `setup`은 기존 `.env`를 덮어쓰지 않습니다. 자격 증명이나 `.env`를 Git에 추가하지 마세요.

## 확인 범위

과거 macOS Colima 환경에서 프로젝트 도구 설치·재사용, 잠금 의존성 설치, DB 준비와 기본 검사를 확인한 기록이 있습니다. 이번 문서 검토는 현재 소스·명령 계약을 대조했으며 실제 가입·DB 초기화·Google·AI 호출을 새로 실행하지 않았습니다. Git과 Docker는 이미 준비된 호스트였습니다. Windows PowerShell의 실제 실행은 **NOT RUN**입니다. [온보딩 문서](docs/01-start/onboarding.md)에서 확인된 조건과 Windows 체크 결과를 확인하세요.

Compose는 항상 `b7-1`과 현재 checkout의 루트·환경·파일을 명시합니다. 기존 다른 이름의 볼륨·컨테이너는 자동 이전·삭제하지 않습니다. 포트 충돌이나 다른 checkout 소유권 오류는 [기존 볼륨 전환 안내](docs/01-start/onboarding.md#compose-프로젝트-식별과-기존-볼륨)에 따라 확인하세요.
