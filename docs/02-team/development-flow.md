# 공정진행도

파일럿은 2026년 12월 14일(KST)에 종료했다. 마지막 성공 배포는 12월 13일(KST), 커밋 `a437e9e`였다. 저장소 이슈는 #115와 #116을 포함해 모두 닫혔으며 남은 파일럿 배정은 없다. 운영 사이트도 종료됐다. [12월 13일 배포 기록](https://github.com/next-stop-siren/Next-Stop-Siren/actions/runs/49078690575)

아래는 당시의 담당, 이슈 상태, 작업 선행 관계와 검증 범위를 보존한 기록이다. 파일럿 결과는 [저장소 README](../../README.md), 운영 절차와 검증 한계는 [배포 기록](../../deploy/README.md)에 정리했다.

## 현재 수정 작업과 인계 (2026-11-25)

11월 25일의 인계 기록이다. 당시에는 Owner `xifoxy-ru`가 실행을 담당했고, 운영 실행은 PM-2/Owner가 관리했다. 아래는 당시 main `f3df305a`의 병합 결과와 후속 운영 확인을 구분해 기록한 것이다.

## 담당별 우선순서와 병렬 진행

| 범위 | 완료한 범위 | 남은 확인 |
| --- | --- | --- |
| [#106](https://github.com/next-stop-siren/Next-Stop-Siren/issues/106) / [PR #111](https://github.com/next-stop-siren/Next-Stop-Siren/pull/111) | AI opt-in·설정 오류 안전 실패·불완전 스트림 처리 코드/모의 회귀 병합 | 새 이미지 배포·승인된 실제 AI 활성화/호출은 미확인. 기본 mock 유지 |
| [#107](https://github.com/next-stop-siren/Next-Stop-Siren/issues/107) / [PR #112](https://github.com/next-stop-siren/Next-Stop-Siren/pull/112) | 준비 문서·합성 검증 병합. Owner가 Google Web client 생성·EC2 설정 반영·start302/정확한 callback을 보고 | 실제 신규 가입·재로그인·세션과 비구현자의 독립 확인 ([체크리스트](../03-development/google-login-readiness.md)) |
| [#108](https://github.com/next-stop-siren/Next-Stop-Siren/issues/108) + [#109](https://github.com/next-stop-siren/Next-Stop-Siren/issues/109) / [PR #113](https://github.com/next-stop-siren/Next-Stop-Siren/pull/113) | 공통 환영·Home·명시적 선택 전 자동 대화 미선택, 로컬/독립 fixture 확인 병합 | 실제 운영 이미지 적용·DB 기반 전체 브라우저 확인 |
| [#110](https://github.com/next-stop-siren/Next-Stop-Siren/issues/110) / [PR #114](https://github.com/next-stop-siren/Next-Stop-Siren/pull/114) | 100건 밖 실패·중단 작업 복구·회원 격리 회귀 병합 | 실제 운영 적용·DB 기반 전체 브라우저 확인 |
| [#73](https://github.com/next-stop-siren/Next-Stop-Siren/issues/73) | 실제 시험 배포·HTTPS/readiness·모의 답변 저장/복구·한도1회 차감·로그아웃 보고 | [다음 배포 체크리스트](../../deploy/README.md#다음-배포-체크리스트--이번-작업에서는-실행하지-않음). 최신 main과 배포 앱 `fe2ae6d`를 구분 |
| [#74](https://github.com/next-stop-siren/Next-Stop-Siren/issues/74) | Owner/PM-2 A/B Nginx 주소 구분·격리34개 검사 보고 | 운영 제한·주소 변화·접근 경계·비구현자의 독립 확인 등 미수행 항목 |
| [#75](https://github.com/next-stop-siren/Next-Stop-Siren/issues/75) | #105 복구 독립 재검토, 수동 백업/서버 밖 사본 무결성·Discord 실패 알림 보고 | 11/26 04:00 KST 첫 timer 실제 결과, 운영 복원·보존·로그 검증 |
| [#76](https://github.com/next-stop-siren/Next-Stop-Siren/issues/76) | [로컬 3인 mock 리허설](../../deploy/README.md#76-로컬-3인-mock-리허설-2026-11-25) 자체검사 | #74/#75의 해당 운영 결과 뒤 실제 EC2 측정·장애/알림·독립 확인 |

11월 25일 당시 #106–110은 병합 범위로 닫혔고 #73–76은 열려 있었다. 이후 #73–76도 각 이슈에 기록된 검증 범위로 닫혔다. 최신 main의 CI·로컬 통과가 최신 이미지 배포를 뜻하지 않는다. 당시 배포 앱 소스, 워크플로 SHA, main과 Owner 보고는 [11월 25일 운영 인계](../../deploy/README.md#현재-운영-인계-2026-11-25-kst)를 따른다. 당시 새로 등록한 [#115](https://github.com/next-stop-siren/Next-Stop-Siren/issues/115) 같은 retry_key 복구·[#116](https://github.com/next-stop-siren/Next-Stop-Siren/issues/116) 대화 목록 잘림은 별도 구현 중이었다.

```mermaid
flowchart LR
  MERGED["#106–110 · PR111–114 병합"]
  NEXT["Owner: 다음 이미지·source별 gate·배포 검토"]
  P73["#73 기존 시험 배포 · mock 저장/한도 확인"]
  P74["#74 A/B 주소·격리 검사 보고 / 운영 잔여"]
  P75["#75 수동 사본·알림 보고 / 첫 timer·복원 잔여"]
  LOCAL["#76 로컬 3인 mock 자체검사"]
  FINAL["#76 EC2 측정·장애/알림·비구현자 독립 확인"]
  GOOGLE["Google 설정·start302 보고 / 실제 가입·재로그인 잔여"]
  MERGED -. 새 이미지 배포와 별도 .-> NEXT
  P73 -. 시험 배포 선행 충족 .-> P74
  P74 --> FINAL
  P75 --> FINAL
  LOCAL -. 로컬 증거만 .-> FINAL
  NEXT -. 승인된 실행 뒤 .-> GOOGLE
  click P73 "https://github.com/next-stop-siren/Next-Stop-Siren/issues/73"
  click P74 "https://github.com/next-stop-siren/Next-Stop-Siren/issues/74"
  click P75 "https://github.com/next-stop-siren/Next-Stop-Siren/issues/75"
  click FINAL "https://github.com/next-stop-siren/Next-Stop-Siren/issues/76"
  click GOOGLE "https://github.com/next-stop-siren/Next-Stop-Siren/issues/107"
```

Owner가 실제 운영 결과를 준비한 뒤 해당 변경을 구현하지 않은 검증자가 독립 확인한다. 이 문서는 담당자의 자체검사를 독립 운영 검증으로 승격하거나 새 배포/DB/Google/AI 실행을 승인하지 않는다. 아래 공정은 당시 의존 관계의 기록이며 현재 미완료 목록이 아니다.

## 2차 직접 선행

아래는 2026-10-25에 등록한 작업의 직접 선행 기록이다. 후속 수정 작업의 당시 상태는 위 2026-11-25 인계에 기록했다. 닫힌 기반 이슈도 재사용 관계를 표시한다. 아래 표와 그림은 같은 간선이며, 뒤의 과거 공정 기록과 구분한다. 미정인 입력 길이·토큰 상한, 가입 제한값과 운영 설정은 각 이슈에서 결정한다.

| 작업 | 담당 | 직접 선행 |
| --- | --- | --- |
| [회원 채팅 화면을 실제 서버와 연결하기](https://github.com/next-stop-siren/Next-Stop-Siren/issues/65) (#65) | gittul-123 | [#17](https://github.com/next-stop-siren/Next-Stop-Siren/issues/17), [#18](https://github.com/next-stop-siren/Next-Stop-Siren/issues/18), [#20](https://github.com/next-stop-siren/Next-Stop-Siren/issues/20), [#21](https://github.com/next-stop-siren/Next-Stop-Siren/issues/21), [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53) |
| [대화 문맥을 질문·완료 답변 쌍 순서로 구성하기](https://github.com/next-stop-siren/Next-Stop-Siren/issues/66) (#66) | davekim-dev | [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53) |
| [인증 모달의 키보드 진입과 늦은 응답 처리 정리하기](https://github.com/next-stop-siren/Next-Stop-Siren/issues/67) (#67) | gittul-123 | [#17](https://github.com/next-stop-siren/Next-Stop-Siren/issues/17) |
| [실제 AI 답변을 연결하고 긴 대화 처리하기](https://github.com/next-stop-siren/Next-Stop-Siren/issues/68) (#68) | davekim-dev | [#12](https://github.com/next-stop-siren/Next-Stop-Siren/issues/12), [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53), [#66](https://github.com/next-stop-siren/Next-Stop-Siren/issues/66) |
| [Google 로그인 실패를 안전하게 화면으로 돌려보내기](https://github.com/next-stop-siren/Next-Stop-Siren/issues/69) (#69) | yejoo0310, gittul-123 | [#6](https://github.com/next-stop-siren/Next-Stop-Siren/issues/6), [#17](https://github.com/next-stop-siren/Next-Stop-Siren/issues/17) |
| [민감 정보 없는 오류 로그와 작업 단계 추적 보완하기](https://github.com/next-stop-siren/Next-Stop-Siren/issues/70) (#70) | davekim-dev | [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53) |
| [가입 요청과 비밀번호 해시의 동시 작업 제한하기](https://github.com/next-stop-siren/Next-Stop-Siren/issues/71) (#71) | yejoo0310 | [#4](https://github.com/next-stop-siren/Next-Stop-Siren/issues/4), [#5](https://github.com/next-stop-siren/Next-Stop-Siren/issues/5) |
| [서비스가 실제 요청을 받을 준비가 됐는지 확인하기](https://github.com/next-stop-siren/Next-Stop-Siren/issues/72) (#72) | davekim-dev | [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53) |
| [단일 EC2 파일럿 운영 구성 준비하기](https://github.com/next-stop-siren/Next-Stop-Siren/issues/73) (#73) | xifoxy-ru | — |
| [프록시 뒤에서도 사용자별 로그인 제한이 동작하도록 수정하기](https://github.com/next-stop-siren/Next-Stop-Siren/issues/74) (#74) | yejoo0310, xifoxy-ru | [#5](https://github.com/next-stop-siren/Next-Stop-Siren/issues/5), [#73](https://github.com/next-stop-siren/Next-Stop-Siren/issues/73) |
| [데이터를 보존하며 배포하고 장애 시 복구하는 절차 만들기](https://github.com/next-stop-siren/Next-Stop-Siren/issues/75) (#75) | davekim-dev, xifoxy-ru | [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53), [#73](https://github.com/next-stop-siren/Next-Stop-Siren/issues/73) |
| [운영 환경의 부하·장애·알림 확인하기](https://github.com/next-stop-siren/Next-Stop-Siren/issues/76) (#76) | xifoxy-ru | [#70](https://github.com/next-stop-siren/Next-Stop-Siren/issues/70), [#72](https://github.com/next-stop-siren/Next-Stop-Siren/issues/72), [#74](https://github.com/next-stop-siren/Next-Stop-Siren/issues/74), [#75](https://github.com/next-stop-siren/Next-Stop-Siren/issues/75), [#54](https://github.com/next-stop-siren/Next-Stop-Siren/issues/54) |
| [인증·소유권 최종 통합검증](https://github.com/next-stop-siren/Next-Stop-Siren/issues/19) (#19) | yejoo0310 | [#10](https://github.com/next-stop-siren/Next-Stop-Siren/issues/10), [#11](https://github.com/next-stop-siren/Next-Stop-Siren/issues/11), [#17](https://github.com/next-stop-siren/Next-Stop-Siren/issues/17), [#18](https://github.com/next-stop-siren/Next-Stop-Siren/issues/18), [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53), [#65](https://github.com/next-stop-siren/Next-Stop-Siren/issues/65), [#67](https://github.com/next-stop-siren/Next-Stop-Siren/issues/67), [#69](https://github.com/next-stop-siren/Next-Stop-Siren/issues/69), [#71](https://github.com/next-stop-siren/Next-Stop-Siren/issues/71) |
| [대기열·한도·복구 독립 통합검증](https://github.com/next-stop-siren/Next-Stop-Siren/issues/54) (#54) | yejoo0310 | [#18](https://github.com/next-stop-siren/Next-Stop-Siren/issues/18), [#19](https://github.com/next-stop-siren/Next-Stop-Siren/issues/19), [#20](https://github.com/next-stop-siren/Next-Stop-Siren/issues/20), [#21](https://github.com/next-stop-siren/Next-Stop-Siren/issues/21), [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53), [#65](https://github.com/next-stop-siren/Next-Stop-Siren/issues/65), [#66](https://github.com/next-stop-siren/Next-Stop-Siren/issues/66), [#68](https://github.com/next-stop-siren/Next-Stop-Siren/issues/68) |

```mermaid
flowchart TD
  P4["#4 완료된 기반"]
  P5["#5 완료된 기반"]
  P6["#6 완료된 기반"]
  P10["#10 완료된 기반"]
  P11["#11 완료된 기반"]
  P12["#12 완료된 기반"]
  P17["#17 완료된 기반"]
  P18["#18 완료된 기반"]
  P19["#19 인증·소유권 최종 통합검증"]
  P20["#20 완료된 기반"]
  P21["#21 완료된 기반"]
  P53["#53 완료된 기반"]
  P54["#54 대기열·한도·복구 독립 통합검증"]
  P65["#65 회원 채팅 화면을 실제 서버와 연결하기"]
  P66["#66 대화 문맥을 질문·완료 답변 쌍 순서로 구성하기"]
  P67["#67 인증 모달의 키보드 진입과 늦은 응답 처리 정리하기"]
  P68["#68 실제 AI 답변을 연결하고 긴 대화 처리하기"]
  P69["#69 Google 로그인 실패를 안전하게 화면으로 돌려보내기"]
  P70["#70 민감 정보 없는 오류 로그와 작업 단계 추적 보완하기"]
  P71["#71 가입 요청과 비밀번호 해시의 동시 작업 제한하기"]
  P72["#72 서비스가 실제 요청을 받을 준비가 됐는지 확인하기"]
  P73["#73 단일 EC2 파일럿 운영 구성 준비하기"]
  P74["#74 프록시 뒤에서도 사용자별 로그인 제한이 동작하도록 수정하기"]
  P75["#75 데이터를 보존하며 배포하고 장애 시 복구하는 절차 만들기"]
  P76["#76 운영 환경의 부하·장애·알림 확인하기"]
  P4 --> P71
  P5 --> P71
  P5 --> P74
  P6 --> P69
  P10 --> P19
  P11 --> P19
  P12 --> P68
  P17 --> P19
  P17 --> P65
  P17 --> P67
  P17 --> P69
  P18 --> P19
  P18 --> P54
  P18 --> P65
  P19 --> P54
  P20 --> P54
  P20 --> P65
  P21 --> P54
  P21 --> P65
  P53 --> P19
  P53 --> P54
  P53 --> P65
  P53 --> P66
  P53 --> P68
  P53 --> P70
  P53 --> P72
  P53 --> P75
  P54 --> P76
  P65 --> P19
  P65 --> P54
  P66 --> P54
  P66 --> P68
  P67 --> P19
  P68 --> P54
  P69 --> P19
  P70 --> P76
  P71 --> P19
  P72 --> P76
  P73 --> P74
  P73 --> P75
  P74 --> P76
  P75 --> P76
```

기존 S01–S20 그림과 표는 **대기열 도입 전 공정 기록**이다. 문서 끝의 승인된 대기열 목표 표·그림도 당시 계획의 직접 선행 기록으로 보존한다. 이력의 선행 간선을 실제 완료·미완료 목록으로 읽지 않는다. 현재 인계와 실제 이슈·PR 상태를 먼저 확인한다.

이 문서는 팀의 **작업 순서와 인계 지점**을 보여 준다. 진행률이나 완료 현황을 기록하는 문서는 아니다. 각 이슈의 실제 상태·막힌 이유는 연결된 이슈에서, 검토·병합 여부는 해당 PR에서 확인한다. 이슈가 열려 있다는 사실만으로 미착수를 뜻하지 않는다. 아래 표의 선행 작업은 **검증을 마치고 병합되어 다음 작업에서 사용할 수 있는 결과**를 뜻한다.

현재 팀 작업의 `S01`–`S20`은 이슈 #2–#21에 각각 대응하는 고정 식별자다(`#2 = S01`, `#21 = S20`). 번호는 작업 순서나 현재 진행 상태를 뜻하지 않는다. 기존 순서는 역사적 기록으로 남기고 현재 시작·완료 조건은 위 2차 직접 선행에서 확인한다.

이 표는 의존 관계의 설계이며 현재 미완료 목록이 아니다. 백엔드 인증·ORM·대화·모의 답변과 GPT 격리 어댑터, 비회원 화면 구현은 이미 있으므로 소스·테스트와 실제 이슈·PR 상태를 확인한다. 최초 흐름에서는 인증 [#2](https://github.com/next-stop-siren/Next-Stop-Siren/issues/2)와 화면 [#16](https://github.com/next-stop-siren/Next-Stop-Siren/issues/16)을 진행할 수 있다. 채팅은 PM의 [공통 ORM 준비](../01-start/stack.md#개발과-초기-db)와 #3 인증 모델 뒤 #9 대화 모델을 만들고, 그 뒤 #8 조회 함수를 시작한다. 표의 `—`는 선행 칸에서는 로컬 준비 뒤 시작 가능, 다음 칸에서는 **이 표에 있는 직접 후속 이슈가 없음**을 뜻한다. 프로젝트 전체의 완료를 뜻하지 않는다.

## 담당별 경로

| 담당 | 담당 문서 | 맡은 이슈 |
| --- | --- | --- |
| 인증 `yejoo0310` | [인증 공정](auth-flow.md) | #2–#7, #19 공동 연동 |
| 채팅·데이터·AI `davekim-dev` | [채팅·데이터·AI 공정](chat-flow.md) | #8–#15 |
| 화면 `gittul-123` | [화면 공정](frontend-flow.md) | #16–#18, #20–#21 |

담당 문서의 그림은 각자의 작업과 필요한 외부 인계를 보여 준다. 역사적 직접 선행은 마지막 승인 목표 표에 보존한다. PM `xifoxy-ru`는 정책 값을 확정하고 공통 형식·선행 이슈 PR을 검토하며, 시작 조건이 바뀌면 해당 이슈를 갱신한다.

**공동 목표**

로그인 → 모의 완성 답변 → 저장 → 새로고침 뒤 재조회 → [#19 인증·채팅·화면 연동](https://github.com/next-stop-siren/Next-Stop-Siren/issues/19)

아래 그림은 대기열 도입 전 주요 인계 기록이다. 현재 서버 스트리밍·재시도는 병합됐으며 2차 작업은 위 현재 표를 따른다.

```mermaid
flowchart TD
  PM["PM 공통 ORM 준비"] --> A3
  A2["#2 재사용 인증 테스트 값"] --> A3["#3 인증 ORM 모델"] --> A4["#4 이메일 가입"] --> A5["#5 비밀번호 로그인"]
  A3 --> A6["#6 Google 로그인"]
  A3 --> A7["#7 refresh·logout"]
  A5 --> F17["#17 가입·로그인 화면"]
  A6 --> F17
  A7 --> F17
  F16["#16 비회원 소개"] --> F17
  classDef external stroke-dasharray:5 4;
  class PM external;
  click PM "../01-start/stack.md#개발과-초기-db" "공통 ORM 준비 보기"
```

```mermaid
flowchart TD
  A3["#3 인증 ORM 모델"] --> C9["#9 대화 ORM 모델"] --> C8["#8 내 대화 조회 함수·테스트"] --> C10["#10 대화 API"] --> C11["#11 모의 답변 저장·재조회"]
  C10 --> F18["#18 완성 답변 화면"]
  C11 --> F18
  F17["#17 가입·로그인 화면"] --> F18
  F18 --> I19["#19 공동 연동"]
```

## 기존 S01–S20 직접 선행·후속 기록

| 담당 | 이슈·결과 | 직접 선행 | 직접 후속 |
| --- | --- | --- | --- |
| 인증 | [#2 재사용 인증 테스트 값](https://github.com/next-stop-siren/Next-Stop-Siren/issues/2) | — | #3 |
| 인증 | [#3 인증 ORM 모델](https://github.com/next-stop-siren/Next-Stop-Siren/issues/3) | #2 + [PM 공통 ORM 준비](../01-start/stack.md#개발과-초기-db) | #4, #6, #7, #9 |
| 인증 | [#4 이메일 가입](https://github.com/next-stop-siren/Next-Stop-Siren/issues/4) | #3 | #5 |
| 인증 | [#5 비밀번호 로그인](https://github.com/next-stop-siren/Next-Stop-Siren/issues/5) | #4 | #17 |
| 인증 | [#6 Google 로그인](https://github.com/next-stop-siren/Next-Stop-Siren/issues/6) | #3 | #17 |
| 인증 | [#7 refresh·logout](https://github.com/next-stop-siren/Next-Stop-Siren/issues/7) | #3 | #17 |
| 인증·공동 연동 | [#19 인증·채팅·화면 연동](https://github.com/next-stop-siren/Next-Stop-Siren/issues/19) | #10, #11, #17, #18 | — |
| 채팅 | [#9 대화 ORM 모델](https://github.com/next-stop-siren/Next-Stop-Siren/issues/9) | #3 | #8 |
| 채팅 | [#8 내 대화 ORM 조회 함수·테스트](https://github.com/next-stop-siren/Next-Stop-Siren/issues/8) | #9 | #10 |
| 채팅 | [#10 대화 생성·목록·이력 API](https://github.com/next-stop-siren/Next-Stop-Siren/issues/10) | #8 | #11, #15, #18, #19 |
| 채팅 | [#11 모의 완성 답변 저장·재조회](https://github.com/next-stop-siren/Next-Stop-Siren/issues/11) | #10 | #12, #13, #14, #15, #18, #19 |
| 채팅 | [#12 실제 AI 어댑터·제한 시험](https://github.com/next-stop-siren/Next-Stop-Siren/issues/12) | #11 | — |
| 채팅 | [#13 스트리밍](https://github.com/next-stop-siren/Next-Stop-Siren/issues/13) | #11 | #20 |
| 채팅 | [#14 수동 재시도](https://github.com/next-stop-siren/Next-Stop-Siren/issues/14) | #11 | #21 |
| 채팅 | [#15 회원 한도·중복 보호](https://github.com/next-stop-siren/Next-Stop-Siren/issues/15) | #10, #11 | — |
| 화면 | [#16 비회원 소개](https://github.com/next-stop-siren/Next-Stop-Siren/issues/16) | — | #17 |
| 화면 | [#17 가입·로그인 화면](https://github.com/next-stop-siren/Next-Stop-Siren/issues/17) | #5, #6, #7, #16 | #18, #19 |
| 화면 | [#18 완성 답변 채팅 화면](https://github.com/next-stop-siren/Next-Stop-Siren/issues/18) | #10, #11, #17 | #19, #20, #21 |
| 화면 | [#20 스트리밍 화면](https://github.com/next-stop-siren/Next-Stop-Siren/issues/20) | #13, #18 | — |
| 화면 | [#21 재시도 화면](https://github.com/next-stop-siren/Next-Stop-Siren/issues/21) | #14, #18 | — |

## 막히기 쉬운 인계

- **PM 공통 ORM 준비 → #3 → #9 → #8 → #10:** PM은 공통 엔진·세션·모델 등록과 보호된 테스트 DB 초기화를 제공한다. #3 인증 모델, #9 대화 모델을 검증·병합한 뒤 #8의 소유권 조회 함수와 자동 검사를 작성한다. #10은 이 함수를 재사용한다. 인증 기능 전체 완료는 #9의 조건이 아니다.
- **#5·#6·#7 → #17:** 화면 담당은 기다리는 동안 승인된 [API·인증 형식](../04-reference/api.md#인증-요청응답)을 읽고 화면 상태, 가짜 응답 예시, 검사 시나리오를 준비할 수 있다. #17 구현 시작·실제 API 연동·완료에는 기존 네 선행 조건(#5·#6·#7·#16)을 그대로 적용한다.
- **#11 → #12~#15·#18:** 채팅 담당은 모의 완성 답변의 저장·재조회 경로를 먼저 검증한다. 당시 #11은 입력 기준과 동기 생성을 구현했다. PR #62 이후에는 접수·실행·구독 분리와 실행기 복구를 쓴다. #12(S11)의 제공자·모델·호출·격리 시험은 승인된 [GPT 기준](../04-reference/ai.md)을 따른다. 대기열·한도·재시도는 PR #62에 연결됐다. 이전 D4·요청별 스트림은 현재 계약이 아니다. 목표 인계는 아래 표를 따른다.
- **#17·#18 → #19:** 화면 작업이 늦어지면 인증·채팅 담당은 이미 승인된 형식의 연동 검사와 선행 조건이 충족된 독립 후속 작업을 준비한다. PM은 다른 작업을 막는 이슈와 PR 검토를 우선한다.
- **#13 → #20, #14 → #21:** 서버 결과와 화면 동작을 각각 인계해 함께 확인한다. 실제 AI를 사용자에게 열려면 #12의 제한 시험 외에도 #15와 #19의 결과 및 배포 검증이 필요하다.

일정이나 소요 시간이 정해지지 않았으므로 이 문서는 완료 날짜나 예상 최장 경로를 제시하지 않는다. 최신 착수·차단·검토·완료 판단은 [GitHub 이슈 목록](https://github.com/next-stop-siren/Next-Stop-Siren/issues)에서 해당 이슈와 연결 PR을 확인한다.

## 승인된 대기열 목표 작업의 직접 선행

아래는 PR #55에서 승인한 **당시 실제 API 연동 완료 계획**의 직접 선행 기록이다. #18·#20·#21은 이후 목업 범위로 종료됐으므로 실제 연결이 완료됐다는 뜻이 아니다. 위 기존 S01–S20 공정은 역사적 기반을 보존한다. 새 작업은 S 번호를 붙이지 않는다. 공유 작업과 입장·예약·정산 인터페이스와 상태·오류·허용 동작을 먼저 합의한다. 그 뒤 #52 기반과 #15 한도를 독립 진행하며 서로 완료를 선행으로 요구하지 않는다. mock 화면·가짜 응답·시나리오 준비는 계약을 읽고 먼저 가능하지만 실제 연동 완료를 뜻하지 않는다.

| 담당 | 목표 작업 | 직접 선행(실제 연동 완료) | 직접 후속 |
| --- | --- | --- | --- |
| davekim-dev | [#15](https://github.com/next-stop-siren/Next-Stop-Siren/issues/15) 한도·정산 | [#10](https://github.com/next-stop-siren/Next-Stop-Siren/issues/10), [#11](https://github.com/next-stop-siren/Next-Stop-Siren/issues/11) | [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53) |
| gittul-123 | [#17](https://github.com/next-stop-siren/Next-Stop-Siren/issues/17) 인증 화면 | [#5](https://github.com/next-stop-siren/Next-Stop-Siren/issues/5), [#6](https://github.com/next-stop-siren/Next-Stop-Siren/issues/6), [#7](https://github.com/next-stop-siren/Next-Stop-Siren/issues/7), [#16](https://github.com/next-stop-siren/Next-Stop-Siren/issues/16) | [#18](https://github.com/next-stop-siren/Next-Stop-Siren/issues/18), [#19](https://github.com/next-stop-siren/Next-Stop-Siren/issues/19) |
| gittul-123 | [#18](https://github.com/next-stop-siren/Next-Stop-Siren/issues/18) 채팅·대기열 화면 | [#10](https://github.com/next-stop-siren/Next-Stop-Siren/issues/10), [#11](https://github.com/next-stop-siren/Next-Stop-Siren/issues/11), [#17](https://github.com/next-stop-siren/Next-Stop-Siren/issues/17), [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53) | [#19](https://github.com/next-stop-siren/Next-Stop-Siren/issues/19), [#20](https://github.com/next-stop-siren/Next-Stop-Siren/issues/20), [#21](https://github.com/next-stop-siren/Next-Stop-Siren/issues/21), [#54](https://github.com/next-stop-siren/Next-Stop-Siren/issues/54) |
| yejoo0310 | [#19](https://github.com/next-stop-siren/Next-Stop-Siren/issues/19) 인증·소유권 통합 | [#10](https://github.com/next-stop-siren/Next-Stop-Siren/issues/10), [#11](https://github.com/next-stop-siren/Next-Stop-Siren/issues/11), [#17](https://github.com/next-stop-siren/Next-Stop-Siren/issues/17), [#18](https://github.com/next-stop-siren/Next-Stop-Siren/issues/18), [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53) | [#54](https://github.com/next-stop-siren/Next-Stop-Siren/issues/54) |
| gittul-123 | [#20](https://github.com/next-stop-siren/Next-Stop-Siren/issues/20) 구독·재접속 화면 | [#13](https://github.com/next-stop-siren/Next-Stop-Siren/issues/13), [#18](https://github.com/next-stop-siren/Next-Stop-Siren/issues/18), [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53) | [#54](https://github.com/next-stop-siren/Next-Stop-Siren/issues/54) |
| gittul-123 | [#21](https://github.com/next-stop-siren/Next-Stop-Siren/issues/21) 재시도·건너뛰기 화면 | [#14](https://github.com/next-stop-siren/Next-Stop-Siren/issues/14), [#18](https://github.com/next-stop-siren/Next-Stop-Siren/issues/18), [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53) | [#54](https://github.com/next-stop-siren/Next-Stop-Siren/issues/54) |
| davekim-dev | [#52](https://github.com/next-stop-siren/Next-Stop-Siren/issues/52) 영속 대기열·실행·복구 | [#10](https://github.com/next-stop-siren/Next-Stop-Siren/issues/10), [#11](https://github.com/next-stop-siren/Next-Stop-Siren/issues/11) | [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53) |
| davekim-dev | [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53) 대기열 API 통합 | [#15](https://github.com/next-stop-siren/Next-Stop-Siren/issues/15), [#52](https://github.com/next-stop-siren/Next-Stop-Siren/issues/52) | [#18](https://github.com/next-stop-siren/Next-Stop-Siren/issues/18), [#19](https://github.com/next-stop-siren/Next-Stop-Siren/issues/19), [#20](https://github.com/next-stop-siren/Next-Stop-Siren/issues/20), [#21](https://github.com/next-stop-siren/Next-Stop-Siren/issues/21), [#54](https://github.com/next-stop-siren/Next-Stop-Siren/issues/54) |
| yejoo0310 | [#54](https://github.com/next-stop-siren/Next-Stop-Siren/issues/54) 독립 통합·결함 검증 | [#18](https://github.com/next-stop-siren/Next-Stop-Siren/issues/18), [#19](https://github.com/next-stop-siren/Next-Stop-Siren/issues/19), [#20](https://github.com/next-stop-siren/Next-Stop-Siren/issues/20), [#21](https://github.com/next-stop-siren/Next-Stop-Siren/issues/21), [#53](https://github.com/next-stop-siren/Next-Stop-Siren/issues/53) | — |

#17은 기존 인증 범위만 유지한다. Google 실패 복귀는 PR #50에서 제외된 후속 #69 작업이다. #69의 서버 처리와 자체 검증은 `1cbf709`에 반영됐으며, 실패 화면 연결·실제 Google 전체 흐름·독립 검토는 남아 있다. [연동 안내](../03-development/google-login-failure.md)를 따른다. #19는 인증·소유권과 비공개 화면 격리를 맡고 전체 대기열 검증은 #54가 독립 수행한다. 공개 AI·배포 준비는 별도다.

```mermaid
flowchart TD
  Q5["#5 기존 선행"]
  Q6["#6 기존 선행"]
  Q7["#7 기존 선행"]
  Q10["#10 대화 API"]
  Q11["#11 모의 답변"]
  Q13["#13 현재 스트리밍"]
  Q14["#14 현재 재시도"]
  Q15["#15 한도·정산"]
  Q16["#16 기존 선행"]
  Q17["#17 인증 화면"]
  Q18["#18 채팅·대기열 화면"]
  Q19["#19 인증·소유권 통합"]
  Q20["#20 구독·재접속 화면"]
  Q21["#21 재시도·건너뛰기 화면"]
  Q52["#52 영속 대기열·실행·복구"]
  Q53["#53 대기열 API 통합"]
  Q54["#54 독립 통합·결함 검증"]
  Q10 --> Q15
  Q11 --> Q15
  Q5 --> Q17
  Q6 --> Q17
  Q7 --> Q17
  Q16 --> Q17
  Q10 --> Q18
  Q11 --> Q18
  Q17 --> Q18
  Q53 --> Q18
  Q10 --> Q19
  Q11 --> Q19
  Q17 --> Q19
  Q18 --> Q19
  Q53 --> Q19
  Q13 --> Q20
  Q18 --> Q20
  Q53 --> Q20
  Q14 --> Q21
  Q18 --> Q21
  Q53 --> Q21
  Q10 --> Q52
  Q11 --> Q52
  Q15 --> Q53
  Q52 --> Q53
  Q18 --> Q54
  Q19 --> Q54
  Q20 --> Q54
  Q21 --> Q54
  Q53 --> Q54
```
