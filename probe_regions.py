#!/usr/bin/env python3
"""
전국 확장 가능성 조사용 (수집 데이터는 저장하지 않고 개수·코드·주소 일부만 출력. 수동 실행: probe-regions.yml).

알고 싶은 것
  1. 기관 목록 API가 시군구 없이 시도 코드(siDoCd)만으로도 그 시도 전체를 돌려주는가
     (돌려주면 시군구 코드표 없이 시도 단위로 수집할 수 있다). 필터가 안 먹으면 즉시 중단한다.
  2. 시도별 전체 기관 수와, 사이트가 쓰는 유형(A03·A04·B03) 수, 시군구 코드 목록
  3. 강원·전북 코드가 특별자치도 개편(51, 52) 이후 어느 쪽인지
  4. (2단계) 서울·경기·인천의 시군구 코드 → 이름: 목록 응답에는 이름이 없어서, 코드별 대상 기관
     1곳의 주소(일반현황 API)에서 알아낸다.

호출 수 상한(MAX_CALLS)을 둬서 일일 한도(오퍼레이션당 10,000건)를 침범하지 않는다.
"""

import json
import sys
import time
from collections import Counter

import fetch_general_status as g
import fetch_longterm_care as f

CANDIDATES = {
    "11": "서울", "26": "부산", "27": "대구", "28": "인천", "29": "광주", "30": "대전", "31": "울산",
    "36": "세종", "41": "경기", "42": "강원(구코드)", "51": "강원특별자치도", "43": "충북", "44": "충남",
    "45": "전북(구코드)", "52": "전북특별자치도", "46": "전남", "47": "경북", "48": "경남", "50": "제주",
}
NAME_STAGE_SIDO = ["11", "41", "28"]
MAX_PAGES_PER_SIDO = 400
MAX_CALLS = 1500
calls = 0


class CallBudgetExceeded(Exception):
    pass


def fetch_page(si_do, page_no):
    global calls
    if calls >= MAX_CALLS:
        raise CallBudgetExceeded()
    calls += 1
    params = {"serviceKey": f.SERVICE_KEY, "pageNo": page_no, "numOfRows": 100, "siDoCd": si_do}
    root = f.call_api(f.LIST_API_URL, params)
    items = [f.xml_item_to_dict(i) for i in root.findall(".//item")]
    total = int(root.findtext(".//totalCount", default="0") or 0)
    return items, total, root.findtext(".//resultCode"), root.findtext(".//resultMsg")


def probe(si_do):
    started = time.time()
    items, total, code, msg = fetch_page(si_do, 1)
    wrong_first = sum(1 for d in items if d.get("siDoCd") and d.get("siDoCd") != si_do)
    if wrong_first:
        return {"siDoCd": si_do, "total": total, "filter_ignored": True, "wrong_in_first_page": wrong_first,
                "resultCode": code, "sample_siDoCd": sorted({d.get("siDoCd") for d in items})[:5]}, {}, {}
    types, gungu, first_target = Counter(), Counter(), {}
    seen, page_no = 0, 1
    while True:
        for d in items:
            seen += 1
            types[d.get("adminPttnCd", "")] += 1
            gg = d.get("siGunGuCd", "")
            gungu[gg] += 1
            if d.get("adminPttnCd") in f.CAPACITY_RELEVANT_CODES and gg not in first_target:
                first_target[gg] = (d.get("longTermAdminSym"), d.get("adminPttnCd"), d.get("adminNm"))
        if not items or page_no * 100 >= total or page_no >= MAX_PAGES_PER_SIDO:
            break
        page_no += 1
        time.sleep(f.REQUEST_INTERVAL_SEC)
        items, _, _, _ = fetch_page(si_do, page_no)
    target_by_gungu = Counter()
    result = {
        "siDoCd": si_do, "total": total, "seen": seen, "pages": page_no, "resultCode": code, "resultMsg": msg,
        "target": sum(types[c] for c in f.CAPACITY_RELEVANT_CODES),
        "A03": types["A03"], "A04": types["A04"], "B03": types["B03"],
        "siGunGu": len(set(gungu) - {""}), "sec": round(time.time() - started),
        "gungu_codes": sorted(set(gungu) - {""}),
    }
    return result, gungu, first_target


def address_of(sym, pttn):
    try:
        info = g.fetch_general_status(sym, pttn)
        return (info or {}).get("adminAddr", "")
    except Exception as e:  # noqa: BLE001
        return f"ERR {repr(e)[:80]}"


def main():
    if not f.SERVICE_KEY:
        print("DATA_GO_KR_API_KEY가 비어 있습니다.")
        return 1
    results, firsts = [], {}
    for si_do, name in CANDIDATES.items():
        try:
            r, _, first_target = probe(si_do)
            r["name"] = name
            results.append(r)
            firsts[si_do] = first_target
            print(json.dumps(r, ensure_ascii=False), flush=True)
            if r.get("filter_ignored"):
                print("!! 시도 코드만으로는 필터가 적용되지 않음 → 시군구 코드 단위 조회가 필요. 조사를 중단합니다.", flush=True)
                break
        except CallBudgetExceeded:
            print(f"호출 수 상한({MAX_CALLS}) 도달 — 중단", flush=True)
            break
        except f.TrafficExceededError:
            print("일일 트래픽 한도 초과 — 중단", flush=True)
            break
        except Exception as e:  # noqa: BLE001
            print(json.dumps({"siDoCd": si_do, "name": name, "error": repr(e)[:200]}, ensure_ascii=False), flush=True)

    ok = [r for r in results if r.get("total", 0) > 0 and not r.get("filter_ignored")]
    print("\n==== 요약 ====", flush=True)
    print(f"목록 호출 수: {calls}")
    print(f"전체 기관 합계: {sum(r['total'] for r in ok):,}")
    print(f"대상 유형(A03/A04/B03) 합계: {sum(r['target'] for r in ok):,}")
    print(f"  - A03 {sum(r['A03'] for r in ok):,} / A04 {sum(r['A04'] for r in ok):,} / B03 {sum(r['B03'] for r in ok):,}")
    print(f"시군구 개수 합계: {sum(r['siGunGu'] for r in ok):,}")
    print(f"응답 없는 코드: {[r['siDoCd'] for r in results if r.get('total', 0) == 0]}", flush=True)

    # 2단계: 서울·경기·인천 시군구 코드 → 이름(대상 기관 1곳의 주소에서)
    print("\n==== 시군구 코드 → 주소 샘플 ====", flush=True)
    for si_do in NAME_STAGE_SIDO:
        for gg, (sym, pttn, nm) in sorted(firsts.get(si_do, {}).items()):
            print(json.dumps({"siDoCd": si_do, "siGunGuCd": gg, "sym": sym, "name": nm, "addr": address_of(sym, pttn)}, ensure_ascii=False), flush=True)
            time.sleep(g.REQUEST_INTERVAL_SEC)
    return 0


if __name__ == "__main__":
    sys.exit(main())
