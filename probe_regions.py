#!/usr/bin/env python3
"""
전국 확장 가능성 조사용 (수집 데이터는 저장하지 않고 개수만 센다. 수동 실행: probe-regions.yml).

알고 싶은 것
  1. 기관 목록 API가 시군구 없이 시도 코드(siDoCd)만으로도 그 시도 전체를 돌려주는가
     (돌려주면 시군구 코드표 없이 시도 단위로 수집할 수 있다)
  2. 시도별 전체 기관 수와, 사이트가 쓰는 유형(A03 노인요양시설·A04 공동생활가정·B03 주야간보호) 수
  3. 시도별 시군구 개수 (구별 페이지 수 추정)
  4. 강원·전북 코드가 특별자치도 개편(51, 52) 이후 어느 쪽인지

이 숫자로 호출 수(일일 한도), 실행 시간, 페이지 수를 계산해 전국 확장 설계를 정한다.
목록 호출만 하므로(상세조회 없음) 약 수백 회 수준이다.
"""

import json
import sys
import time
from collections import Counter

import fetch_longterm_care as f

CANDIDATES = {
    "11": "서울", "26": "부산", "27": "대구", "28": "인천", "29": "광주", "30": "대전", "31": "울산",
    "36": "세종", "41": "경기", "42": "강원(구코드)", "51": "강원특별자치도", "43": "충북", "44": "충남",
    "45": "전북(구코드)", "52": "전북특별자치도", "46": "전남", "47": "경북", "48": "경남", "50": "제주",
}
MAX_PAGES = 700
calls = 0


def fetch_page(si_do, page_no):
    global calls
    calls += 1
    params = {"serviceKey": f.SERVICE_KEY, "pageNo": page_no, "numOfRows": 100, "siDoCd": si_do}
    root = f.call_api(f.LIST_API_URL, params)
    items = [f.xml_item_to_dict(i) for i in root.findall(".//item")]
    total = int(root.findtext(".//totalCount", default="0") or 0)
    return items, total, root.findtext(".//resultCode"), root.findtext(".//resultMsg")


def probe(si_do):
    started = time.time()
    items, total, code, msg = fetch_page(si_do, 1)
    types, gungu, wrong_sido = Counter(), set(), 0
    seen = 0
    page_no = 1
    while True:
        for d in items:
            seen += 1
            types[d.get("adminPttnCd", "")] += 1
            gungu.add(d.get("siGunGuCd", ""))
            if d.get("siDoCd") and d.get("siDoCd") != si_do:
                wrong_sido += 1
        if not items or page_no * 100 >= total or page_no >= MAX_PAGES:
            break
        page_no += 1
        time.sleep(f.REQUEST_INTERVAL_SEC)
        items, _, _, _ = fetch_page(si_do, page_no)
    target = sum(types[c] for c in f.CAPACITY_RELEVANT_CODES)
    return {
        "siDoCd": si_do, "total": total, "seen": seen, "pages": page_no, "resultCode": code, "resultMsg": msg,
        "target": target, "A03": types["A03"], "A04": types["A04"], "B03": types["B03"],
        "siGunGu": len(gungu - {""}), "wrong_sido_items": wrong_sido, "sec": round(time.time() - started),
    }


def main():
    if not f.SERVICE_KEY:
        print("DATA_GO_KR_API_KEY가 비어 있습니다.")
        return 1
    results = []
    for si_do, name in CANDIDATES.items():
        try:
            r = probe(si_do)
            r["name"] = name
            results.append(r)
            print(json.dumps(r, ensure_ascii=False), flush=True)
        except f.TrafficExceededError:
            print("일일 트래픽 한도 초과 — 중단")
            break
        except Exception as e:  # 한 시도 실패가 전체를 막지 않게
            print(json.dumps({"siDoCd": si_do, "name": name, "error": repr(e)[:200]}, ensure_ascii=False), flush=True)
    ok = [r for r in results if r["total"] > 0]
    print("\n==== 요약 ====")
    print(f"목록 호출 수: {calls}")
    print(f"전체 기관(응답 있는 코드 합계): {sum(r['total'] for r in ok):,}")
    print(f"대상 유형(A03/A04/B03) 합계: {sum(r['target'] for r in ok):,}")
    print(f"  - A03 {sum(r['A03'] for r in ok):,} / A04 {sum(r['A04'] for r in ok):,} / B03 {sum(r['B03'] for r in ok):,}")
    print(f"시군구 개수 합계: {sum(r['siGunGu'] for r in ok):,}")
    print(f"응답 없는 코드: {[r['siDoCd'] for r in results if r.get('total', 0) == 0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
