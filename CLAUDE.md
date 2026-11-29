# care-compare 프로젝트 컨텍스트

## 무엇을 만드는가
서울시 25개 구의 **장기요양기관(요양원/주야간보호센터) 비교 사이트**.
data.go.kr 공공데이터(서비스 B550928, 국민건강보험공단_장기요양기관 검색 서비스)로 시설 목록·정원/현원(빈자리)·비급여 비용을 수집해 정적 사이트로 배포.
목적은 직장 소득과 별개의 블로그/사이트 수익화 — SEO 트래픽이 핵심이라 "진짜 쓸모 있는 도구"로 승부해야 함(애드센스 등 수익화는 추후).

## 라이선스 확인 완료
B550928의 공공데이터포털 "이용허락범위"는 **"제한 없음"** (상업적 이용·2차 저작물 작성 모두 허용). 재확인 불필요.

## 파이프라인 구조
```
fetch_longterm_care.py   → output/seoul_all.csv, seoul_all_nonbenefit.csv (API 호출. 상세조회는 A03/A04/B03만, 비급여는 KST 월요일만)
fetch_general_status.py  → output/general_status.csv (주소/전화, 증분 수집)
aggregate_nonbenefit.py  → output/facility_nonbenefit_monthly.csv (월별 비급여 비용 집계)
build_data.py            → site/data.json (위 CSV들을 사이트 스키마로 병합)
validate_data.py         → 직전 커밋 data.json과 비교해 급감·누락이면 실패(커밋·배포 차단)
generate_site.py         → dist/ (실제 배포되는 정적 HTML 전체)
```
- `refresh-data.yml`(매일 UTC 20:00=KST 05:00, 수동 실행 가능): fetch → general_status → aggregate → build_data → **validate** → 변경 있으면 커밋·푸시. `timeout-minutes: 150`.
- `deploy.yml`: `main` push **또는** `refresh-data`가 `main`에서 **성공**으로 끝났을 때(`workflow_run`) build_data + generate_site 후 Pages 배포.
- ⚠️ **GITHUB_TOKEN으로 푸시한 커밋은 push 이벤트를 일으키지 않음**(GitHub의 연쇄 실행 방지 규칙). 예전엔 "데이터 커밋이 deploy를 트리거한다"고 잘못 알고 있었고, 실제로 2026-11-28 데이터 커밋 후 배포가 안 돼 발견. 그래서 `workflow_run`으로 이어받는다. PAT로 푸시하는 우회는 오래 사는 광범위 권한 비밀키가 생겨 쓰지 않음.
- `workflow_run` 이벤트의 `head_sha`는 갱신이 **시작된** 커밋(데이터 커밋 이전)이라, deploy는 이때 반드시 최신 `main`을 체크아웃한다(`deploy.yml`의 checkout ref 조건).

**중요**: `fetch_longterm_care.py`는 `seoul_all.csv`/`seoul_all_nonbenefit.csv`(접미사 없음)로 저장하지만, `build_data.py`/`aggregate_nonbenefit.py`는 `_fixed` 접미사 파일을 우선 찾음(과거 버그 수정 흔적). `refresh-data.yml`이 매번 rename 처리하므로 로컬에서 수동 실행할 땐 이 차이를 기억할 것. 두 스크립트 모두 접미사 없는 파일로 폴백하도록 이미 처리돼 있음.

## 꼭 지켜야 할 설계 결정 (이유 포함)

1. **구별 페이지는 반드시 실제 통계를 포함해야 함** (`district_stats()`). 블로그/브런치류 사이트가 "지역명만 바꾼 템플릿 양산"으로 검색엔진 제재를 받은 선례가 있어 조사됨 — 25개 구 페이지가 복붙처럼 보이면 SEO에 치명적. 기관 수·빈자리 수·유형 분포·비용 범위 등 구마다 다른 실제 숫자를 인트로에 반드시 넣을 것.

2. **링크는 반드시 상대경로**(`href="gu/..."`, `href="../../"`). 원래 프로젝트 사이트(`jewonshin.github.io/care-compare/`, 도메인 루트 아님)라 `href="/..."` 절대경로가 깨졌던 적 있음. 지금은 커스텀 도메인 루트로 서비스되지만 github.io 주소·로컬 미리보기에서도 동작하도록 상대경로 유지. 머리글/바닥글은 `header_html(root)`/`footer_html(root, ...)`에 루트까지의 상대경로(홈 `""`, 구 페이지 `"../../"`, 소개·개인정보 `"../"`)를 넘겨 만든다.

