# 백엔드 작업 지침

**Rev 2 · 2026-12-12 (KST)** · 코드 기준 [`85ba65d`](https://github.com/next-stop-siren/Next-Stop-Siren/tree/85ba65d9124c6bd9d411094e8bedd76d094a16e5)

변경 근거는 [회원 채팅 연결 PR #78](https://github.com/next-stop-siren/Next-Stop-Siren/pull/78), [Codyssey 연결 PR #111](https://github.com/next-stop-siren/Next-Stop-Siren/pull/111), [11월 28일 파일럿 배포 기록](https://github.com/next-stop-siren/Next-Stop-Siren/actions/runs/46039251506)이다. Rev 유지 방법은 [협업 흐름](workflow.md#문서-rev와-변경-이력)을 따른다.

[회원 채팅 정책](../04-reference/chat-policy.md)의 접수·실행·구독 분리와 영속 복구는 #52 기반, #15 예약·정산, #53 API 통합으로 구현했다. 계약은 [API 기준의 회원 채팅 대기열](../04-reference/api.md#회원-채팅-대기열-53)이다. 테스트가 앱을 띄울 때는 `tests/conftest.py`가 `CHAT_WORKER=off`로 실행기를 끄며, 실행기가 필요한 테스트만 켠다.

연결 종료와 작업 수명은 PR #62에서 분리했다. 현재 실행기는 결과 불명 호출을 자동 반복하지 않고 늦은 결과의 덮어쓰기를 막는다. 제공자 호출·비용의 exactly-once는 보장하지 않는다.

FastAPI에서는 라우터가 HTTP 입력·출력을, 서비스가 업무 처리를, 저장소 계층이 SQLAlchemy 2.x ORM을 통한 PostgreSQL 접근을 맡는다. 요청·응답의 Pydantic 모델은 ORM 모델과 분리한다. 공통 동기 엔진·세션·모델 등록은 `app.db`와 `app.models`에 있다. 현재의 상태 확인 경로는 기존 `psycopg` 연결을 사용한다. [기술 구성](../01-start/stack.md)에 현재와 선택한 구성을 구분했다. 외부 AI 호출은 별도 모듈에 모아 시간 제한과 실패 처리를 둔다. `app/api/`, `app/services/`, `app/repositories/`, `app/integrations/`처럼 책임이 드러나는 구조를 기본으로 한다.

## 코드와 인증

### ORM 사용 예

새 제품 모델은 `app.db.Base`를 상속하고 `app/models/` 아래에 둔다. 모듈을 추가한 뒤 `app.models.register_models()` 안에서 해당 모듈을 import해야 초기화가 테이블을 발견한다. 예를 들어 아래 `Example`은 설명용이며 저장소에는 구현하지 않는다.

```python
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base

class Example(Base):
    __tablename__ = "examples"
    id: Mapped[int] = mapped_column(primary_key=True)
```

동기 FastAPI 라우터는 `Depends(get_session)`으로 세션을 받고, 변경을 저장할 지점에서 직접 `commit()`을 호출한다. 실패한 작업은 필요하면 명시적으로 `rollback()`한다. 의존성은 요청 종료 시 열린 트랜잭션을 롤백하고 세션을 닫으며 자동 커밋하지 않는다.

```python
from typing import Annotated
from fastapi import Depends
from sqlalchemy.orm import Session
from app.db import get_session

def save_example(session: Annotated[Session, Depends(get_session)]) -> None:
    session.add(Example())
    session.commit()
```

`DATABASE_URL`의 `postgresql://` 또는 `postgres://` 주소는 내부에서 `postgresql+psycopg://`로 정규화한다. 연결은 최대 3초, 풀 대기는 최대 5초, 문장 실행은 최대 5초로 제한한다. `db-init`과 `db-init-test`는 누락 테이블만 생성하고 기존 테이블·행을 바꾸지 않는다. 기존 스키마를 마이그레이션하거나 차이를 조정하지 않는다.

Python 모듈·함수·변수는 `snake_case`, 클래스는 `PascalCase`를 쓴다.

공개 함수의 입력·반환 타입을 명시하고 외부 입력은 경계에서 검증한다. 인증 기능은 이메일·비밀번호 가입과 Google 로그인을 모두 구현한다. 신규 로컬 가입은 메일 확인 코드와 최종 비밀번호를 요구한다. 비밀번호 찾기는 후속 범위다. Google OIDC 로그인 결과와 외부 식별자는 서버에서 검증한다.

기존 같은 이메일의 Google·로컬 계정은 ID별로 보존한다. 신규 계정은 공급자 전체의 이메일 점유가 겹치면 거부한다. 이메일 일치만으로 계정을 연결하지 않는다. 계정 연결 기능은 이번 범위에 없다.

승인된 비밀번호 해시·로그인 제한, JWT 종류·서명·절대 만료, refresh 교체·재사용·CSRF·logout 규칙은 [인증 구현 기준](../04-reference/authentication.md)을 따른다. 같은 사용자의 로그인·refresh·logout은 사용자 행을 잠가 순서대로 처리한다. 쿠키·토큰은 DB 변경을 저장한 뒤에만 발급한다. logout 뒤 이미 발급한 access는 최대 15분 유효하다.

보호된 요청과 사용자별 대화 조회·변경에서는 서버에서 확인한 사용자 ID와 소유권을 검사한다.

## 채팅과 오류

채팅에는 필요한 이전 문맥을 전달하고 질문·응답을 사용자별로 저장·조회한다. `app/repositories/chat_jobs.py`는 시스템 지침과 현재 질문을 포함한 16,000자 상한에 들어가는 최근 완료 쌍의 본문만 읽는다. `app/services/chat_context.py`는 조회한 쌍을 질문 ID 순으로 모델 입력에 넣는다. 예상 가능한 실패는 명시적인 예외·결과로 처리한다. 외부 서비스·DB 오류의 세부 정보나 비밀값은 서버 기록으로 제한하고 사용자에게는 공개 오류를 반환한다. [GPT 기준의 문맥 구성과 제공자 규칙](../04-reference/ai.md#호출과-대화-문맥)

회원 화면은 질문 접수 응답 `202`의 작업과 한도를 먼저 반영한다. 이후 `Authorization` 헤더를 붙인 `fetch`로 회원 단위 `GET /api/chat/events` SSE를 읽어 진행 상태와 임시 답변을 표시한다. 완료 이벤트를 받은 뒤 저장된 답변을 표시한다. 재연결 시 `since` 스냅샷과 필요한 작업 조회로 상태를 복구하고, 대화를 열면 저장된 메시지와 작업 이력을 함께 읽는다. 경로와 이벤트 계약은 [회원 채팅 대기열 API](../04-reference/api.md#회원-채팅-대기열-53)를 따른다.

저장과 응답의 순서를 정해 부분 실패가 성공으로 보이지 않게 한다.

### S11 GPT 어댑터와 격리 스모크 시험

`app/integrations/codyssey.py`의 `CodysseyGptProvider`가 [GPT 기준](../04-reference/ai.md)의 실제 어댑터다. `complete`와 대기열 실행기가 쓰는 `stream`(#68)이 있다. `get_provider()`는 기본적으로 모의 제공자를 사용한다. 서버에서 `CHAT_PROVIDER=codyssey`를 정확히 지정하면 실제 어댑터를 선택한다. 운영 활성화·실제 호출은 별도 승인과 검증 뒤에 한다.

- **설정:** 서버의 `CHAT_PROVIDER`는 미설정·`mock`이면 mock, `codyssey`이면 실제 어댑터다. 그 밖의 값은 시작 실패이며 대체하지 않는다. 작업 실행기 시작 시 읽으므로 변경 후 재시작한다. 실제 선택 시 서버 `.env`의 `CODYSSEY_API_KEY`(본인 키)·`CODYSSEY_BASE_URL`·`CODYSSEY_MODEL`을 읽는다. URL·모델이 승인값과 다르면 거부한다.
- **호출**은 `complete`·`stream` 모두 `max_completion_tokens=2048`로 제한하고 표준 라이브러리 `http.client`로 한 번만 요청한다. 자동 재시도·모델 대체가 없고 429·할당 부족을 포함한 비정상 응답은 `ProviderFailed`(기존 502)다.
- **완성 판정:** `finish_reason`이 `stop`인 답변만 완성이다. 길이 제한(`length`)·필터링(`content_filter`)·이유 없음·문자열이 아닌 값(배열·객체 등)은 `ProviderFailed`로 `failed` 저장하며 `completed`로 저장하지 않는다. `stream`은 `stop` 뒤 `data: [DONE]`이 와야 완성이고, `[DONE]` 없이 끝나거나 오류·잘못된 조각이 오면 이미 보낸 조각이 있어도 `ProviderFailed`다. 부분 출력은 저장하지 않는다.
- **30초 기한·취소:** 기한이 지나면 연결을 닫아 대기를 끝내고 `ProviderTimeout`(기존 504)을 낸다. 연결 대기 중에 기한이 지나면 연결이 열린 뒤에도 요청을 보내지 않는다. 취소는 전송 완료를 기다리지 않으며, 지연된 전송은 닫힌 소켓에서 실패한다. 늦은 결과는 버린다. 제공자 쪽 생성·차감 중단은 보장하지 않는다.
- **기록:** 어댑터는 모드·결과·HTTP 상태·종료 이유 분류·조각 수·소요 시간만 남기고, 문맥 구성은 보낸·제외한 쌍 수와 문자 수만 남긴다. 실행기의 예외는 #70의 `SafeError` 분류로만 기록하며 예외 원문·traceback을 남기지 않는다. 응답 스트림의 `close()` 실패도 보조 스레드 밖으로 내보내지 않고 `Provider stream close failed, job_id=…`로만 남기며, 이미 정해진 결과는 바꾸지 않는다.
- **작업 ID 추적(#70):** 접수 시 남긴 `job_id`로 한 작업을 끝까지 따라간다. `Question queued`/`Retry queued`(`reservation_id` 포함) → `Job started` → `Provider call ended` → `Job outcome stored` → `Quota resolved`(`quota=settled|refunded|already_resolved`) → `Chat events published` 순이다. `published`의 `connections`는 이번 알림을 전송 대기열에 모두 넣은 연결 수다. 넣지 못한 연결은 `Chat events not sent, reason=…`로 남긴다. 사유는 연결이 밀려 종료된 `backlog`, 이미 끊긴 `closed`, 구독이 없는 `no_subscription`, 실행기가 연결되지 않은 `no_worker`다. 넣지 못한 연결은 재연결 뒤 `since` 스냅샷으로 저장된 결과를 받는다. 한도 정산 줄은 커밋 뒤에만 남겨 롤백된 차감·해제를 성공으로 읽지 않게 한다. 중간에 멈추면 `Job run stopped, …, stage=claim|start_notify|generate|outcome_notify`가 멈춘 단계를 남기고, 결과·한도 저장 실패는 `Job outcome not stored`다. 알림 실패 줄(`Chat event publish failed`/`Chat event session failed`)에도 `job_ids`가 붙는다.

2026-11-28 02:13 KST 파일럿에서 횡단보도 관련 질문 1건의 답변 완료와 저장을 확인했다. 새로고침 뒤 같은 답변 전문이 표시됐고 일일·6시간 잔여 한도는 각각 1회 줄어든 상태로 유지됐다. 배포 커밋의 제공자 선택은 고정 문구를 반환하는 mock과 Codyssey `gpt-5.5` 스트림 두 경로였다. 저장된 비모의 답변을 이 구현과 대조해 해당 요청의 Codyssey 응답으로 확인했다. EC2의 개별 요청 로그와 제공자의 토큰·과금 자료는 조회하지 않았다. [배포 기록](https://github.com/next-stop-siren/Next-Stop-Siren/actions/runs/46039251506) · [배포 코드](https://github.com/next-stop-siren/Next-Stop-Siren/blob/6983d45f75ce1c80745047981fc8222a0b1bde2a/backend/app/integrations/provider.py)

선택·시작 실패 검사는 `tests/test_provider_selection.py`에서 DB·외부 요청 없이 수행한다. 모의 검사는 `tests/test_codyssey_provider.py`(`complete`)와 `tests/test_codyssey_stream.py`(`stream`과 실행기 연결)가 로컬 대체 서버로 수행한다. 실제 스모크는 질문을 대기열에 접수하고 실행기로 실제 어댑터를 1회 부른 뒤 이력을 다시 읽는다. 실제 호출은 별도 승인 뒤에만 실행한다. 실제 스모크는 `live` 표시가 있어 `--run-live` 없이는 CI·`-m db`에서도 건너뛴다. [파일럿 총예산·450만 중단 기준](../04-reference/ai.md#개인-키와-파일럿-예산)에 따라 Owner가 시험 전후 대시보드를 확인한다. 합성 질문 1회로 실행하고, 출력된 상태·소요 시간만 증거로 남긴다. 테스트 DB를 쓰므로 실행 전에 `db-test`를 켜고 [온보딩](../01-start/onboarding.md)대로 `TEST_DATABASE_URL`을 지정한다.

```bash
cd backend
uv run --no-sync --env-file ../.env pytest tests/test_codyssey_live.py --run-live -s -q
```

## API·DB 변경과 검사

백엔드 형식 정리와 린트에는 이미 구성된 Ruff 명령을 사용한다. 실행 명령과 검사 범위는 루트 [README](../../README.md)와 `backend/pyproject.toml`을 확인하고 PR 검사 결과에 포함한다.

API 요청·응답 형식에는 메서드·경로, 인증 필요 여부, 요청·성공 응답, 필드 제약, 오류 상태와 예시를 적는다. 잘못된 입력은 4xx, 서버·외부 의존성 실패는 5xx로 구분한다. 첫 모의 응답의 구체적인 형식은 [공통 API 형식](../04-reference/api.md)에 있다. 후속 경로는 실제 구현 전에 화면 담당자와 함께 검토한다.

API 탐색은 FastAPI가 제공하는 Swagger UI를 기본으로 하고 Postman은 선택 도구로 쓴다.

초기 빈 개발·테스트 DB는 `./local.sh db-init`·`./local.sh db-init-test` (Windows는 `.\local.ps1`)에서 ORM 메타데이터의 `create_all()`로 만든다. 현재 등록된 모델은 인증·대화 5개, #15 한도 2개와 #53에서 API에 연결한 #52 대기열 3개, 모두 10개 테이블이며 출력 수는 신규 생성 수가 아니라 등록 수다. 전체 설치 뒤 인증 키 설정 → `db-init` → `dev` → 실제 API 확인 순서는 [온보딩](../01-start/onboarding.md)을 따른다. 상태 확인 경로는 인증 설정·스키마 완성을 검사하지 않는다. `create_all()`은 기존 스키마를 바꾸지 않으므로 이후 변경은 적용·복구와 기존 데이터 영향을 검토한 명시적 절차를 먼저 정한다. 공유 DB를 직접 수동 변경하지 않는다.

## 공개 스키마 위치와 호환성

Pydantic 공개 입력·출력은 `app/schemas/auth.py`(인증), `chat.py`(대화·작업·한도·구독), `errors.py`(공통 오류)에서 정의한다. 신규 앱 코드는 `app.schemas.chat`을 import한다. 이전 `app.api.schemas`는 기존 import 소비자를 위한 명시적 재수출만 하며 모델을 다시 정의하지 않는다. 오류 필드는 `errors.py`에 한 번 정의하고 실제 응답 검증은 엄격한 `ErrorResponse`를 쓴다. 과거 채팅 OpenAPI의 필수 fields·추가 필드 허용 및 `ErrorBody`/qualified ErrorDetail 참조는 같은 필드에서 파생한 호환 뷰로 보존한다. 이 뷰를 새 실행 시 검증 모델로 사용하지 않는다. 스키마 위치 정리만으로 payload·검증 규칙·공개 OpenAPI 이름을 변경하지 않는다.

## 변경 이력

- **Rev 1 · 2026-12-12 (KST)** — 회원 화면의 SSE 연결과 저장 이력 복구, 11월 28일 Codyssey 파일럿에서 확인한 범위를 기록했다.
- **Rev 2 · 2026-12-12 (KST)** — B71-OBS-078의 DB 완료 쌍 선택과 모델 입력 구성을 반영했다. [PR #161](https://github.com/next-stop-siren/Next-Stop-Siren/pull/161) · [`c8f0f9a`](https://github.com/next-stop-siren/Next-Stop-Siren/commit/c8f0f9ae340579bf6625bbf2779b4b0274c643a7)
