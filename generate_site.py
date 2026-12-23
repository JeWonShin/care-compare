#!/usr/bin/env python3
"""
장기요양기관 비교 사이트(서울·경기·인천, regions.py의 공개 범위) — 정적 사이트 생성기

site/data.json (1,020개 입소형·주야간보호형 기관) 을 읽어서:
  - dist/index.html            : 메인 진입 페이지 (스무고개 선택기 + 25개 구 링크 디렉토리)
  - dist/data.json             : 전체 데이터(기존 index.html 스무고개 로직이 그대로 사용)
  - dist/gu/{slug}/index.html  : 구별 고정 페이지 (SEO용 — 서버사이드에서 실제 기관 목록을 HTML로
                                   렌더링 + 그 구 데이터만 담은 계산기)
  - dist/gu/{slug}/data.json   : 그 구만의 데이터 슬라이스 (계산기용, 용량 절감)
  - dist/about/index.html      : 사이트 소개(데이터 출처·계산 방식·한계·독립성·문의)
  - dist/privacy/index.html    : 개인정보처리방침
  - dist/sitemap.xml, dist/robots.txt

왜 구마다 "진짜" 내용이 다른가 (브런치 템플릿 양산 사례 회피):
  - 각 페이지의 소개 문단은 그 구의 실제 집계값(기관 수, 현재 빈자리 있는 곳 수, 유형별 분포,
    일반대상자 1등급 기준 예상 월비용 최저~최고)으로 매번 새로 계산해서 넣는다. 문구를 복붙하고
    구 이름만 바꾸는 게 아니라, 숫자 자체가 구마다 실제로 다르다.
  - 기관 목록도 그 구에 실제로 있는 기관명·주소·전화번호를 그대로 노출한다(크롤러가 보는 그대로
    사람도 봄 — JS 없이도 핵심 정보가 보임).
"""
import html
import json
import shutil
import re
from pathlib import Path
from urllib.parse import quote
from datetime import datetime, timezone, timedelta

import regions as rg
from guides import get_guides, UPDATED as GUIDES_UPDATED, DISCLAIMER as GUIDE_DISCLAIMER

BASE = Path(__file__).parent
SITE_DATA = BASE / "site" / "data.json"
DIST = BASE / "dist"

SITE_URL = "https://yoyangcompare.com"  # 커스텀 도메인 (끝에 / 붙이지 말 것)

GU_SLUG = rg.SEOUL_SLUG  # 서울 구 페이지 주소(/gu/<slug>/)는 이미 색인돼 바꾸지 않는다

# 공개 범위(예: "서울·경기·인천"). 홈·소개·메타 문구에 쓴다.
SCOPE = "·".join(rg.SIDO[c]["short"] for c in rg.enabled_codes())

DAILY_RATE = {
    "A03": {"1": 93070, "2": 86340, "3": 81540, "4": 81540, "5": 81540},
    "A04": {"1": 74590, "2": 69210, "3": 63800, "4": 63800, "5": 63800},
    "B03": {"1": 69730, "2": 64590, "3": 59640, "4": 58010, "5": 56360},
}
BENEFIT_CATEGORY = {"A03": "시설", "A04": "시설", "B03": "재가"}
COPAY_RATE = {
    "일반": {"시설": 0.20, "재가": 0.15},
    "40%감경": {"시설": 0.12, "재가": 0.09},
    "60%감경": {"시설": 0.08, "재가": 0.06},
    "의료급여수급권자": {"시설": 0.0, "재가": 0.0},
}
TYPE_LABEL = {"A03": "노인요양시설", "A04": "노인요양공동생활가정", "B03": "주야간보호"}


def calc_monthly_copay(ftype, grade, burden="일반", days=30):
    daily = DAILY_RATE.get(ftype, {}).get(grade)
    if daily is None:
        return None
    cat = BENEFIT_CATEGORY[ftype]
    rate = COPAY_RATE[burden][cat]
    return round(daily * rate) * days


def fmt_won(n):
    return f"{n:,.0f}원"


def fmt_manwon(n):
    """313,800 -> '31만' (숫자 카드용 짧은 표기)."""
    return f"{round(n / 10000):,}만"


GUIDES = get_guides(calc_monthly_copay, fmt_won)


def load_data():
    return json.loads(SITE_DATA.read_text(encoding="utf-8"))


def district_stats(items):
    """그 구의 실제 집계값 계산 (페이지마다 진짜 다른 숫자가 들어가도록)."""
    n = len(items)
    with_vac = sum(1 for d in items if d.get("vac", 0) > 0)
    by_type = {}
    for d in items:
        by_type[d["type"]] = by_type.get(d["type"], 0) + 1

    totals = []
    for d in items:
        copay = calc_monthly_copay(d["type"], "1", "일반")
        if copay is None:
            continue
        nb_min = d.get("nbMin") or 0
        nb_max = d.get("nbMax") or 0
        totals.append(copay + nb_min)
        totals.append(copay + nb_max)

    cost_min = min(totals) if totals else None
    cost_max = max(totals) if totals else None

    return {
        "n": n,
        "with_vac": with_vac,
        "by_type": by_type,
        "cost_min": cost_min,
        "cost_max": cost_max,
    }


def render_facility_card(d):
    copay = calc_monthly_copay(d["type"], "1", "일반")
    vac = d.get("vac", 0)
    vac_badge = f'<span class="badge">빈자리 {vac}명</span>' if vac > 0 else '<span class="badge full">빈자리 없음</span>'

    nb_min, nb_max = d.get("nbMin") or 0, d.get("nbMax") or 0
    if copay is None:
        cost_html = '<div class="note">이 시설유형은 1등급 수가 정보가 없어요.</div>'
    else:
        nb_txt = "정보 없음(기관 문의)" if (nb_min == 0 and nb_max == 0) else (
            fmt_won(nb_min) if nb_min == nb_max else f"{fmt_won(nb_min)} ~ {fmt_won(nb_max)}"
        )
        total_min, total_max = copay + nb_min, copay + nb_max
        total_txt = fmt_won(total_min) if total_min == total_max else f"{fmt_won(total_min)} ~ {fmt_won(total_max)}"
        nb_date = f' <span class="note">({d["nbDate"]} 등록 기준)</span>' if d.get("nbDate") else ""
        cost_html = f"""
        <div class="cost-row">
          <div class="item"><span>급여 본인부담(월, 1등급·일반 기준)</span><b>{fmt_won(copay)}</b></div>
          <div class="item"><span>비급여 추정(월)</span><b>{nb_txt}</b>{nb_date}</div>
        </div>
        <div class="total">예상 월 총비용 <b>{total_txt}</b></div>
        """

    name = html.escape(d["name"])
    addr = html.escape(d["addr"]) if d.get("addr") else None
    tel = html.escape(d["tel"]) if d.get("tel") else None

    tel_html = (
        f' · <a class="nw" href="tel:{re.sub(r"[^0-9+]", "", d["tel"])}">📞 {tel}</a>' if tel else ""
    )
    map_html = (
        f' <a class="nw" href="https://map.naver.com/p/search/{quote(d["addr"])}" target="_blank" rel="noopener">지도</a>'
        if addr else ""
    )
    addr_line = (
        f'<div class="meta">{addr}{map_html}{tel_html}</div>'
        if addr else '<div class="meta note">주소·전화번호 준비 중 — 기관명으로 검색해 확인해 주세요.</div>'
    )

    # 드물게 행정구역상 등록된 구와 실제 주소의 구가 다른 기관이 있음(예: 땅값 때문에 경기/강원 등
    # 다른 지역에 지어진 "서울시립" 시설). 데이터 오류가 아니라 실제로 그런 기관이 존재하는 것이라,
    # 숨기거나 빼지 않고 눈에 띄는 경고로만 표시한다.
    # 주소 문자열에 구 이름이 "들어있는지"만 보면 부산 중구·인천 중구·부산 강서구처럼
    # 서울과 같은 이름의 구가 있는 타 시/도 주소를 놓친다. 그래서 첫 토큰이 서울이고,
    # 구 이름이 독립된 토큰으로 있을 때만 정상으로 본다. (클라이언트 JS도 같은 규칙)
    # 서울은 구 이름까지, 다른 시도는 시도까지만 본다(시군구 개편·통합으로 주소 표기가 늦게 바뀌는 경우의 오경고 방지).
    sido = d.get("sido", "11")
    if sido == "11":
        in_region = rg.address_in_sido(d.get("addr"), sido) and d["region"] in d["addr"].split()
    else:
        in_region = rg.address_in_sido(d.get("addr"), sido)
    region_mismatch = bool(d.get("addr")) and not in_region
    mismatch_note = (
        f'<div class="warnbox" style="margin-top:8px;">⚠ 행정구역상 {rg.display_region(sido, d["region"])} 소속으로 등록되어 있지만, 실제 주소는 위와 같이 다른 지역이에요. 거리를 꼭 확인하세요.</div>'
        if region_mismatch else ""
    )

    return f"""
    <div class="card">
      <div class="card-top">
        <div class="card-name">{name}</div>
        {vac_badge}
      </div>
      <div class="meta"><span class="nw">{TYPE_LABEL.get(d["type"], d["type"])}</span> · <span class="nw">{d["region"]}</span> · <span class="nw">정원 {d["cap"]}명 / 현원 {d["now"]}명</span></div>
      {addr_line}
      {mismatch_note}
      {cost_html}
    </div>
    """


