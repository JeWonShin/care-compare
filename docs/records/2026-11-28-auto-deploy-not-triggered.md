# 데이터 커밋 후 사이트가 자동 배포되지 않음(GITHUB_TOKEN 푸시는 워크플로를 트리거하지 않음)

- **날짜**: 2026-11-28
- **유형**: 장애(설계 오류)
- **영역**: GitHub Actions, 배포
- **관련 커밋/파일**: `f239a5a`, `.github/workflows/deploy.yml`, `.github/workflows/refresh-data.yml`
- **범용 교훈 후보**: 예

## 상황
`refresh-data`가 16:19 UTC에 데이터 커밋(`67243c7`)을 푸시했는데 `deploy.yml`이 실행되지 않았다. 마지막 배포는 사람이 코드를 푸시한 10:52 UTC.

## 원인
GitHub Actions가 기본 `GITHUB_TOKEN`으로 푸시한 커밋은 push 이벤트로 다른 워크플로를 실행하지 않는다(무한 연쇄 방지 규칙). "데이터 커밋 → push → deploy"라는 설계 전제가 처음부터 틀렸고, 문서(CLAUDE.md·README)에도 그렇게 적혀 있었다. 결과적으로 매일 데이터를 받아도 사람이 코드를 푸시할 때만 사이트에 반영됐다.

## 대처
- `deploy.yml`에 `workflow_run` 트리거 추가: "Refresh care-facility data"가 `main`에서 끝나면 실행.
- job 조건: `workflow_run`일 땐 `conclusion == 'success'`이고 `head_branch == 'main'`일 때만.
- checkout: `workflow_run`일 땐 **최신 `main`**을 받음. 이벤트의 `head_sha`는 갱신이 *시작된* 커밋이라 방금 푸시한 데이터 커밋이 빠져 있기 때문.
- 배포 job 권한은 기존대로 최소(`contents: read`, `pages: write`, `id-token: write`).

## 근거(기각한 대안)
- **PAT로 푸시**: 오래 유효하고 권한 넓은 비밀키를 저장소에 둬야 해서 기각.
- **`workflow_run` 보안 우려**: 위험한 건 포크 PR 같은 외부 코드가 트리거가 되는 경우. 여기선 트리거 워크플로가 schedule/workflow_dispatch로만 돌고, 이름·브랜치·성공 조건으로 좁혀 위험이 낮다.
- 무한 루프 없음: deploy는 푸시하지 않는다. 중복 배포는 기존 `concurrency: pages`로 직렬화.
- 이 변경으로 "잘못된 데이터 자동 공개" 위험이 새로 생겨 데이터 검증을 함께 도입(→ `2026-11-29-validate-before-auto-deploy.md`).

## 검증
actionlint 통과. 실제 `workflow_run` 연쇄 실행은 **검증 대기**(수동 갱신 실행 완료 후 deploy가 자동 실행되는지 확인).

## 범용 교훈
GitHub Actions에서 "워크플로가 푸시한 커밋으로 다른 워크플로를 돌린다"는 기본 토큰으론 안 된다. `workflow_run`(성공·브랜치 조건 + 최신 브랜치 체크아웃) 또는 한 워크플로 안에서 이어서 처리한다. 설계 문서에 적힌 자동화 연결은 실제 실행 기록으로 한 번은 확인한다.
