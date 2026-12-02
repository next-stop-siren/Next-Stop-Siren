# DB 관리자 권한과 전용 계정

`users.is_admin`은 `boolean NOT NULL DEFAULT false`다. 일반 이메일·Google 가입은 관리자 권한을 부여하지 않는다. 가입/로그인 입력에 `is_admin` 같은 추가 필드를 보내면 검증에서 거부한다. JWT·이메일·브라우저 표시·`OPS_OPERATOR_IDS`로 승격하지 않는다. `/api/operator/status`는 매 요청 현재 DB 값을 확인하므로 같은 access JWT도 해제 다음 요청부터 403이다.

## #128 이메일 이행과 함께 적용

실행 중 앱의 startup은 DDL을 하지 않는다. 새 코드의 readiness는 기존 12개 테이블/필수 열과 활성 이메일 guard에 더해 `users.is_admin`의 boolean·NOT NULL·false 기본값을 확인한다. 누락/부적합이면 준비 미완료이며 운영 자료를 주지 않는다. 테이블 개수만 맞는다고 이행 완료가 아니다.

기존 [데이터 복구 절차](../../deploy/data-recovery.md)의 승인된 유지보수·검증 백업·쓰기 중지 순서를 먼저 따른다. 보호된 서버 환경의 DB 연결을 사용하며 연결 문자열이나 실제 계정·비밀번호를 명령행/자료에 붙이지 않는다. 아래는 저장소 루트 기준 명령 형태이며 이 문서가 실제 적용·초기화·배포를 실행했다는 뜻은 아니다.

```sh
python backend/scripts/migrate_email_ownership.py
python backend/scripts/migrate_email_ownership.py --apply
python backend/scripts/migrate_email_ownership.py
```

기존 명령을 유지하며 `--apply`가 단일 트랜잭션에서 누락 테이블 생성 → 관리자 열 추가 → 이메일 점유 seed/guard 설치를 수행한다. 확인만 하는 기본 모드는 DDL을 하지 않는다. 빈 DB나 미이행은 종료 2, 오류/적용 실패는 1, 준비 완료는 0이다. 적용은 lock/statement timeout을 사용하고 실패하면 함께 rollback한다. 임의 이름/타입·NULL 허용·true 기본값의 기존 관리자 열은 자동 고치거나 권한을 추정하지 않고 실패하므로 원본을 보존한 채 명시적으로 검토한다.

기존 열이 없던 DB에서는 모든 기존 회원이 false가 된다. 기존의 올바른 관리자 열·권한, 계정 ID·비밀번호·Google subject·세션·대화 이력과 과거 중복 이메일은 반복 실행으로 병합·삭제·초기화하지 않는다. `create_all()`만으로 기존 열을 추가하지 않으므로 위 명시적 이행이 필요하다. 신규/일회용 DB의 기존 `db-init`도 같은 초기화를 사용한다. 이행 전 새 ORM으로 기존 DB 로그인/이력을 조회하면 누락 열로 실패할 수 있으므로 새 앱 공개 전 이행과 readiness를 완료한다.

백업의 행 hash는 모든 열을 포함하므로 false 열 추가 전후 hash를 무조건 같다고 요구하지 않는다. 기존 ID/열/관계와 의도한 새 false 값, 이메일 guard를 대조하고 이후 검증 백업을 새 기준으로 남긴다. FK 전용 `db-recovery.py precheck`의 테이블/인덱스 판정만으로 이 관리자 열을 인증하지 않는다. 앱을 되돌릴 때도 열이나 회원/권한을 삭제하지 않는다. 구 이미지의 환경변수 권한 방식으로 자동 복귀하지 않도록 관리자 접근을 차단하고 호환성과 실제 권한을 검토한다. 실제 DB 복원·기존 DB 초기화·운영 계정 생성은 각각 승인된 운영 범위에서만 한다.

## 새 전용 로컬 계정: 정상 가입 후 명시적 ID 승격

1. 새/의도적으로 초기화한 검증 DB에서 위 초기화·검사를 완료한다. 기존 DB를 이 절차 때문에 초기화하지 않는다. 모든 계정은 false로 시작하며 과거 DB의 숫자 ID를 새 계정의 ID라고 가정하지 않는다.
2. 운영자가 소유한 유효한 이메일을 사용해 일반 가입 화면에서 확인 메일을 요청한다. 해당 메일의 일회용 코드를 받고, 가려진 비밀번호 입력에 이 계정만의 충분히 강한 고유 비밀번호를 넣어 가입한다. 비밀번호·코드는 URL·쉘 기록·로그·공유 자료에 넣지 않는다. 실제 SMTP/운영 가입 실행은 이 변경의 검증 결과가 아니다.
3. 그 계정으로 정상 로그인하고 가입 응답/인증된 자신의 회원 정보에서 **현재 DB의 정확한 ID**를 확인한다. 이메일 추측이나 다른 계정의 ID를 쓰지 않는다. 권한 부여 전 운영 화면/API가 403임을 확인한다.
4. 승인된 운영자만 보호된 서버 DB 접근 권한으로 아래 유지보수를 수행한다. 명령은 계정을 만들거나 비밀번호를 받거나 변경하지 않으며 이메일 검색·자동 승격도 하지 않는다. `ID_FROM_SIGNUP`은 확인한 숫자 ID로 바꾼다.

```sh
PYTHONPATH=backend python -m app.admin --user-id ID_FROM_SIGNUP
PYTHONPATH=backend python -m app.admin --user-id ID_FROM_SIGNUP --grant
PYTHONPATH=backend python -m app.admin --user-id ID_FROM_SIGNUP
```

5. 같은 로그인 세션으로 운영 화면을 열어 허용됨을 확인한다. 부여/해제를 반복해도 해당 ID의 플래그만 같은 값으로 수렴하고 계정·비밀번호·이력은 바뀌지 않는다. 해제는 다음과 같다.

```sh
PYTHONPATH=backend python -m app.admin --user-id ID_FROM_SIGNUP --revoke
```

유지보수 CLI의 기본 동작은 상태 확인이다. `--grant`/`--revoke`는 동시에 쓸 수 없고 양의 bigint ID만 받는다. 존재하지 않는 ID는 종료 2이고 아무 계정도 생성하지 않는다. 실패는 종료 1·rollback이며 출력에 연결 문자열·SQL·주소·비밀번호를 포함하지 않는다. commit 후 출력하는 ID/플래그로만 결과를 확인한다. 이 CLI를 웹이나 비신뢰 사용자에게 노출하지 않는다. 쉘/DB 운영 권한이 신뢰 경계이고 별도의 공개 역할 관리 API나 최초 관리자 bootstrap은 없다.

## 검증과 운영 구분

격리된 새 DB와 초기화 이후 DB에서 기본 false·기존 사용자 보존·반복 이행·권한 부여/해제·기존 JWT의 즉시 재검사를 확인한다. 전용 합성 계정의 메일 proof → 일반 가입 → 로그인 → 403 → 명시적 ID 승격 → 200 → 해제 → 403 흐름을 검증한다. 이 결과를 실제 Owner 계정 생성, 기존 dev/test/pilot DB reset 또는 EC2 적용으로 표시하지 않는다.