SHARED_CSS = """
:root{
  --bg:#f7f7f5; --card:#ffffff; --ink:#1f2328; --muted:#6b7280;
  --accent:#2f6f4f; --accent-soft:#e7f2ec; --border:#e5e7eb; --warn:#b45309; --warn-bg:#fff7ed;
}
*{box-sizing:border-box;}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Noto Sans KR",sans-serif;background:var(--bg);color:var(--ink);line-height:1.55;word-break:keep-all;overflow-wrap:break-word;}
.nw{white-space:nowrap;}
.wrap{max-width:760px;margin:0 auto;padding:24px 16px 80px;}
h1{font-size:20px;margin:0 0 4px;}
h2.page-h2{font-size:17px;margin:28px 0 10px;}
.sub{color:var(--muted);font-size:15px;margin:0 0 20px;}
.intro{background:var(--accent-soft);border-radius:12px;padding:16px 18px;font-size:15px;margin-bottom:20px;}
.step{background:var(--card);border:1px solid var(--border);border-radius:14px;padding:18px 20px;margin-bottom:14px;}
.step h2{font-size:16px;margin:0 0 12px;color:var(--ink);}
.qmark{display:inline-block;width:20px;height:20px;border-radius:50%;background:var(--accent);color:#fff;text-align:center;line-height:20px;font-size:12px;margin-right:8px;}
select{max-width:100%;border:1px solid var(--border);border-radius:10px;padding:10px 12px;font-size:15px;background:#fff;color:var(--ink);}
.toggle{display:flex;align-items:center;gap:8px;font-size:15px;}
.toggle input{width:18px;height:18px;}
.warnbox{background:var(--warn-bg);border:1px solid #fcd9a8;color:var(--warn);border-radius:10px;padding:12px 14px;font-size:14px;margin-top:10px;}
.result-head{display:flex;justify-content:space-between;align-items:baseline;margin:22px 0 10px;}
.result-head h2{font-size:17px;margin:0;}
.count{color:var(--muted);font-size:14px;}
.card{background:var(--card);border:1px solid var(--border);border-radius:14px;padding:16px 18px;margin-bottom:10px;}
.card-top{display:flex;justify-content:space-between;gap:10px;align-items:flex-start;}
.card-top .badge{flex-shrink:0;margin-top:1px;}
.card-name{min-width:0;overflow-wrap:anywhere;font-size:17px;font-weight:600;}
.badge{font-size:12px;padding:3px 9px;border-radius:999px;background:var(--accent-soft);color:var(--accent);white-space:nowrap;}
.badge.full{background:#f3f4f6;color:#9ca3af;}
.meta{color:var(--muted);font-size:14px;margin-top:4px;}
.meta a{color:var(--accent);text-decoration:none;font-weight:500;}
.meta a:hover{text-decoration:underline;}
.infobox{background:var(--accent-soft);border-radius:12px;padding:14px 16px;font-size:13px;color:var(--ink);margin-bottom:14px;}
.infobox p{margin:0;}
.infobox p+p{margin-top:8px;}
.gu-section{margin-top:36px;}
.gu-section .note{margin-top:0;}
.cost-row{display:flex;gap:20px;margin-top:12px;font-size:14px;flex-wrap:wrap;}
.cost-row .item b{display:block;font-size:16px;color:var(--ink);}
.cost-row .item span{color:var(--muted);font-size:13px;}
.total{margin-top:10px;padding-top:10px;border-top:1px dashed var(--border);font-size:15px;}
.total b{font-size:19px;color:var(--accent);}
details.more{margin-top:8px;font-size:13px;color:var(--muted);}
details.more summary{cursor:pointer;color:var(--accent);font-weight:500;list-style:none;padding:4px 0;}
details.more summary::-webkit-details-marker{display:none;}
details.more summary::before{content:"ⓘ ";}
details.more[open] summary{margin-bottom:4px;}
details.more p{margin:0 0 6px;}
.stats{display:grid;grid-template-columns:1fr 1fr 1.5fr;gap:8px;margin-bottom:12px;}
.stat{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:12px 4px;text-align:center;}
.stat b{display:block;font-size:20px;color:var(--accent);letter-spacing:-0.02em;}
.stat b.range{font-size:16px;white-space:nowrap;line-height:30px;}
.stat span{display:block;white-space:nowrap;font-size:12px;color:var(--muted);margin-top:2px;}
.sortbar{display:flex;align-items:center;gap:8px;}
.sortbar select{padding:6px 10px;font-size:14px;}
.empty{text-align:center;color:var(--muted);padding:40px 0;font-size:14px;}
.note{font-size:13px;color:var(--muted);margin-top:4px;}
footer{color:var(--muted);font-size:12px;margin-top:40px;padding-top:20px;border-top:1px solid var(--border);}
footer p{margin:0 0 10px;}
.footer-links{font-size:13px;margin-bottom:12px;}
.footer-links a{color:var(--ink);text-decoration:none;}
.footer-links a:hover{text-decoration:underline;}
.site-header{display:flex;justify-content:space-between;align-items:center;padding-bottom:12px;margin-bottom:20px;border-bottom:1px solid var(--border);}
.brand{font-weight:700;font-size:17px;color:var(--accent);text-decoration:none;letter-spacing:-0.02em;}
.site-header nav a{font-size:14px;color:var(--muted);text-decoration:none;margin-left:14px;}
.site-header nav a:hover{color:var(--accent);}
.datestamp{display:inline-block;font-size:12px;color:var(--accent);background:var(--accent-soft);border-radius:999px;padding:3px 10px;margin:0 0 18px;}
.doc h2{font-size:16px;margin:28px 0 8px;}
.doc p,.doc li{font-size:14px;}
.doc ul{padding-left:20px;margin:6px 0;}
.doc li{margin-bottom:4px;}
.sido-h{font-size:15px;margin:18px 0 0;}
.sido-h a{color:var(--ink);}
.gulist{display:grid;grid-template-columns:repeat(auto-fill,minmax(110px,1fr));gap:8px;margin:14px 0 6px;}
.gulist a{overflow-wrap:anywhere;display:block;text-align:center;background:#fff;border:1px solid var(--border);border-radius:10px;padding:10px 6px;font-size:13px;color:var(--ink);text-decoration:none;}
.gulist a:hover{border-color:var(--accent);color:var(--accent);}
.backlink{display:inline-block;margin:18px 0 0;font-size:13px;color:var(--accent);text-decoration:none;}
.article h2{font-size:18px;margin:32px 0 10px;}
.article p,.article li{font-size:15px;line-height:1.75;}
.article ul,.article ol{padding-left:22px;margin:8px 0;}
.article li{margin-bottom:6px;}
.byline{color:var(--muted);font-size:13px;margin:0 0 18px;}
.tbl{overflow-x:auto;margin:12px 0;}
.tbl table{border-collapse:collapse;width:100%;font-size:14px;}
.tbl th,.tbl td{border:1px solid var(--border);padding:8px 8px;text-align:left;vertical-align:top;font-size:13.5px;}
.tbl th{background:var(--accent-soft);}
.regtbl{border:1px solid var(--border);border-radius:12px;overflow:hidden;}
.regtbl table{border-collapse:separate;border-spacing:0;}
.regtbl th,.regtbl td{border:0;border-bottom:1px solid var(--border);padding:11px 10px;}
.regtbl tbody tr:last-child td{border-bottom:0;}
.regtbl td:first-child{font-weight:600;}
@media (min-width:360px){.regtbl td:first-child{white-space:nowrap;}}
.regtbl th,.regtbl td{padding:11px 8px;}
.regtbl a{color:var(--accent);text-decoration:none;}
.regtbl a::after{content:" ›";color:#9ca3af;font-weight:400;}
.regtbl tbody tr:hover{background:var(--accent-soft);}
.cta{background:var(--accent-soft);border-radius:12px;padding:16px 18px;margin:24px 0;}
.cta p{margin:0 0 10px;}
.cta a{display:inline-block;background:var(--accent);color:#fff;border-radius:999px;padding:9px 18px;font-size:15px;text-decoration:none;}
.guide-links ul{list-style:none;padding:0;margin:8px 0;}
.guide-links li{padding:10px 0;border-bottom:1px solid var(--border);font-size:15px;}
.guide-links a{color:var(--accent);font-weight:600;text-decoration:none;}
.sources{margin-top:28px;font-size:13px;}
.sources li{margin-bottom:4px;}
.ad{margin:28px 0;min-height:250px;}
.ad-label{font-size:11px;color:var(--muted);margin-bottom:4px;}
.ad:has(ins[data-ad-status="unfilled"]){display:none;}
"""

