# 데이터 갱신이 도는 동안 main에 다른 커밋이 올라오면 마지막 푸시가 거부됨

- **날짜**: 2026-11-29
- **유형**: 장애
- **영역**: GitHub Actions, git
- **관련 커밋/파일**: `.github/workflows/refresh-data.yml`(Commit refreshed data 단계)
- **범용 교훈 후보**: 예

## 상황
수집 단축 후 수동 실행(run 46224046455)이 1시간 29분 만에 수집·검증까지 성공하고 데이터 커밋도 만들었지만 마지막 `git push`에서 실패했다.

```
! [rejected]        main -> main (fetch first)
error: failed to push some refs to 'https://github.com/…'
hint: Updates were rejected because the remote contains work that you do not have locally.
```
(커밋 만들기까지: `3 files changed, 67 insertions(+), 5817 deletions(-)`) 자동 배포도 이어지지 않았다(앞 워크플로가 실패했으므로 설계대로).

## 원인
갱신 작업은 시작 시점의 `main`을 체크아웃해 몇십 분~몇 시간 작업한다. 그 사이 같은 날 사람이(여기선 코드·문서 커밋을 올린 운영 세션이) `main`에 커밋 4개를 올려 원격이 앞서 나갔다. 단순 `git push`는 fast-forward가 아니면 거부된다. 앞선 실행들은 도중에 아무도 푸시하지 않아 드러나지 않았다.

## 대처
커밋 단계를 다음 순서로 변경:
1. 변경이 없으면 커밋·푸시 없이 정상 종료.
2. 커밋 후 `git pull --rebase origin main`으로 최신 `main` 위에 데이터 커밋을 다시 얹고 `git push origin HEAD:main`.
3. 푸시 순간 또 다른 푸시가 끼어들 수 있어 최대 5회, 5·10·15·20초 간격으로 재시도.
4. 충돌하면 `git rebase --abort` 후 재시도하고, 끝내 안 되면 `::error::`로 실패시킨다.

## 근거
- 데이터 커밋은 `output/`와 `site/data.json`만 건드리고 사람이 올리는 코드·문서 커밋은 그 파일들을 건드리지 않아 보통 충돌하지 않는다. 그래서 rebase가 맞다.
- 같은 파일이 충돌하면 자동 해결을 시도하지 않는다. 데이터는 다음 실행이 최신 `main`에서 새로 받으면 되므로 억지로 합치는 것보다 실패가 안전하다.
- 기각한 대안: `git push --force`(다른 사람의 커밋을 지울 수 있음), 작업 시작 직후 미리 push(결과물이 없음), 갱신 중 `main` 푸시를 금지(운영 규칙으로는 지켜지지 않음).
- 얕은 복제(체크아웃 기본 `fetch-depth: 1`)에서도 `pull --rebase`가 되는지 몰라 로컬에서 먼저 시험했고 되는 것을 확인해 `fetch-depth` 변경은 하지 않았다.

## 검증
- 로컬 시뮬레이션(bare 저장소): 수정 전 방식은 `rejected (fetch first)`로 실패(오늘 실패 재현) / 수정 후 방식은 전체 복제·얕은 복제 모두 성공하고 다른 사람의 커밋 보존 / 변경 없는 날 exit 0 / 같은 파일 충돌 시 3회 시도 후 실패하고 원격 `main`은 변경 없음.
- actionlint 통과.
- **실제 Actions 재실행 성공**(run 46268876174, 2026-11-29): 실행이 시작된 직후(13:42:47) `main`에 문서 커밋(`e471d8a`)을 일부러 올려 경합을 만들었다. 실행의 체크아웃은 그 이전 커밋(`d29d8b0`)이었다. 14:17 로그:
  ```
  d29d8b0..e471d8a  main -> origin/main
  Rebasing (1/1)
  Successfully rebased and updated refs/heads/main.
  e471d8a..6e778ba  HEAD -> main
  푸시 성공 (시도 1)
  ```
  데이터 커밋 `6e778ba`가 내 커밋 `e471d8a` 위에 얹혀 올라갔고 내 커밋은 보존됐다. 수집 34분, 검증 통과.

## 재발 방지 / 남은 일
- 이 단계가 성공해야 `workflow_run`으로 자동 배포가 이어진다(→ `2026-11-28-auto-deploy-not-triggered.md`). 같은 실행에서 연쇄까지 확인함(배포가 7초 뒤 자동 실행·성공).

## 범용 교훈
오래 걸리는 예약 작업이 마지막에 커밋·푸시한다면, 그 사이 다른 푸시가 올라올 것을 전제로 "푸시 직전에 `pull --rebase` + 재시도 + 충돌 시 실패"로 만든다. 단순 `git push`는 작업 시간이 길수록 확률적으로 실패한다.
