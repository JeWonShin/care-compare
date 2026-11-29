# SITE_URL이 placeholder로 남아 canonical·sitemap이 존재하지 않는 도메인을 가리킴

- **날짜**: 2026-11-27
- **유형**: 장애(잠재)
- **영역**: SEO, 정적 사이트 생성
- **관련 커밋/파일**: `6e60f04`, `c09234e`, `generate_site.py`(`SITE_URL`)
- **범용 교훈 후보**: 예

## 상황
`generate_site.py`의 `SITE_URL`이 `https://care-compare.example.com`(TODO placeholder)인 채로 배포되고 있었다. 이 값이 모든 페이지의 `<link rel="canonical">`, `sitemap.xml`, `robots.txt`의 Sitemap 줄에 들어갔다.

## 원인
"도메인 정해지면 바꾼다"는 TODO를 남긴 채 배포 단계로 넘어감. 배포 후에도 화면상으로는 아무 문제가 보이지 않아 발견이 늦었다.

## 대처
1. 도메인 결정 전이라도 실제 주소(`https://jewonshin.github.io/care-compare`)로 즉시 교체.
2. 커스텀 도메인 구매 후 `https://yoyangcompare.com`으로 다시 교체.

## 근거
canonical은 "이 페이지의 원본 주소"를 검색엔진에 알리는 신호라, 없는 도메인을 가리키면 실제 페이지가 색인에서 빠질 수 있다. 화면엔 안 보이고 검색 유입만 0이 되는 종류의 버그라 가장 먼저 고쳐야 했다.

## 검증
재생성한 `dist/`의 canonical·sitemap·robots.txt가 실제 도메인을 가리키는 것을 확인.

## 재발 방지 / 남은 일
- `SITE_URL` 한 곳만 바꾸면 전부 반영되는 구조 유지.
- 프로젝트 사이트(`user.github.io/repo/`)는 robots.txt가 도메인 루트에 없어 검색엔진이 읽지 않는다 → 커스텀 도메인 연결로 해소. 그 전엔 Search Console에 sitemap을 직접 제출해야 했다.

## 범용 교훈
배포 전 체크리스트에 "canonical·sitemap·og:url이 실제 운영 도메인인가"를 넣는다. placeholder URL은 화면에 안 드러나서 SEO만 조용히 망친다.