SITE_NAME = "요양비교"
# 문의 이메일. None이면 소개 페이지의 문의 안내로 연결된다.
# 예: Cloudflare Email Routing으로 contact@yoyangcompare.com을 만들어 개인 메일로 전달.
CONTACT_EMAIL = "contact@yoyangcompare.com"  # Cloudflare Email Routing → 개인 메일로 전달(개인 주소 비공개)


# 검색엔진 소유 확인용 meta 태그 값(content만). 모든 페이지 head에 들어간다. None이면 태그를 넣지 않는다.
# 구글은 Search Console "도메인" 속성(DNS TXT)으로 인증해서 태그가 필요 없다.
NAVER_SITE_VERIFICATION = "58930e369aede144277a7bf6d0d1192d07f0eadf"
GOOGLE_SITE_VERIFICATION = None

# ---- 광고(애드센스) ----------------------------------------------------------------------
# 승인 전에는 모두 None → 사이트에 광고 관련 코드·쿠키가 전혀 나가지 않는다.
# 승인 후 순서: ① ADSENSE_CLIENT(예: "ca-pub-0000000000000000")와 PRIVACY_ADS_EFFECTIVE_DATE를 채워 배포
#   (개인정보처리방침 광고 문구·meta·ads.txt가 켜짐) → ② 수동 광고 단위를 만든 뒤 ADSENSE_SLOT_GUIDE를 채움.
# 규칙은 docs/compliance/ads-and-neutrality.md. check_ad_policy.py가 배포 때마다 검사한다.
ADSENSE_CLIENT = None
ADSENSE_SLOT_GUIDE = None
PRIVACY_ADS_EFFECTIVE_DATE = None
# 광고를 허용하는 페이지 유형. 시설 목록·계산기·전화/지도 링크가 있는 페이지는 절대 넣지 않는다.
AD_PAGE_TYPES = {"guide"}


def ads_on():
    """광고 계정이 연결됐는가(meta·ads.txt·방침 문구·광고 스크립트 로드)."""
    return bool(ADSENSE_CLIENT)


def ads_slots_on():
    """실제 광고 단위를 출력하는가."""
    return bool(ADSENSE_CLIENT and ADSENSE_SLOT_GUIDE)


def ad_head(page_type):
    """광고 스크립트는 허용된 페이지 유형에만 싣는다(기관 목록 페이지엔 광고 쿠키 코드가 없게).

    이 사이트는 장기요양(건강 관련) 정보를 다루고, 구글 게시자 정책은 건강·의료 정보 기반의
    맞춤 광고를 금지한다. 그래서 비개인 맞춤 광고(맥락 기반)만 요청한다.
    requestNonPersonalizedAds 플래그는 AdSense 도움말 기준이며, 켤 때 계정 설정과 함께 다시 확인한다.
    """
    if page_type not in AD_PAGE_TYPES or not ads_on():
        return ""
    client = html.escape(ADSENSE_CLIENT, quote=True)
    return (
        "\n<script>(adsbygoogle=window.adsbygoogle||[]).requestNonPersonalizedAds=1;</script>"
        f'\n<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={client}" crossorigin="anonymous"></script>'
    )


def ad_slot(page_type):
    if page_type not in AD_PAGE_TYPES or not ads_slots_on():
        return ""
    client = html.escape(ADSENSE_CLIENT, quote=True)
    slot = html.escape(ADSENSE_SLOT_GUIDE, quote=True)
    return (
        '<aside class="ad" aria-label="광고"><div class="ad-label">광고</div>'
        f'<ins class="adsbygoogle" style="display:block" data-ad-client="{client}" data-ad-slot="{slot}" '
        'data-ad-format="auto" data-full-width-responsive="true"></ins>'
        '<script>(adsbygoogle=window.adsbygoogle||[]).push({});</script></aside>'
    )


OG_IMAGE = "og-image.png"  # assets/og-image.png를 dist 루트로 복사. 원본 HTML: assets/og-image.html


def head_meta(title, description, path, extra_head=""):
    """title/description/canonical + 오픈그래프·트위터 카드.

    카카오톡·블로그·커뮤니티 공유 시 미리보기(제목·설명·썸네일)를 위해 모든 페이지에 넣는다.
    og:url·og:image는 절대 URL이어야 해서 SITE_URL을 쓴다. path 예: "", "gu/gangnam-gu/".
    """
    t = html.escape(title, quote=True)
    d = html.escape(description, quote=True)
    url = f"{SITE_URL}/{path}"
    img = f"{SITE_URL}/{OG_IMAGE}"
    verify = ""
    if NAVER_SITE_VERIFICATION:
        verify += f'\n<meta name="naver-site-verification" content="{html.escape(NAVER_SITE_VERIFICATION, quote=True)}" />'
    if GOOGLE_SITE_VERIFICATION:
        verify += f'\n<meta name="google-site-verification" content="{html.escape(GOOGLE_SITE_VERIFICATION, quote=True)}" />'
    if ADSENSE_CLIENT:
        verify += f'\n<meta name="google-adsense-account" content="{html.escape(ADSENSE_CLIENT, quote=True)}">'
    return f"""<title>{t}</title>
<meta name="description" content="{d}">
<link rel="canonical" href="{url}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{SITE_NAME}">
<meta property="og:locale" content="ko_KR">
<meta property="og:title" content="{t}">
<meta property="og:description" content="{d}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{img}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{SITE_NAME} — {SCOPE} 요양원·주야간보호 빈자리와 월 비용 비교">
<meta name="twitter:card" content="summary_large_image">{verify}{extra_head}"""


def contact_href(root):
    return f"mailto:{CONTACT_EMAIL}" if CONTACT_EMAIL else f"{root}about/#contact"


def header_html(root):
    """root: 이 페이지에서 사이트 루트까지의 상대경로("" / "../" / "../../")."""
    return f"""
<header class="site-header">
  <a class="brand" href="{root or './'}">{SITE_NAME}</a>
  <nav><a href="{root}guide/">가이드</a><a href="{root}about/">소개</a></nav>
</header>
"""


def datestamp_html(generated_at):
    return f'<p class="datestamp">데이터 기준일 {generated_at} · 매일 새벽 자동 갱신</p>'


def footer_html(root, generated_at):
    return f"""
<footer>
  <div class="footer-links">
    <a href="{root}guide/">가이드</a> · <a href="{root}about/">사이트 소개</a> · <a href="{root}privacy/">개인정보처리방침</a> · <a href="{contact_href(root)}">문의</a>
  </div>
  <p>데이터 기준일 {generated_at} (매일 새벽 국민건강보험공단 데이터로 자동 갱신)</p>
  <p>본 저작물은 '국민건강보험공단'에서 작성하여 공공데이터포털에 개방한 '장기요양기관 검색 서비스' 데이터를 이용하였으며, 해당 데이터는 'www.data.go.kr'에서 무료로 내려받을 수 있습니다.</p>
  <p>급여비용은 2026년 1월 보건복지부고시(제2025-247호) 기준 추정치이며 실제 청구액과 다를 수 있습니다. 비급여(식재료비 등)는 기관이 공시한 최근 등록값 기준 추정 범위입니다. 정확한 금액과 입소 가능 여부는 반드시 해당 기관 또는 국민건강보험공단(1577-1000)에 다시 확인하세요.</p>
  <p>이 사이트는 어떤 장기요양기관으로부터도 소개·알선 대가나 입소 연계 수수료를 받지 않으며, 받을 계획도 없습니다. 기관 순서는 데이터 기준으로만 정하고, 광고를 싣더라도 가이드 글에만 싣고 기관 목록과는 분리합니다. 노인장기요양보험법 제35조제6항은 누구든지 영리를 목적으로 금전·물품·노무·향응, 그 밖의 이익을 제공하거나 제공할 것을 약속하는 방법으로 수급자를 장기요양기관에 소개·알선 또는 유인하는 행위와 이를 조장하는 행위를 금지하고 있습니다.</p>
  <p>© {SITE_NAME} · yoyangcompare.com</p>
</footer>
"""

