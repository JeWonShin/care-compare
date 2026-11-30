#!/usr/bin/env python3
"""
수집된 CSV들을 합쳐 site/data.json을 재생성하는 스크립트 (시도별 파일을 모두 읽는다).

입력 (output/ 폴더):
  - facilities_<시도코드>.csv      : 기관목록+입소인원(빈자리) — fetch_longterm_care.py
  - nonbenefit_<시도코드>.csv      : 비급여 원본(등록일 포함) — fetch_longterm_care.py (월요일에만 갱신)
  - facility_nonbenefit_monthly.csv: 비급여 월 최저~최고 범위 — aggregate_nonbenefit.py (전 시도 합산)
  - general_status_<시도코드>.csv  : 주소·전화번호 — fetch_general_status.py

출력:
  - site/data.json : generate_site.py가 읽는 최종 포맷
      [{sido,sym,name,region,type,cap,now,vac,nbMin,nbMax,addr,tel,nbDate}, ...]

공개 범위(regions.py의 enabled 시도)만 포함한다. 시군구 코드표에 없는 코드의 기관은 사이트에 나올 수 없어
경고(::warning::)를 찍고 제외한다 — regions.py SIGUNGU에 추가해야 한다.

대상 범위는 입소형·주야간보호형(A03/A04/B03)만 — 방문요양 등 재가서비스는 "정원" 개념이
없어 빈자리 로직이 성립하지 않으므로 처음부터 제외한다 (2026-11-26 조사로 확정된 범위).
"""
import csv
import json
import re
from pathlib import Path

import regions

BASE = Path(__file__).parent
OUT = BASE / "output"
TARGET_TYPES = {"A03", "A04", "B03"}
# 기관이 단위를 잘못 입력한 것으로 보이는 비정상 비급여(예: 월 15.8억원, 11억원)를 걸러내는 상한.
# 2026-11 실데이터의 99번째 백분위가 월 약 336만원이라, 1,000만원을 넘으면 입력 오류로 보고
# "정보 없음(기관 문의)"으로 처리한다(잘못된 금액을 사이트에 그대로 싣지 않는다).
NB_MAX_PLAUSIBLE = 10_000_000


def read_csv(path):
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def per_sido_files(prefix):
    """output/<prefix>_<시도코드>.csv → {시도코드: Path} (공개 범위 시도만)."""
    found = {}
    for path in OUT.glob(f"{prefix}_*.csv"):
        m = re.fullmatch(rf"{prefix}_(\d+)\.csv", path.name)
        if m and m.group(1) in regions.SIDO and regions.SIDO[m.group(1)]["enabled"]:
            found[m.group(1)] = path
    return found


def to_int(row, key):
    try:
        return int(row[key])
    except (ValueError, KeyError, TypeError):
        return 0


def build():
    nonbenefit_summary = {r["longTermAdminSym"]: r for r in read_csv(OUT / "facility_nonbenefit_monthly.csv")}

    general_status = {}
    for path in per_sido_files("general_status").values():
        general_status.update({r["longTermAdminSym"]: r for r in read_csv(path)})

    # 기관별 비급여 최신 등록일(uptDt) — YYYYMMDD 중 최댓값을 "YYYY.MM"으로
    nb_dates = {}
    for path in per_sido_files("nonbenefit").values():
        for r in read_csv(path):
            sym = r["longTermAdminSym"]
            upt = r.get("uptDt", "")
            if upt and (sym not in nb_dates or upt > nb_dates[sym]):
                nb_dates[sym] = upt

    fac_files = per_sido_files("facilities")
    result = []
    skipped_no_vacancy_data = 0
    unknown_codes = {}
    seen_keys = set()
    implausible = []
    for sido in regions.enabled_codes():  # 공개 순서(서울, 경기, 인천 …)대로
        if sido not in fac_files:
            continue
        for row in read_csv(fac_files[sido]):
            if row["adminPttnCd"] not in TARGET_TYPES:
                continue
            sym = row["longTermAdminSym"]
            region = regions.region_name(sido, row.get("siGunGuCd", ""))
            if region is None:
                unknown_codes.setdefault(sido, set()).add(row.get("siGunGuCd", ""))
                continue
            key = (sym, row["adminPttnCd"])
            if key in seen_keys:
                continue
            seen_keys.add(key)

            if row.get("vacancy_meaningful") != "Y":
                skipped_no_vacancy_data += 1
                # 정원 데이터가 없어도 기관 자체는 목록에 포함 (빈자리 0/모름으로 표기)

            nb = nonbenefit_summary.get(sym)
            nb_min = int(nb["nonbenefit_monthly_min"]) if nb and nb.get("nonbenefit_monthly_min") else 0
            nb_max = int(nb["nonbenefit_monthly_max"]) if nb and nb.get("nonbenefit_monthly_max") else 0

            if nb_max > NB_MAX_PLAUSIBLE:
                implausible.append((regions.SIDO[sido]["short"], row["adminNm"], nb_min, nb_max))
                nb_min = nb_max = 0

            gs = general_status.get(sym)
            addr = gs["adminAddr"] if gs and gs.get("adminAddr") else ""
            tel = gs["tel"] if gs and gs.get("tel") else ""

            raw_date = nb_dates.get(sym, "")
            nb_date = f"{raw_date[:4]}.{raw_date[4:6]}" if len(raw_date) >= 6 else ""

            result.append({
                "sido": sido,
                "sym": sym,
                "name": row["adminNm"],
                "region": region,  # 코드표 기준 이름(같은 시군구의 여러 코드는 한 이름으로 합쳐짐)
                "type": row["adminPttnCd"],
                "cap": to_int(row, "totPer"),
                "now": to_int(row, "nowPerSum"),
                "vac": to_int(row, "vacancy"),
                "nbMin": nb_min,
                "nbMax": nb_max,
                "addr": addr,
                "tel": tel,
                "nbDate": nb_date,
            })

    for sido_short, nm, lo, hi in implausible:
        print(f"::warning::비정상 비급여 금액 제외(정보 없음 처리): {sido_short} {nm} 월 {lo:,}~{hi:,}원 — 기관 입력 오류로 추정")
    for sido, codes in unknown_codes.items():
        print(f"::warning::{regions.SIDO[sido]['short']}: 시군구 코드표에 없는 코드 {sorted(codes)}의 기관을 제외했습니다 — regions.py SIGUNGU에 추가하세요")

    site_dir = BASE / "site"
    site_dir.mkdir(exist_ok=True)
    (site_dir / "data.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")

    print(f"site/data.json 생성 완료: {len(result)}곳 (정원 데이터 없음 {skipped_no_vacancy_data}곳 포함)")
    for sido in regions.enabled_codes():
        n = sum(1 for d in result if d["sido"] == sido)
        if n:
            print(f"  {regions.SIDO[sido]['short']}: {n}곳, 시군구 {len({d['region'] for d in result if d['sido'] == sido})}개")
    if result:
        with_addr = sum(1 for d in result if d["addr"])
        with_nb = sum(1 for d in result if d["nbMin"] or d["nbMax"])
        print(f"  주소·전화 보유: {with_addr}/{len(result)} ({with_addr*100//len(result)}%)")
        print(f"  비급여 데이터 보유: {with_nb}/{len(result)} ({with_nb*100//len(result)}%)")


if __name__ == "__main__":
    build()
