#!/usr/bin/env python3
"""
새로 만든 site/data.json이 공개해도 될 만큼 정상인지 검사한다 (시도별).

왜 필요한가:
  refresh-data.yml이 성공하면 deploy.yml이 자동으로 사이트를 배포한다. 그런데 공공 API가
  장애·점검·명세 변경으로 빈 결과나 일부만 돌려줘도 수집 스크립트는 "성공"으로 끝날 수 있다.
  그대로 커밋·배포하면 기관이 0곳이거나 반토막 난 사이트가 공개된다. 그래서 커밋 직전에
  직전 커밋의 data.json과 비교해서 급격히 나빠졌으면 실패(exit 1) 처리한다.
  실패하면 커밋도 배포도 일어나지 않고, 기존 사이트가 그대로 유지된다.

검사 항목 (공개 범위 = regions.py의 enabled 시도 각각에 대해)
  1. 기관 수가 시도별 하한(regions.MIN_FACILITIES) 이상이고, 직전에도 있던 시도면 직전 대비
     MAX_DROP_RATIO 이상 줄지 않았을 것
  2. 시군구가 코드표의 MIN_REGION_RATIO 이상 있을 것 (일부 시군구 수집 실패 감지)
  3. 정원(cap) 정보가 있는 기관 비율이 MIN_CAP_RATIO 이상일 것 (입소인원 API가 깨지면 0으로 채워짐)
  4. 비급여 정보가 있는 기관 수가 직전 대비 MAX_DROP_RATIO 이상 줄지 않았을 것
     (비급여 API가 깨지면 0원으로 채워짐)
  새로 공개하는 시도(직전에 없음)는 직전 비교 없이 절대 기준(1~3)만 적용한다.

사용: python3 validate_data.py            (git의 HEAD:site/data.json과 비교)
      python3 validate_data.py --prev 파일  (비교 대상 지정, 테스트용)
"""

import json
import math
import subprocess
import sys
from pathlib import Path

import regions

BASE = Path(__file__).parent
DATA_PATH = BASE / "site" / "data.json"

MIN_CAP_RATIO = 0.90      # 2026-11 기준 서울 1,010/1,020 = 99%
MAX_DROP_RATIO = 0.20     # 직전 대비 20% 넘게 줄면 이상으로 본다


def summarize(data):
    """{시도코드: {n, regions, with_cap, with_nb}} — sido 필드가 없는 예전 데이터는 서울로 본다."""
    per = {}
    for d in data:
        s = per.setdefault(d.get("sido", "11"), {"n": 0, "regions": set(), "with_cap": 0, "with_nb": 0})
        s["n"] += 1
        s["regions"].add(d["region"])
        s["with_cap"] += 1 if (d.get("cap") or 0) > 0 else 0
        s["with_nb"] += 1 if (d.get("nbMin") or d.get("nbMax")) else 0
    for s in per.values():
        s["regions"] = len(s["regions"])
    return per


def load_prev(argv):
    if "--prev" in argv:
        return json.loads(Path(argv[argv.index("--prev") + 1]).read_text(encoding="utf-8"))
    try:
        out = subprocess.run(
            ["git", "show", "HEAD:site/data.json"], cwd=BASE, capture_output=True, check=True
        ).stdout
        return json.loads(out.decode("utf-8"))
    except (subprocess.CalledProcessError, json.JSONDecodeError, FileNotFoundError):
        return None  # 첫 실행 등 비교 대상이 없으면 절대 기준만 검사


def validate(cur, prev):
    errors = []
    for sido in regions.enabled_codes():
        short = regions.SIDO[sido]["short"]
        c = cur.get(sido)
        if not c or c["n"] == 0:
            errors.append(f"{short}: 데이터가 없음")
            continue
        min_n = regions.MIN_FACILITIES[sido]
        if c["n"] < min_n:
            errors.append(f"{short}: 기관 수 {c['n']}곳 < 최소 {min_n}곳")
        need = math.ceil(regions.MIN_REGION_RATIO * len(regions.distinct_regions(sido)))
        if c["regions"] < need:
            errors.append(f"{short}: 시군구 {c['regions']}개 < 최소 {need}개(코드표 {len(regions.distinct_regions(sido))}개)")
        cap_ratio = c["with_cap"] / c["n"]
        if cap_ratio < MIN_CAP_RATIO:
            errors.append(f"{short}: 정원 정보 있는 기관 비율 {cap_ratio:.0%} < {MIN_CAP_RATIO:.0%}")
        p = (prev or {}).get(sido)
        if p:
            for key, label in (("n", "기관 수"), ("with_nb", "비급여 정보 있는 기관 수")):
                if p[key] and c[key] < p[key] * (1 - MAX_DROP_RATIO):
                    errors.append(
                        f"{short}: {label} 급감: {p[key]} → {c[key]} "
                        f"({(p[key] - c[key]) / p[key]:.0%} 감소, 허용 {MAX_DROP_RATIO:.0%})"
                    )
    extra = sorted(set(cur) - set(regions.enabled_codes()))
    if extra:
        errors.append(f"공개 범위 밖 시도 코드가 데이터에 있음: {extra}")
    return errors


def main(argv):
    cur_data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    cur = summarize(cur_data)
    prev_data = load_prev(argv)
    prev = summarize(prev_data) if prev_data else None

    def fmt(per):
        return {regions.SIDO.get(k, {}).get("short", k): {kk: vv for kk, vv in v.items()} for k, v in per.items()}

    print(f"이번 데이터: {fmt(cur)}")
    print(f"직전 데이터: {fmt(prev) if prev else '(비교 대상 없음)'}")
    errors = validate(cur, prev)
    if errors:
        print("\n[검증 실패] 아래 이유로 이번 데이터는 커밋·배포하지 않습니다. 기존 사이트가 유지됩니다.")
        for e in errors:
            print(f"  - {e}")
        print("공공데이터포털 장애·점검이나 API 명세 변경 여부를 확인하세요.")
        return 1
    print("[검증 통과]")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