CALC_JS = """
const DAILY_RATE = {
  A03: {1:93070, 2:86340, 3:81540, 4:81540, 5:81540},
  A04: {1:74590, 2:69210, 3:63800, 4:63800, 5:63800},
  B03: {1:69730, 2:64590, 3:59640, 4:58010, 5:56360},
};
const BENEFIT_CATEGORY = {A03:"시설", A04:"시설", B03:"재가"};
const COPAY_RATE = {
  "일반": {"시설":0.20, "재가":0.15},
  "40%감경": {"시설":0.12, "재가":0.09},
  "60%감경": {"시설":0.08, "재가":0.06},
  "의료급여수급권자": {"시설":0.0, "재가":0.0},
};
const TYPE_LABEL = {A03:"노인요양시설", A04:"노인요양공동생활가정", B03:"주야간보호"};

function calcMonthlyCopay(type, grade, burden, days=30){
  const daily = DAILY_RATE[type]?.[grade];
  if(daily == null) return null;
  const cat = BENEFIT_CATEGORY[type];
  const rate = COPAY_RATE[burden][cat];
  return Math.round(daily * rate) * days;
}
const fmt = n => n.toLocaleString('ko-KR') + '원';
const esc = s => (s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let DATA = [];
const SIDO_PREFIX = @SIDO_PREFIX@;

function renderCards(list, gradeEl, burdenEl, vacEl, resultsEl, countEl, gradeWarnEl, sortEl){
  const grade = gradeEl.value, burden = burdenEl.value, vacancyOnly = vacEl.checked;
  if(gradeWarnEl){
    if(['3','4','5'].includes(grade)){
      gradeWarnEl.style.display = 'block';
      gradeWarnEl.textContent = '3~5등급은 원칙적으로 재가급여만 이용 가능하며, 요양원(시설급여) 입소는 등급판정위원회의 예외 심의를 거친 경우에만 가능해요. 아래 요양원 비용은 예외 입소가 인정됐다고 가정한 참고값이에요.';
    } else {
      gradeWarnEl.style.display = 'none';
    }
  }
  let filtered = vacancyOnly ? list.filter(d => d.vac > 0) : list.slice();
  filtered = filtered.map(d => {
    const copay = calcMonthlyCopay(d.type, grade, burden);
    const totalMin = copay != null ? copay + d.nbMin : null;
    const totalMax = copay != null ? copay + d.nbMax : null;
    return {...d, copay, totalMin, totalMax};
  });
  const sortKey = sortEl ? sortEl.value : 'vac';
  // 비급여 정보가 없는 기관(0~0)은 총비용이 실제보다 싸 보이므로 비용순에서는 뒤로 보낸다.
  const costKey = d => (d.totalMin == null || (d.nbMin === 0 && d.nbMax === 0)) ? 1e15 : d.totalMin;
  const SORTERS = {
    vac:  (a,b) => (b.vac - a.vac) || (costKey(a) - costKey(b)),
    cost: (a,b) => (costKey(a) - costKey(b)) || (b.vac - a.vac),
    name: (a,b) => a.name.localeCompare(b.name, 'ko'),
  };
  filtered.sort(SORTERS[sortKey] || SORTERS.vac);
  countEl.textContent = `${filtered.length}곳`;
  resultsEl.innerHTML = '';
  if(filtered.length === 0){
    resultsEl.innerHTML = '<div class="empty">조건에 맞는 시설이 없어요. 빈자리 조건을 해제해 보세요.</div>';
    return;
  }
  for(const d of filtered){
    const card = document.createElement('div');
    card.className = 'card';
    const vacBadge = d.vac > 0 ? `<span class="badge">빈자리 ${d.vac}명</span>` : `<span class="badge full">빈자리 없음</span>`;
    let costHtml = '';
    if(d.copay == null){
      costHtml = `<div class="note">이 등급은 해당 시설유형에서 수가 정보가 없어요.</div>`;
    } else {
      const nb = d.nbMin === 0 && d.nbMax === 0 ? '정보 없음(기관 문의)' : (d.nbMin === d.nbMax ? fmt(d.nbMin) : `${fmt(d.nbMin)} ~ ${fmt(d.nbMax)}`);
      const nbDateNote = d.nbDate ? ` <span class="note">(${d.nbDate} 등록 기준)</span>` : '';
      const total = d.totalMin === d.totalMax ? fmt(d.totalMin) : `${fmt(d.totalMin)} ~ ${fmt(d.totalMax)}`;
      costHtml = `
        <div class="cost-row">
          <div class="item"><span>급여 본인부담(월)</span><b>${fmt(d.copay)}</b></div>
          <div class="item"><span>비급여 추정(월)</span><b>${nb}</b>${nbDateNote}</div>
        </div>
        <div class="total">예상 월 총비용 <b>${total}</b></div>
      `;
    }
    const telHtml = d.tel ? ` · <a class="nw" href="tel:${esc(d.tel.replace(/[^0-9+]/g, ''))}">📞 ${esc(d.tel)}</a>` : '';
    const mapHtml = d.addr ? ` <a class="nw" href="https://map.naver.com/p/search/${encodeURIComponent(d.addr)}" target="_blank" rel="noopener">지도</a>` : '';
    const addrLine = d.addr ? `<div class="meta">${esc(d.addr)}${mapHtml}${telHtml}</div>` : `<div class="meta note">주소·전화번호 준비 중 — 기관명으로 검색해 확인해 주세요.</div>`;
    const addrTokens = d.addr ? d.addr.trim().split(/\\s+/) : [];
    const sidoOk = addrTokens.length && (SIDO_PREFIX[d.sido || '11'] || []).some(p => addrTokens[0].startsWith(p));
    const regionOk = (d.sido || '11') !== '11' || addrTokens.includes(d.region);
    const mismatchNote = (addrTokens.length && !(sidoOk && regionOk))
      ? `<div class="warnbox" style="margin-top:8px;">⚠ 행정구역상 ${esc(d.sidoShort ? d.sidoShort + ' ' : '')}${esc(d.region)} 소속으로 등록되어 있지만, 실제 주소는 위와 같이 다른 지역이에요. 거리를 꼭 확인하세요.</div>`
      : '';
    card.innerHTML = `
      <div class="card-top">
        <div class="card-name">${esc(d.name)}</div>
        ${vacBadge}
      </div>
      <div class="meta"><span class="nw">${TYPE_LABEL[d.type] || d.type}</span> · <span class="nw">${esc(d.region)}</span> · <span class="nw">정원 ${d.cap}명 / 현원 ${d.now}명</span></div>
      ${addrLine}
      ${mismatchNote}
      ${costHtml}
    `;
    resultsEl.appendChild(card);
  }
}
"""


CALC_JS = CALC_JS.replace("@SIDO_PREFIX@", json.dumps({c: list(v["prefixes"]) for c, v in rg.SIDO.items()}, ensure_ascii=False))


def regions_in(data, sido):
    """그 시도 데이터에 실제로 있는 시군구(코드표 순서)."""
    have = {d["region"] for d in data if d.get("sido", "11") == sido}
    return [r for r in rg.distinct_regions(sido) if r in have]


def render_home(data, generated_at):
    sidos = [c for c in rg.enabled_codes() if any(d.get("sido", "11") == c for d in data)]
    region_map = {c: regions_in(data, c) for c in sidos}
    n_regions = sum(len(v) for v in region_map.values())
    sido_options = "".join(f'<option value="{c}">{rg.SIDO[c]["name"]}</option>' for c in sidos)
    link_groups = []
    for c in sidos:
        links = "\n".join(f'<a href="{rg.region_path(c, r)}">{r}</a>' for r in region_map[c])
        link_groups.append(
            f'<h3 class="sido-h"><a href="{rg.sido_path(c)}">{rg.SIDO[c]["name"]} 전체 보기</a></h3>\n<div class="gulist">\n{links}\n</div>'
        )
    gu_links = "\n".join(link_groups)
    region_json = json.dumps(region_map, ensure_ascii=False)

    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
{head_meta(f"{SCOPE} 요양원·주야간보호 비교 — 빈자리·예상 비용 한눈에",
           f"{SCOPE} {n_regions}개 시·군·구 노인요양시설·주야간보호센터의 빈자리(매일 업데이트)와 등급·본인부담 유형별 예상 월 비용을 공공데이터 기반으로 바로 계산해 드려요.",
           "")}
<style>{SHARED_CSS}</style>
</head>
<body>
<div class="wrap">
  {header_html("")}
  <h1>{SCOPE} 요양원·주야간보호 비교</h1>
  <p class="sub">공공데이터포털(국민건강보험공단) 장기요양기관 데이터 기반. 빈자리·예상 비용을 조건별로 바로 계산해 드려요.</p>
  {datestamp_html(generated_at)}

  <div id="mainFlow">
    <div class="step">
      <h2><span class="qmark">1</span>어느 지역에서 찾으세요?</h2>
      <div style="display:flex;gap:10px;flex-wrap:wrap;">
        <select id="sidoSelect" aria-label="시·도">{sido_options}</select>
        <select id="regionSelect" aria-label="시·군·구"></select>
      </div>
    </div>

    <div class="step">
      <h2><span class="qmark">2</span>장기요양등급과 본인부담 유형을 알려주세요</h2>
      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px;">
        <select id="gradeSelect">
          <option value="1">1등급</option>
          <option value="2">2등급</option>
          <option value="3">3등급</option>
          <option value="4">4등급</option>
          <option value="5">5등급</option>
        </select>
        <select id="burdenSelect">
          <option value="일반">일반대상자</option>
          <option value="40%감경">40% 감경대상자</option>
          <option value="60%감경">60% 감경대상자</option>
          <option value="의료급여수급권자">면제 대상 수급자</option>
        </select>
      </div>
      <div class="note">모르면 일단 "1등급·일반대상자"로 보시고, 나중에 공단(1577-1000)에 확인해 보세요.</div>
      <details class="more"><summary>비용 계산 기준 보기</summary>
        <p>급여비용은 보건복지부고시(2025-247호, 2026.1.1 시행) 기준 "표준 배치비율·대표 이용시간" 가정값이에요.</p>
        <p>요양보호사 배치비율이 기준 미달인 시설은 노인요양시설 기준 1일 최대 4,550원(월 약 13.7만원) 더 낮을 수 있고, 주야간보호는 실제 이용시간(3~13시간+)에 따라 수가가 달라요. 정확한 금액은 반드시 기관에 다시 확인하세요.</p>
      <p><b>본인부담금 면제</b>는 의료급여법 제3조제1항제1호에 따른 수급자가 대상이에요. 같은 항 제2호~제9호 수급권자와 소득·재산 요건 등에 해당하는 분은 최대 60% 범위에서 감경받을 수 있어요(위에서 40%·60% 감경 중 고르세요). 해당 여부는 반드시 공단(1577-1000)에 확인하세요.</p>