3. **HTML 이스케이프 필수**. 기관명에 `&` 같은 특수문자가 실제로 존재함(예: "숲속데이케어&재가복지센터"). Python SSR(`html.escape`)과 클라이언트 JS(`esc()` 헬퍼) 양쪽 다 적용돼 있어야 함.

4. **행정구역-실주소 불일치는 제외가 아니라 경고 배지로 표시**. 전체 1,020개 중 6개(0.6%)가 행정상 서울 소속이지만 실제 주소는 타 시/도(주로 "서울시립" 시설이 경기/강원에 물리적으로 위치). 원본 API(`siGunGuCd`) 자체가 그렇게 등록돼 있어 우리 쪽 필터링 버그가 아님 — 서울 거주자 자격요건상 유효할 수 있어 제외하지 않고 `region_mismatch` 경고만 표시. 판정은 매 빌드마다 자동: 주소 첫 토큰이 "서울…"이고 구 이름이 독립 토큰으로 있어야 정상(단순 포함 검사는 부산 중구·강서구 같은 동명 구를 놓침). SSR/JS 양쪽 같은 규칙.

5. **데이터 신선도**: `stpRptDt`(현황보고일자) 필드는 "현원이 마지막으로 갱신된 날짜"가 아니라 정원 변경 신고일로 보임(1986~2026 넓게 분포) — 현원(빈자리) 자체의 갱신 시점을 보장하는 필드가 아님. 각 기관이 공단 시스템에 입소/퇴소를 직접 입력하는 구조라 완전한 실시간은 아니므로, 매일 자동 재수집으로 지연을 최소화하는 전략을 취함.

6. **한국어 줄바꿈**: `body`에 `word-break:keep-all`(어절 단위 줄바꿈) 적용. 숫자+단위·전화번호처럼 끊기면 안 되는 덩어리는 `<span class="nw">`(nowrap)로 감쌀 것. 카드의 빈자리 배지는 기관명 줄에만 두고 메타/주소 줄은 카드 전체 폭을 쓰게 해야 모바일에서 "95\n명" 같은 줄바꿈이 안 생김.

7. **API 호출 수 = 실행 시간. 사이트가 쓰는 것만 조회**. 상세조회(입소인원·비급여) API는 `longTermAdminSym`(기관코드)가 필수라 **기관마다 1회씩만 호출 가능**(일괄 조회 없음). 목록 API에는 정원/현원이 없음. 과거엔 서울 전체 6,090곳(방문요양 등 재가 포함)을 전부 상세조회해 약 12,000회 호출 → GitHub Actions에서 **5시간 26분**(6시간 제한 직전)이 걸렸음. 사이트는 A03/A04/B03(약 1,020곳)만 쓰므로 그 외 유형은 목록에서 건너뛰고, 비급여(거의 안 바뀜)는 KST 월요일에만 받는다(`NONBENEFIT_MODE`: auto/always/never, 수동 실행 시 선택 가능). 평일 약 1,000회, 월요일 약 2,000회 호출. 하루 오퍼레이션별 10,000건 한도 대비 여유 큼. 병렬 호출은 공공 API에 부담을 주고 차단 위험이 있어 아직 도입하지 않음(필요 시 소수 동시성으로).

8. **일시적 네트워크 오류는 재시도, 영구 오류는 즉시 실패**. data.go.kr 게이트웨이는 가끔 TLS 핸드셰이크 타임아웃·5xx를 냄(2026-11-28 첫 매일 실행이 타임아웃 1회로 전체 실패). `_urlopen_with_retry()`가 네트워크성 오류·5xx만 2·4·8·16초 백오프로 최대 5회 시도. 4xx·트래픽 초과는 재시도해도 같으므로 즉시 실패. 두 fetch 스크립트에 같은 헬퍼가 있음.

9. **자동 배포에는 반드시 데이터 검증이 앞서야 함**. 수집이 "성공"해도 API 장애로 빈/반쪽 데이터일 수 있고, 자동 배포가 붙으면 그게 그대로 공개됨. `validate_data.py`가 커밋 직전에 검사: 기관 900곳 이상·직전 대비 20% 넘게 감소 금지·25개 구 전부·정원 정보 비율 90% 이상·비급여 정보 기관 수 20% 넘게 감소 금지. 실패하면 커밋·배포 모두 안 되고 기존 사이트 유지. 정상 데이터가 실제로 크게 바뀐 경우(예: 대상 유형 확대)엔 임계값을 의도적으로 조정할 것.

