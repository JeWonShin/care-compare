#!/usr/bin/env python3
"""
광고·중립성 규칙 검사 (배포 때마다 deploy.yml에서 실행, 실패하면 배포하지 않는다).

규칙 원문과 이유: docs/compliance/ads-and-neutrality.md

두 가지 상태를 각각 임시 폴더에 빌드해서 검사한다.
  A) 현재 설정 그대로(광고 비활성이면 광고 코드가 전혀 없어야 함)
  B) 가짜 광고 계정을 넣은 상태(광고가 켜졌을 때 규칙을 지키는지)

B에서 확인하는 것
  1. 광고 코드(adsbygoogle)는 /guide/<글>/ 페이지에만 있다 (홈, 구별 페이지, 소개, 개인정보, 가이드 목록에는 없음)
  2. 광고가 있는 페이지에는 시설 카드(class="card")·전화(tel:)·지도 링크가 없다
  3. 광고 단위는 "광고" 표시가 붙어 있고 페이지당 1개 이하
  4. 비개인 맞춤 광고 플래그(requestNonPersonalizedAds=1)가 광고 로더보다 먼저 있다
  5. ads.txt가 구글 형식이다
  6. 개인정보처리방침에 광고 문구가 있고, 광고가 켜져 있는데 방침 시행일이 비어 있지 않다
"""

import re
import shutil
import sys
import tempfile
from pathlib import Path

import generate_site as g

FAKE_CLIENT = "ca-pub-0000000000000000"
FAKE_SLOT = "1234567890"


def build_into(out_dir, client, slot, ads_date):
    g.DIST = Path(out_dir)
    g.ADSENSE_CLIENT = client
    g.ADSENSE_SLOT_GUIDE = slot
    g.PRIVACY_ADS_EFFECTIVE_DATE = ads_date
    g.build()


def pages(root):
    return sorted(Path(root).rglob("index.html"))


def rel(root, p):
    r = str(p.parent.relative_to(root)).replace("\\", "/")
    return "/" if r == "." else f"/{r}/"


def is_guide_article(path):
    return re.match(r"^/guide/[^/]+/$", path) is not None


def main():
    errors = []
    saved = (g.DIST, g.ADSENSE_CLIENT, g.ADSENSE_SLOT_GUIDE, g.PRIVACY_ADS_EFFECTIVE_DATE)
    real_client, real_slot, real_date = saved[1], saved[2], saved[3]
    tmp_a = tempfile.mkdtemp(prefix="adcheck_a_")
    tmp_b = tempfile.mkdtemp(prefix="adcheck_b_")
    try:
        # ---- A) 현재 설정 ----
        build_into(tmp_a, real_client, real_slot, real_date)
        if not real_client:
            for p in list(Path(tmp_a).rglob("*")):
                if p.is_file() and p.suffix in (".html", ".txt", ".xml"):
                    t = p.read_text(encoding="utf-8", errors="ignore")
                    if re.search(r"adsbygoogle|googlesyndication|google-adsense-account", t):
                        errors.append(f"[A] 광고가 꺼져 있는데 광고 코드가 있음: {p.relative_to(tmp_a)}")
            if (Path(tmp_a) / "ads.txt").exists():
                errors.append("[A] 광고가 꺼져 있는데 ads.txt가 있음")
            priv = (Path(tmp_a) / "privacy" / "index.html").read_text(encoding="utf-8")
            if "쿠키를 사용하지 않습니다" not in priv:
                errors.append('[A] 광고가 꺼져 있는데 개인정보처리방침이 "쿠키를 사용하지 않습니다"가 아님')
        else:
            if not real_date:
                errors.append("[A] ADSENSE_CLIENT를 켰다면 PRIVACY_ADS_EFFECTIVE_DATE(방침 시행일)도 채워야 함")

        # ---- B) 가짜 광고 계정 ----
        build_into(tmp_b, FAKE_CLIENT, FAKE_SLOT, "2099-01-01")
        for p in pages(tmp_b):
            path = rel(tmp_b, p)
            t = p.read_text(encoding="utf-8")
            has_ad_code = "adsbygoogle" in t
            if not is_guide_article(path):
                if has_ad_code:
                    errors.append(f"[B] 가이드 글이 아닌 페이지에 광고 코드가 있음: {path}")
                continue
            if not has_ad_code:
                errors.append(f"[B] 가이드 글에 광고가 없음(설정은 켜짐): {path}")
                continue
            if 'class="card"' in t or "tel:" in t or "map.naver.com" in t:
                errors.append(f"[B] 광고가 있는 페이지에 시설 카드/전화/지도 링크가 있음: {path}")
            units = len(re.findall(r'<ins class="adsbygoogle"', t))
            if units > 1:
                errors.append(f"[B] 광고 단위가 {units}개: {path}")
            if units == 1 and 'class="ad-label">광고<' not in t:
                errors.append(f'[B] 광고에 "광고" 표시가 없음: {path}')
            npa = t.find("requestNonPersonalizedAds=1")
            loader = t.find("pagead2.googlesyndication.com/pagead/js/adsbygoogle.js")
            if npa < 0 or loader < 0 or npa > loader:
                errors.append(f"[B] 비개인 맞춤 광고 플래그가 없거나 광고 로더보다 뒤에 있음: {path}")
            if "data-ad-format" in t and 'class="ad"' in t and re.search(r"</?(button|form)\b", t.split('class="ad"')[1][:400]):
                errors.append(f"[B] 광고 바로 옆에 버튼/폼이 있음(실수 클릭 위험): {path}")
        ads_txt = Path(tmp_b) / "ads.txt"
        if not ads_txt.exists() or ads_txt.read_text().strip() != "google.com, pub-0000000000000000, DIRECT, f08c47fec0942fa0":
            errors.append("[B] ads.txt가 없거나 형식이 다름")
        priv = (Path(tmp_b) / "privacy" / "index.html").read_text(encoding="utf-8")
        if "Google AdSense" not in priv or "맞춤 광고를 사용하지 않고" not in priv or "2099-01-01" not in priv:
            errors.append("[B] 광고가 켜졌을 때 개인정보처리방침에 광고 문구/시행일이 빠짐")
    finally:
        g.DIST, g.ADSENSE_CLIENT, g.ADSENSE_SLOT_GUIDE, g.PRIVACY_ADS_EFFECTIVE_DATE = saved
        shutil.rmtree(tmp_a, ignore_errors=True)
        shutil.rmtree(tmp_b, ignore_errors=True)

    if errors:
        print("\n[광고 규칙 검사 실패]")
        for e in errors:
            print("  -", e)
        return 1
    print("\n[광고 규칙 검사 통과] (현재 설정 + 광고 켠 상태 모두)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