</details>
      <div id="gradeWarn" class="warnbox" style="display:none"></div>
    </div>

    <div class="step">
      <h2><span class="qmark">3</span>지금 빈자리가 있는 곳만 볼까요?</h2>
      <label class="toggle"><input type="checkbox" id="vacancyOnly" checked> 빈자리 있는 곳만 보기</label>
      <div class="note">빈자리 수치는 공단에 등록된 정원·현원 기준이라 실제 입소 가능 여부는 시설에 다시 확인하는 게 안전해요.</div>
    </div>

    <div class="infobox">
      <p><b>치매·와상 등 상태별 수용 여부</b>는 공공데이터로 구분할 수 없어요. 특정 상태를 받아주는지는 시설에 직접 전화로 확인해 주세요(카드의 📞 번호를 누르면 바로 연결돼요).</p>
      <p><b>매일 의료적 처치(콧줄·흡인·욕창 관리 등)</b>가 필요하면 의사·간호인력이 상주하는 <b>요양병원</b>이 더 맞을 수 있어요. 요양병원은 이 사이트에서 아직 다루지 않으니 공단(1577-1000)이나 담당 의료진과 상의해 보세요.</p>
    </div>

    <div class="result-head">
      <h2>조건에 맞는 시설</h2>
      <label class="sortbar"><span class="count" id="resultCount"></span>
        <select id="sortSelect" aria-label="정렬">
          <option value="vac">빈자리 많은 순</option>
          <option value="cost">예상 비용 낮은 순</option>
          <option value="name">이름순</option>
        </select></label>
    </div>
    <div id="results"></div>
  </div>

  <section class="gu-section">
    <h2 class="page-h2">지역별 상세 페이지</h2>
    <p class="note">시·군·구마다 기관 수·빈자리·비용 범위를 정리한 페이지예요.</p>
    {gu_links}
  </section>

  {guide_links_html("")}

  {footer_html("", generated_at)}
</div>

<script>
{CALC_JS}

const REGIONS = {region_json};
const sidoEl = document.getElementById('sidoSelect');
const sel = document.getElementById('regionSelect');
const gradeEl = document.getElementById('gradeSelect');
const burdenEl = document.getElementById('burdenSelect');
const vacEl = document.getElementById('vacancyOnly');
const resultsEl = document.getElementById('results');
const countEl = document.getElementById('resultCount');
const gradeWarnEl = document.getElementById('gradeWarn');
const sortEl = document.getElementById('sortSelect');
const loaded = {{}};

function fillRegions(){{
  sel.innerHTML = (REGIONS[sidoEl.value] || []).map(r => `<option value="${{esc(r)}}">${{esc(r)}}</option>`).join('');
}}
function doRender(){{
  const list = DATA.filter(d => d.region === sel.value);
  renderCards(list, gradeEl, burdenEl, vacEl, resultsEl, countEl, gradeWarnEl, sortEl);
}}
// 시도별 데이터는 처음 고를 때 한 번만 내려받는다(경기처럼 큰 시도를 안 쓰는 방문자는 받지 않음).
function loadSido(code){{
  if(loaded[code]) return Promise.resolve(loaded[code]);
  return fetch('data/' + code + '.json').then(r => r.json()).then(d => (loaded[code] = d));
}}
function onSido(){{
  fillRegions();
  resultsEl.innerHTML = '<div class="empty">불러오는 중…</div>';
  loadSido(sidoEl.value).then(d => {{ DATA = d; doRender(); }}).catch(() => {{
    resultsEl.innerHTML = '<div class="empty">데이터를 불러오지 못했어요.</div>';
  }});
}}
sidoEl.addEventListener('change', onSido);
[sel, gradeEl, burdenEl, vacEl, sortEl].forEach(el => el.addEventListener('change', doRender));
onSido();
</script>
</body>
</html>
"""
    return html


def render_district(sido, region, items, generated_at):
    stats = district_stats(items)
    path = rg.region_path(sido, region)
    label = rg.display_region(sido, region)
    sido_name = rg.SIDO[sido]["name"]
    alias = rg.alias_of(sido, region)
    city = rg.city_of(sido, region)
    title_label = f"{label}({alias})" if alias else label
    alias_note = f" {region}은 흔히 '{alias}'로 불리는 지역이에요." if alias else ""
    city_back = (f'<a class="backlink" href="../../{rg.region_path(sido, city)}">← {city} 전체 보기</a>\n  ' if city else "")

    type_desc = ", ".join(f"{TYPE_LABEL[t]} {c}곳" for t, c in sorted(stats["by_type"].items()))
    cost_line = (
        f'1등급·일반대상자 기준 예상 월 총비용은 약 {fmt_won(stats["cost_min"])} ~ {fmt_won(stats["cost_max"])} 사이로 나타나요(시설·등급에 따라 차이 있음).'
        if stats["cost_min"] is not None else "비용 추정에 필요한 데이터가 아직 부족해요."
    )

    cost_tile = (
        f'<b class="range">{fmt_manwon(stats["cost_min"])}~{fmt_manwon(stats["cost_max"])}</b><span>월 예상 비용</span>'
        if stats["cost_min"] is not None else '<b>-</b><span>월 예상 비용</span>'
    )
    # 숫자 카드는 한눈에 보기용, 아래 문장은 같은 실제 통계를 문장으로 풀어쓴 것(구마다 다른 내용 → SEO).
    intro = f"""
    <div class="stats">
      <div class="stat"><b>{stats['n']}곳</b><span>등록 기관</span></div>
      <div class="stat"><b>{stats['with_vac']}곳</b><span>빈자리 있음</span></div>
      <div class="stat">{cost_tile}</div>
    </div>
    <div class="intro">
      {label}에는 현재 공공데이터포털(국민건강보험공단)에 등록된 노인요양시설·주야간보호기관이
      <b>{stats['n']}곳</b> 있고({type_desc}), 이 중 <b>{stats['with_vac']}곳</b>에 지금 빈자리가 있어요.
      {cost_line}{alias_note}
    </div>
    """

    cards_html = "\n".join(render_facility_card(d) for d in sorted(items, key=lambda d: (-d.get("vac", 0), d["name"])))

    data_json = json.dumps(items, ensure_ascii=False)

    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
{head_meta(f"{title_label} 요양원·주야간보호 비교 — 빈자리 {stats['with_vac']}곳, 예상 비용 바로 계산",
           f"{title_label} 노인요양시설·주야간보호센터 {stats['n']}곳의 빈자리(매일 업데이트)와 등급·본인부담 유형별 예상 월 비용. 공공데이터 기반, 소개 수수료 없음.",
           path)}
<style>{SHARED_CSS}</style>
</head>
<body>
<div class="wrap">
  {header_html("../../")}
  <h1>{label} 요양원·주야간보호 비교</h1>
  <p class="sub">공공데이터포털(국민건강보험공단) 장기요양기관 데이터 기반. 등급·본인부담 유형을 바꾸면 예상 비용이 바로 다시 계산돼요.</p>
  {datestamp_html(generated_at)}
  {intro}

  <div class="step">
    <h2><span class="qmark">1</span>장기요양등급과 본인부담 유형을 알려주세요</h2>
    <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px;">
      <select id="gradeSelect">
        <option value="1">1등급</option>
        <option value="2">2등급</option>
        <option value="3">3등급</option>
        <option value="4">4등급</option>
        <option value="5">5등급</option>
      </select>
      <select id="burdenSelect">
        <option value="일반">일반대상자</option>
        <option value="40%감경">40% 감경대상자</option>
        <option value="60%감경">60% 감경대상자</option>
        <option value="의료급여수급권자">면제 대상 수급자</option>
      </select>
    </div>
    <details class="more"><summary>비용 계산 기준 보기</summary>
      <p>급여비용은 보건복지부고시(2025-247호, 2026.1.1 시행) 기준 "표준 배치비율·대표 이용시간" 가정값이에요. 요양보호사 배치비율이 기준 미달인 시설은 더 낮을 수 있고, 주야간보호는 실제 이용시간에 따라 수가가 달라요. 정확한 금액은 반드시 기관에 다시 확인하세요.</p>
    <p><b>본인부담금 면제</b>는 의료급여법 제3조제1항제1호에 따른 수급자가 대상이에요. 같은 항 제2호~제9호 수급권자와 소득·재산 요건 등에 해당하는 분은 최대 60% 범위에서 감경받을 수 있어요(위에서 40%·60% 감경 중 고르세요). 해당 여부는 반드시 공단(1577-1000)에 확인하세요.</p>
</details>
    <div id="gradeWarn" class="warnbox" style="display:none"></div>
  </div>

  <div class="step">
    <h2><span class="qmark">2</span>지금 빈자리가 있는 곳만 볼까요?</h2>
    <label class="toggle"><input type="checkbox" id="vacancyOnly"> 빈자리 있는 곳만 보기</label>
  </div>

  <div class="result-head">
    <h2>{label} 기관 목록</h2>
    <label class="sortbar"><span class="count" id="resultCount">{stats['n']}곳</span>
        <select id="sortSelect" aria-label="정렬">
          <option value="vac">빈자리 많은 순</option>
          <option value="cost">예상 비용 낮은 순</option>
          <option value="name">이름순</option>
        </select></label>
  </div>

  <div id="results">{cards_html}</div>

  {guide_links_html("../../")}

  {city_back}<a class="backlink" href="../../{rg.sido_path(sido)}">← {sido_name}의 다른 지역 보기</a>
  <a class="backlink" href="../../">← 전체 비교로 돌아가기</a>

  {footer_html("../../", generated_at)}
</div>

<script>
{CALC_JS}
DATA = {data_json};

const gradeEl = document.getElementById('gradeSelect');
const burdenEl = document.getElementById('burdenSelect');
const vacEl = document.getElementById('vacancyOnly');
const resultsEl = document.getElementById('results');
const countEl = document.getElementById('resultCount');
const gradeWarnEl = document.getElementById('gradeWarn');
const sortEl = document.getElementById('sortSelect');

function doRender(){{
  renderCards(DATA, gradeEl, burdenEl, vacEl, resultsEl, countEl, gradeWarnEl, sortEl);
}}
[gradeEl, burdenEl, vacEl, sortEl].forEach(el => el.addEventListener('change', doRender));
doRender();
</script>
</body>
</html>
"""
    return html, data_json