10. **신선도 표현은 실제 갱신 주기와 일치**: "실시간" 금지, "매일 업데이트"로. 모든 페이지 head는 `head_meta()`로 만들어 OG·트위터 카드를 넣는다. 공유 이미지는 `assets/og-image.html`을 고친 뒤 Playwright로 1200×630 캡처해 `assets/og-image.png`를 갱신(빌드가 dist로 복사). 바꾼 뒤엔 카카오 공유 디버거에서 캐시 초기화.

11. **갱신 작업의 푸시는 `pull --rebase` + 재시도**. 수집이 오래 걸리는 동안 `main`에 다른 커밋이 올라오면 단순 `git push`는 거부돼 그날 갱신이 실패한다(2026-11-29 실제 발생). `refresh-data.yml`이 푸시 직전에 최신 `main` 위로 데이터 커밋을 다시 얹고 최대 5회 재시도하며, 같은 파일 충돌이면 억지로 합치지 않고 실패한다. 그래도 수동 실행 중에는 `main`에 불필요한 푸시를 피하는 게 좋다.

## 작업 기록 규칙 (반드시 지킬 것)
장애를 고쳤거나, 대안을 비교해 무언가를 결정했거나, 사용자에게 보이는 동작을 바꿨으면 **같은 작업 안에서** 기록을 남긴다.
- 위치: `docs/records/` — `TEMPLATE.md`를 복사해 `YYYY-MM-DD-영문-슬러그.md`로 만들고, `docs/records/README.md` 표에 한 줄 추가(최신이 위).
- 형식: 상황(증상·에러·수치 그대로) → 원인 → 대처 → 근거(기각한 대안 포함) → 검증 → 재발 방지 → 범용 교훈.
- 검증을 아직 못 했으면 "검증 대기"로 쓰고, 확인되면 같은 문서를 갱신한다.
- "범용 교훈 후보: 예"인 기록은 범용 저장소(아래 dev-playbook)에도 프로젝트 고유 내용을 뺀 일반화 버전으로 옮긴다.
- 위 "꼭 지켜야 할 설계 결정"에는 결론과 한 줄 이유만, 경위와 상세 근거는 기록 문서에 둔다.
- 범용 저장소: `JeWonShin/dev-playbook` (Private). 새 기능·배포·자동화를 설계하기 전에 그 저장소의 `checklists/new-web-service.md`와 관련 `lessons/`를 확인한다. 옮길 땐 그 저장소 `CLAUDE.md`의 일반화 규칙을 따르고, 교훈 문서의 "사례"에 이 저장소 기록 링크를 단다.

## GitHub/배포 관련 트러블슈팅 메모
- 저장소는 Public(GitHub Pages가 개인 계정 Private 저장소에서 유료 플랜 없이 비활성화되는 제약 때문). 코드에 시크릿 없음, API 키는 Actions secrets(`DATA_GO_KR_API_KEY`)에만 있음 — 공개해도 안전.
- 워크플로 파일(`.github/workflows/*.yml`)을 push하려면 PAT에 `workflow` scope 필요(`repo`만으로는 거부됨).
- Settings → Actions → General → Actions permissions가 "Disable actions"로 돼 있으면 어떤 워크플로도 안 돌아감 — "Allow all actions and reusable workflows"로 설정+저장 필요.
- 문의 메일: `contact@yoyangcompare.com` (Cloudflare Email Routing → 운영자 개인 메일로 전달, 수신 전용). `generate_site.py`의 `CONTACT_EMAIL` 한 곳에서 바닥글·소개·개인정보처리방침에 반영. 개인 메일 주소는 사이트·저장소에 쓰지 않는다.
- 커스텀 도메인 확정: `yoyangcompare.com` (Cloudflare Registrar에서 구매, DNS는 Cloudflare에서 'DNS 전용'(회색 구름)으로 GitHub Pages를 가리킴). `generate_site.py`의 `SITE_URL`에 반영됨. 도메인을 바꾸면 이 상수만 바꾸고 재배포.

## 아직 미정/보류
- 수집 축소·검증·`workflow_run` 자동배포 적용 후 첫 실행 결과(소요 시간, 자동 배포 연결) 모니터링 필요.
- 애드센스·방문 통계 등 쿠키를 쓰는 도구를 넣기 전에 `privacy_body()`의 쿠키 항목과 `PRIVACY_EFFECTIVE_DATE`를 먼저 갱신할 것(현재 방침은 "쿠키 미사용"으로 명시돼 있음).
