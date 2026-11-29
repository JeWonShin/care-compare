# 커스텀 도메인 선택과 GitHub Pages 연결(Cloudflare DNS)

- **날짜**: 2026-11-27
- **유형**: 결정
- **영역**: 도메인/DNS, 배포
- **관련 커밋/파일**: `c09234e`, `generate_site.py`(`SITE_URL`)
- **범용 교훈 후보**: 예

## 상황
수익화(애드센스)와 SEO를 위해 `github.io` 하위 주소 대신 자체 도메인이 필요했다.

## 결정과 대처
- **무료 도메인은 쓰지 않음**: 내도메인.한국·eu.org 등은 3단계 하위 주소라 애드센스 승인이 어렵고, 서비스 중단 위험(Freenom 선례)이 있으며, 나중에 옮기면 SEO 이전 비용이 든다.
- **한글 도메인 대신 영문**: 한글 도메인은 공유 시 퓨니코드(`xn--...`)로 보여 피싱처럼 보이고, 도메인 키워드의 SEO 효과는 미미하다. "언어에 구애받지 않는 웹" 원칙에도 영문이 맞다.
- **`yoyangcompare.com` 선택**: 후보 중 `.com`이 남은 것은 `yoyangcompare`와 `yoyangbigyo`. 로마자 표기가 흔들리는 `bigyo`보다 철자가 하나뿐인 `compare`가 받아 적기 쉽다.
- **Cloudflare Registrar에서 구매**: 원가 판매라 갱신가가 오르지 않는다. 단 `.kr`은 취급하지 않는다.
- **DNS**: A 레코드 4개(`185.199.108~111.153`), AAAA 4개(`2606:50c0:8000~8003::153`), `www` CNAME → `jewonshin.github.io`. 전부 **DNS 전용(회색 구름)**. 주황색(프록시)이면 GitHub이 HTTPS 인증서를 발급하지 못하는 경우가 많다.
- GitHub Settings → Pages → Custom domain 저장 → "DNS check successful" 후 Enforce HTTPS.

## 겪은 문제
- 구매 직후 접속하니 `DNS_PROBE_FINISHED_NXDOMAIN`. Cloudflare에 **DNS 레코드가 0개**였다(구매만 하고 레코드를 안 넣음).
- 레코드 추가 후에도 집 와이파이에서는 계속 안 열리고 휴대폰 데이터로는 열림 → 레코드 추가 **전에** 접속했던 "없는 도메인" 응답이 로컬/공유기에 캐시(부정 캐시)된 것. 시간이 지나거나 DNS 캐시를 비우면 해결.

## 근거
등록 정보는 WHOIS에서 자동으로 가려지지만 ICANN 규정상 실제 정보여야 하고, 등록자 이메일 인증을 15일 안에 하지 않으면 도메인이 정지될 수 있다.

## 검증
휴대폰 데이터로 `https://yoyangcompare.com` 접속 확인, GitHub Pages에서 DNS check successful·HTTPS 적용 확인.

## 범용 교훈
- 도메인 구매 ≠ 연결. 구매 직후 DNS 레코드부터 넣고, 그 전에는 브라우저로 접속해 보지 않는다(부정 캐시 때문에 "안 된다"는 착각이 생김).
- "내 컴퓨터에서만 안 됨"은 모바일 데이터 같은 다른 네트워크로 먼저 확인한다.
- GitHub Pages + Cloudflare는 DNS 전용(회색 구름)으로 시작한다.