def _region_rows(sido, items, regions, up):
    """시군구별 집계 표의 행(시도 페이지·시 단위 페이지 공용). up은 그 페이지에서 사이트 루트까지의 상대경로."""
    rows = []
    for r in regions:
        st = district_stats([d for d in items if d["region"] == r])
        cost = f'{fmt_manwon(st["cost_min"])}~{fmt_manwon(st["cost_max"])}' if st["cost_min"] is not None else "-"
        rows.append(
            f'<tr><td><a href="{up}{rg.region_path(sido, r)}">{r}</a></td><td>{st["n"]}곳</td>'
            f'<td>{st["with_vac"]}곳</td><td><span class="nw">{cost}</span></td></tr>'
        )
    return rows


def render_city(sido, city, data, generated_at):
    """시 단위 안내 페이지(예: 용인시 → 처인·기흥·수지구). 구별 실제 집계 표만 두고 기관 카드는 구 페이지에 맡겨
    같은 내용이 중복되지 않게 한다. 검색어 "용인 요양원"처럼 시 이름으로 오는 사람을 구 페이지로 안내한다."""
    regs = [r for r in rg.city_groups(sido)[city] if any(d["region"] == r for d in data if d.get("sido", "11") == sido)]
    items = [d for d in data if d.get("sido", "11") == sido and d["region"] in regs]
    stats = district_stats(items)
    short = rg.SIDO[sido]["short"]
    rows = _region_rows(sido, items, regs, "../../")
    names = "·".join(r.split()[1] for r in regs)
    type_desc = ", ".join(f"{TYPE_LABEL[t]} {c}곳" for t, c in sorted(stats["by_type"].items()))
    cost_line = (
        f'1등급·일반대상자 기준 예상 월 총비용은 구에 따라 약 {fmt_won(stats["cost_min"])} ~ {fmt_won(stats["cost_max"])} 사이로 나타나요.'
        if stats["cost_min"] is not None else ""
    )
    title = f"{short} {city} 요양원·주야간보호 비교 — {len(regs)}개 구, 빈자리 {stats['with_vac']}곳"
    desc = f"{short} {city}({names}) 노인요양시설·주야간보호센터 {stats['n']}곳의 빈자리(매일 업데이트)와 예상 월 비용을 구별로 비교해요. 공공데이터 기반, 소개 수수료 없음."
    path = rg.region_path(sido, city)
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
{head_meta(title, desc, path)}
<style>{SHARED_CSS}</style>
</head>
<body>
<div class="wrap">
  {header_html("../../")}
  <h1>{short} {city} 요양원·주야간보호 비교</h1>
  <p class="sub">{city}는 {names}로 나뉘어 있어서 구별로 기관 수, 빈자리, 예상 월 비용 범위를 정리했어요. 구를 눌러 기관 목록과 비용 계산기를 보세요.</p>
  {datestamp_html(generated_at)}
  <div class="stats">
    <div class="stat"><b>{stats['n']}곳</b><span>등록 기관</span></div>
    <div class="stat"><b>{stats['with_vac']}곳</b><span>빈자리 있음</span></div>
    <div class="stat"><b>{len(regs)}곳</b><span>구</span></div>
  </div>
  <div class="intro">
    {city}에는 현재 공공데이터포털(국민건강보험공단)에 등록된 노인요양시설·주야간보호기관이 <b>{stats['n']}곳</b> 있고({type_desc}),
    이 중 <b>{stats['with_vac']}곳</b>에 지금 빈자리가 있어요. {cost_line}
  </div>
  <div class="tbl regtbl"><table>
    <thead><tr><th>구</th><th>기관</th><th>빈자리 있는 곳</th><th>월 예상 비용(1등급·일반)</th></tr></thead>
    <tbody>{"".join(rows)}</tbody>
  </table></div>
  {guide_links_html("../../")}
  <a class="backlink" href="../../{rg.sido_path(sido)}">← {rg.SIDO[sido]['name']}의 다른 지역 보기</a>
  <a class="backlink" href="../../">← 전체 비교로 돌아가기</a>
  {footer_html("../../", generated_at)}
</div>
</body>
</html>
"""


def render_sido(sido, data, generated_at):
    """시도 페이지: 시군구별 실제 집계 표(시군구 페이지로 가는 길목). 시도마다 숫자가 다르다."""
    items = [d for d in data if d.get("sido", "11") == sido]
    name = rg.SIDO[sido]["name"]
    short = rg.SIDO[sido]["short"]
    stats = district_stats(items)
    rows = _region_rows(sido, items, regions_in(data, sido), "../")
    city_links = "".join(
        f'<a href="../{rg.region_path(sido, c)}">{c}</a>' for c in rg.city_groups(sido) if any(d["region"] in rs for d in items for rs in [rg.city_groups(sido)[c]])
    )
    city_block = (f'<div class="step"><h2>시 단위로 보기</h2><div class="gulist">{city_links}</div></div>' if city_links else "")
    type_desc = ", ".join(f"{TYPE_LABEL[t]} {c}곳" for t, c in sorted(stats["by_type"].items()))
    n_regions = len(rows)
    title = f"{short} 요양원·주야간보호 비교 — {n_regions}개 시·군·구, 빈자리 {stats['with_vac']}곳"
    desc = f"{name} {n_regions}개 시·군·구 노인요양시설·주야간보호센터 {stats['n']}곳의 빈자리(매일 업데이트)와 예상 월 비용을 지역별로 비교해요. 공공데이터 기반, 소개 수수료 없음."
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
{head_meta(title, desc, rg.sido_path(sido))}
<style>{SHARED_CSS}</style>
</head>
<body>
<div class="wrap">
  {header_html("../")}
  <h1>{short} 요양원·주야간보호 비교</h1>
  <p class="sub">{name}의 시·군·구별 기관 수, 빈자리, 예상 월 비용 범위예요. 지역을 눌러 기관 목록과 비용 계산기를 보세요.</p>
  {datestamp_html(generated_at)}
  <div class="stats">
    <div class="stat"><b>{stats['n']}곳</b><span>등록 기관</span></div>
    <div class="stat"><b>{stats['with_vac']}곳</b><span>빈자리 있음</span></div>
    <div class="stat"><b>{n_regions}곳</b><span>시·군·구</span></div>
  </div>
  <div class="intro">
    {name}에는 현재 공공데이터포털(국민건강보험공단)에 등록된 노인요양시설·주야간보호기관이 <b>{stats['n']}곳</b> 있고({type_desc}),
    이 중 <b>{stats['with_vac']}곳</b>에 지금 빈자리가 있어요. 지역마다 기관 수와 비용 범위가 달라서 아래 표에 정리했어요.
  </div>
  <div class="tbl regtbl"><table>
    <thead><tr><th>지역</th><th>기관</th><th>빈자리 있는 곳</th><th>월 예상 비용(1등급·일반)</th></tr></thead>
    <tbody>{"".join(rows)}</tbody>
  </table></div>
  {city_block}
  {guide_links_html("../")}
  <a class="backlink" href="../">← 전체 비교로 돌아가기</a>
  {footer_html("../", generated_at)}
</div>
</body>
</html>
"""


def _tx(text, root):
    return text.replace("@ROOT@", root)


def render_block(b, root):
    kind = b[0]
    if kind == "p":
        return f"<p>{_tx(b[1], root)}</p>"
    if kind in ("ul", "ol"):
        return f"<{kind}>" + "".join(f"<li>{_tx(x, root)}</li>" for x in b[1]) + f"</{kind}>"
    if kind == "table":
        head = "".join(f"<th>{c}</th>" for c in b[1])
        rows = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in b[2])
        return f'<div class="tbl"><table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>'
    if kind == "note":
        return f'<div class="infobox"><p>{_tx(b[1], root)}</p></div>'
    if kind == "cta":
        return f'<div class="cta"><p>{_tx(b[1], root)}</p><a href="{_tx(b[2], root)}">{b[3]}</a></div>'
    raise ValueError(f"알 수 없는 블록: {kind}")


def guide_label(g):
    return g["title"].split(" — ")[0]


def guide_links_html(root, heading="처음이라면 이 글부터 읽어 보세요"):
    items = "".join(
        f'<li><a href="{root}guide/{g["slug"]}/">{guide_label(g)}</a><span class="note"> — {g["short"]}</span></li>'
        for g in GUIDES
    )
    return f'<section class="guide-links"><h2 class="page-h2">{heading}</h2><ul>{items}</ul></section>'


def render_guide(g, generated_at):
    root = "../../"
    by_slug = {x["slug"]: x for x in GUIDES}
    parts = []
    for i, sec in enumerate(g["sections"]):
        parts.append(f'<h2>{sec["h"]}</h2>')
        parts.extend(render_block(b, root) for b in sec["blocks"])
        # 광고는 본문 중간(세 번째 섹션 뒤) 한 곳에만. 버튼(CTA)이 있는 섹션 바로 옆에는 두지 않는다.
        if i == 2 and not any(b[0] == "cta" for b in sec["blocks"]):
            parts.append(ad_slot("guide"))
    sources = "".join(
        f'<li><a href="{url}" target="_blank" rel="noopener">{label}</a></li>' for label, url in g["sources"]
    )
    related = "".join(
        f'<li><a href="../{r}/">{guide_label(by_slug[r])}</a></li>' for r in g["related"]
    )
    ld = json.dumps({
        "@context": "https://schema.org", "@type": "Article", "headline": g["title"],
        "description": g["description"], "inLanguage": "ko",
        "datePublished": GUIDES_UPDATED, "dateModified": GUIDES_UPDATED,
        "mainEntityOfPage": f"{SITE_URL}/guide/{g['slug']}/",
        "author": {"@type": "Organization", "name": SITE_NAME},
        "publisher": {"@type": "Organization", "name": SITE_NAME},
    }, ensure_ascii=False)
    extra = f'\n<script type="application/ld+json">{ld}</script>' + ad_head("guide")
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
{head_meta(f"{g['title']} — {SITE_NAME}", g["description"], f"guide/{g['slug']}/", extra_head=extra)}
<style>{SHARED_CSS}</style>
</head>
<body>
<div class="wrap">
  {header_html(root)}
  <h1>{g["title"]}</h1>
  <p class="byline">최종 확인 {GUIDES_UPDATED} · 국민건강보험공단·보건복지부 안내 기준</p>
  <article class="article">
  {"".join(parts)}
  </article>
  <p class="note">{GUIDE_DISCLAIMER}</p>
  <div class="sources"><b>참고한 자료</b><ul>{sources}</ul></div>
  <section class="guide-links"><h2 class="page-h2">함께 읽으면 좋은 글</h2><ul>{related}</ul></section>
  {footer_html(root, generated_at)}
</div>
</body>
</html>
"""


def guide_index_body():
    items = "".join(
        f'<li><a href="{g["slug"]}/">{guide_label(g)}</a><br><span class="note">{g["short"]}</span></li>' for g in GUIDES
    )
    return f"""
  <p>장기요양등급 신청부터 시설 선택, 비용 계산까지 처음 알아보시는 분들을 위한 안내예요. 국민건강보험공단과 보건복지부 안내를 근거로 정리했어요.</p>
  <div class="guide-links"><ul>{items}</ul></div>
  <p class="note">{GUIDE_DISCLAIMER}</p>
"""


def render_doc_page(path, title, description, body, generated_at):
    """소개·개인정보처리방침 같은 단순 문서 페이지. path 예: "about/"."""
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
{head_meta(f"{title} — {SITE_NAME}", description, path)}
<style>{SHARED_CSS}</style>
</head>
<body>
<div class="wrap">
  {header_html("../")}
  <h1>{title}</h1>
  <div class="doc">
  {body}
  </div>
  {footer_html("../", generated_at)}
</div>
</body>
</html>
"""


def about_body():
    if ads_on():
        ads_line = "이 사이트는 운영비를 마련하기 위해 <b>가이드 글</b>에 광고(Google AdSense)를 게재해요. 광고는 아래 원칙을 지켜요."
    else:
        ads_line = "지금은 이 사이트에 광고가 없어요. 앞으로 광고를 싣게 되더라도 아래 원칙을 지킬게요."
    contact = (
        f'<a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>로 보내 주세요.'
        if CONTACT_EMAIL else "문의 메일 주소를 준비하고 있어요. 곧 이곳에 안내할게요."
    )
    return f"""
  <p>{SITE_NAME}는 {SCOPE}의 노인요양시설(요양원)·노인요양공동생활가정·주야간보호센터를 한곳에서 비교할 수 있게 만든 사이트예요. 부모님 모실 곳을 찾을 때 "지금 자리가 있는지", "한 달에 얼마나 드는지"를 기관마다 전화로 묻지 않아도 먼저 가늠해 볼 수 있도록 하는 게 목표예요.</p>

  <h2>데이터는 어디서 오나요?</h2>
  <p>국민건강보험공단이 공공데이터포털(data.go.kr)에 공개한 <b>장기요양기관 검색 서비스</b> 데이터를 사용해요. 기관 목록, 정원·현원, 주소·전화번호, 기관이 공시한 비급여 비용을 <b>매일 새벽 자동으로 다시 받아와</b> 사이트에 반영해요.</p>

  <h2>비용은 어떻게 계산하나요?</h2>
  <ul>
    <li><b>급여 본인부담</b>: 보건복지부 고시(제2025-247호, 2026.1.1 시행)의 1일 수가 × 본인부담률(일반 20%·15%, 감경 대상은 더 낮음) × 30일로 계산한 추정치예요. 표준 인력 배치·대표 이용시간을 가정했어요.</li>
    <li><b>비급여</b>: 식재료비·상급침실료 등 기관이 공단에 등록한 최근 비용을 월 단위로 환산한 범위예요.</li>
    <li><b>예상 월 총비용</b> = 급여 본인부담 + 비급여 범위.</li>
  </ul>

  <h2>알아 두실 한계</h2>
  <ul>
    <li><b>빈자리</b>는 공단에 등록된 정원과 현원의 차이예요. 기관이 입소·퇴소를 입력하는 시점에 따라 실제와 며칠 차이가 날 수 있어요.</li>
    <li><b>치매·와상·콧줄 등 상태별 수용 여부</b>는 공공데이터에 없어요. 반드시 기관에 직접 확인해 주세요.</li>
    <li>일부 기관은 행정상 등록된 지역과 실제 위치가 달라요(예: 서울시립 시설이 경기·강원에 있는 경우). 이런 곳은 카드에 경고로 표시해요.</li>
    <li>실제 청구액은 기관·이용시간·추가 서비스에 따라 달라요. 정확한 금액은 기관이나 국민건강보험공단(1577-1000)에 확인해 주세요.</li>
  </ul>

  <h2>광고와 소개 수수료, 이렇게 지켜요</h2>
  <p>{ads_line}</p>
  <ul>
    <li>어떤 장기요양기관으로부터도 <b>소개·알선 대가, 입소 연계 수수료, 유료 노출 대가</b>를 받지 않아요. 기관과 직접 광고 계약도 하지 않아요. 노인장기요양보험법 제35조제6항은 누구든지 영리를 목적으로 금전·물품·노무·향응, 그 밖의 이익을 제공하거나 제공할 것을 약속하는 방법으로 수급자를 장기요양기관에 소개·알선 또는 유인하는 행위와 이를 조장하는 행위를 금지하고 있어요.</li>
    <li>기관 순서는 빈자리·예상 비용·이름 같은 <b>데이터 기준으로만</b> 정해요.</li>
    <li>광고는 <b>가이드 글에만</b> 싣고, 기관 목록·비용 계산기·전화/지도 버튼 근처에는 두지 않아요. 광고에는 <b>"광고"</b> 표시를 붙여요.</li>
    <li>장기요양처럼 건강과 관련된 정보를 다루는 사이트라서, 이용자의 관심사나 과거 행동을 바탕으로 한 <b>맞춤 광고는 쓰지 않아요</b>.</li>
    <li>광고를 누르는 것은 특정 기관을 추천하거나 입소를 연결하는 것이 아니에요. 광고 내용은 광고주의 책임이에요.</li>
  </ul>

  <h2 id="contact">문의</h2>
  <p>데이터 오류 제보나 제안은 {contact}</p>
"""


def privacy_body(effective_date):
    if ads_on():
        cookie_section = """
  <h2>3. 쿠키와 광고</h2>
  <p>사이트는 <b>가이드 글 페이지</b>에 Google LLC의 광고 서비스(Google AdSense)로 광고를 게재합니다. 광고를 게재하고 노출 빈도와 성과를 집계하기 위해 Google과 광고 파트너가 쿠키 등을 사용할 수 있습니다. 기관 목록과 비용 계산기 등 다른 페이지에는 광고를 게재하지 않습니다.</p>
  <p>이 사이트는 장기요양 등 건강과 관련된 정보를 다루므로, 이용자의 관심사나 과거 행동을 바탕으로 한 <b>맞춤 광고를 사용하지 않고</b> 페이지 내용 등 맥락 정보를 활용하는 비개인 맞춤 광고만 요청합니다. 다만 비개인 맞춤 광고도 노출 빈도 제한과 집계 보고를 위해 쿠키를 사용할 수 있습니다.</p>
  <p>Google이 광고 서비스를 이용하는 사이트의 정보를 사용하는 방식은 <a href="https://policies.google.com/technologies/partner-sites" target="_blank" rel="noopener">Google 정책 안내</a>에서 확인할 수 있습니다. 쿠키는 브라우저 설정에서 차단하거나 삭제할 수 있으며, 차단하면 일부 광고 표시가 제한될 수 있습니다.</p>
  <p>광고는 "광고" 표시로 구분하며, 광고 내용은 광고주의 책임입니다. 광고주는 이 사이트의 기관 순서와 표시에 영향을 주지 않습니다.</p>
"""
    else:
        cookie_section = """
  <h2>3. 쿠키</h2>
  <p>현재 사이트는 쿠키를 사용하지 않습니다. 향후 방문 통계 도구나 광고(예: Google AdSense)를 도입하는 경우, 사용 목적과 거부 방법을 이 방침에 먼저 반영하고 안내하겠습니다.</p>
"""
    contact = (
        f'<a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>'
        if CONTACT_EMAIL else '<a href="../about/#contact">사이트 소개의 문의 안내</a>'
    )
    return f"""
  <p>{SITE_NAME}(yoyangcompare.com, 이하 "사이트")는 이용자의 개인정보를 소중히 여기며, 「개인정보 보호법」 등 관련 법령을 준수합니다.</p>

  <h2>1. 수집하는 개인정보</h2>
  <p>사이트는 회원가입·로그인·문의 양식이 없으며, 이용자의 이름·연락처 등 개인정보를 직접 수집하거나 저장하지 않습니다. 등급·본인부담 유형 선택 등 화면에서 입력하신 값은 이용자의 브라우저 안에서만 계산에 쓰이고 서버로 전송되지 않습니다.</p>

  <h2>2. 자동으로 생성되는 정보</h2>
  <p>사이트는 GitHub Pages(GitHub, Inc.)에서 호스팅되고 도메인 연결에는 Cloudflare, Inc.의 DNS를 사용합니다. 이 서비스 제공자들은 보안·서비스 운영을 위해 접속 IP 주소, 접속 일시, 브라우저 정보 등의 접속 기록을 자체 정책에 따라 처리할 수 있습니다. 사이트 운영자는 이 기록을 별도로 수집·열람하지 않습니다.</p>

{cookie_section}
  <h2>4. 외부 링크</h2>
  <p>기관 카드의 "지도" 링크는 네이버 지도로, 전화번호는 이용자 기기의 전화 앱으로 연결됩니다. 외부 서비스에서의 개인정보 처리는 각 서비스의 방침을 따릅니다.</p>

  <h2>5. 문의</h2>
  <p>개인정보 관련 문의는 {contact}를 이용해 주세요.</p>

  <h2>6. 시행일</h2>
  <p>이 방침은 {effective_date}부터 적용됩니다. 내용이 바뀌면 이 페이지에 변경 내용과 시행일을 함께 안내합니다.</p>
"""


PRIVACY_EFFECTIVE_DATE = "2026-11-27"


def build():
    global SCOPE
    data = load_data()
    # 공개 범위 문구는 실제 데이터가 있는 시도만(아직 수집 전인 시도를 앞서 내세우지 않는다)
    present = [c for c in rg.enabled_codes() if any(d.get("sido", "11") == c for d in data)]
    SCOPE = "·".join(rg.SIDO[c]["short"] for c in present)
    generated_at = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")

    DIST.mkdir(exist_ok=True)
    shutil.copyfile(BASE / "assets" / OG_IMAGE, DIST / OG_IMAGE)
    (DIST / "index.html").write_text(render_home(data, generated_at), encoding="utf-8")

    # 홈의 지역 선택기가 시도별로 내려받는 데이터
    (DIST / "data").mkdir(exist_ok=True)
    sitemap_urls = [f"{SITE_URL}/"]
    n_pages = 0
    for sido in rg.enabled_codes():
        items = [d for d in data if d.get("sido", "11") == sido]
        if not items:
            continue
        (DIST / "data" / f"{sido}.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        sdir = DIST / rg.sido_path(sido)
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / "index.html").write_text(render_sido(sido, data, generated_at), encoding="utf-8")
        sitemap_urls.append(f"{SITE_URL}/{rg.sido_path(sido)}")
        for region in regions_in(data, sido):
            sub = [d for d in items if d["region"] == region]
            page_dir = DIST / rg.region_path(sido, region)
            page_dir.mkdir(parents=True, exist_ok=True)
            html, data_json = render_district(sido, region, sub, generated_at)
            (page_dir / "index.html").write_text(html, encoding="utf-8")
            (page_dir / "data.json").write_text(data_json, encoding="utf-8")
            sitemap_urls.append(f"{SITE_URL}/{rg.region_path(sido, region)}")
            n_pages += 1
        for city in rg.city_groups(sido):
            if not any(d["region"] in rg.city_groups(sido)[city] for d in items):
                continue
            cdir = DIST / rg.region_path(sido, city)
            cdir.mkdir(parents=True, exist_ok=True)
            (cdir / "index.html").write_text(render_city(sido, city, data, generated_at), encoding="utf-8")
            sitemap_urls.append(f"{SITE_URL}/{rg.region_path(sido, city)}")
        known = set(rg.distinct_regions(sido))
        for r in sorted({d["region"] for d in items} - known):
            print(f"  [경고] 코드표에 없는 지역: {rg.SIDO[sido]['short']} {r} — 건너뜀")

    for path, title, desc, body in (
        ("about/", "사이트 소개", f"{SITE_NAME}의 데이터 출처, 비용 계산 방식, 알아 두실 한계와 문의 방법을 안내해요.", about_body()),
        ("privacy/", "개인정보처리방침", f"{SITE_NAME} 개인정보처리방침.",
         privacy_body(PRIVACY_ADS_EFFECTIVE_DATE if (ads_on() and PRIVACY_ADS_EFFECTIVE_DATE) else PRIVACY_EFFECTIVE_DATE)),
        ("guide/", "장기요양 가이드", "장기요양등급 신청, 요양원과 주야간보호의 차이, 월 비용 계산, 상담 체크리스트를 공단 안내 기준으로 정리한 가이드 모음이에요.", guide_index_body()),
    ):
        (DIST / path).mkdir(parents=True, exist_ok=True)
        (DIST / path / "index.html").write_text(render_doc_page(path, title, desc, body, generated_at), encoding="utf-8")
        sitemap_urls.append(f"{SITE_URL}/{path}")

    for g in GUIDES:
        gdir = DIST / "guide" / g["slug"]
        gdir.mkdir(parents=True, exist_ok=True)
        (gdir / "index.html").write_text(render_guide(g, generated_at), encoding="utf-8")
        sitemap_urls.append(f"{SITE_URL}/guide/{g['slug']}/")

    if ads_on():
        (DIST / "ads.txt").write_text(f"google.com, {ADSENSE_CLIENT.replace('ca-', '', 1)}, DIRECT, f08c47fec0942fa0\n", encoding="utf-8")

    sitemap = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    for u in sitemap_urls:
        sitemap += f"  <url><loc>{u}</loc></url>\n"
    sitemap += "</urlset>\n"
    (DIST / "sitemap.xml").write_text(sitemap, encoding="utf-8")
    (DIST / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n", encoding="utf-8")

    print(f"생성 완료: {DIST} (시·군·구 페이지 {n_pages}개 + 시도 페이지 + 홈 + 소개·개인정보처리방침·가이드 {len(GUIDES)}편, sitemap {len(sitemap_urls)}개 URL)")
    print(f"  데이터 기준일: {generated_at}")


if __name__ == "__main__":
    build()
