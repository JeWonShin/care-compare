#!/usr/bin/env python3
"""
새로 만든 site/data.json이 공개해도 될 만큼 정상인지 검사한다.

왜 필요한가:
  refresh-data.yml이 성공하면 deploy.yml이 자동으로 사이트를 배포한다. 그런데 공공 API가
  장애·점검·명세 변경으로 빈 결과나 일부만 돌려줘도 수집 스크립트는 "성공"으로 끝날 수 있다.
  그대로 커밋·배포하면 기관이 0곳이거나 반토막 난 사이트가 공개된다. 그래서 커밋 직전에
  직전 커밋의 data.json과 비교해서 급격히 나빠졌으면 실패(exit 1) 처리한다.
  실패하면 커밋도 배포도 일어나지 않고, 기존 사이트가 그대로 유지된다.

검사 항목:
  1. 기관 수가 절대 하한(MIN_FACILITIES) 이상이고, 직전 대비 MAX_DROP_RATIO 이상 줄지 않았을 것
  2. 25개 구가 모두 있을 것
  3. 정원(cap) 정보가 있는 기관 비율이 MIN_CAP_RATIO 이상일 것 (입소인원 API가 깨지면 0으로 채워짐)
  4. 비급여 정보가 있는 기관 수가 직전 대비 MAX_DROP_RATIO 이상 줄지 않았을 것
     (비급여 API가 깨지면 0원으로 채워짐)

사용: python3 validate_data.py            (git의 HEAD:site/data.json과 비교)
      python3 validate_data.py --prev 파일  (비교 대상 지정, 테스트용)
"""

import json
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).parent
DATA_PATH = BASE / "site" / "data.json"

MIN_FACILITIES = 900      # 2026-11 기준 1,020곳
EXPECTED_REGIONS = 25
MIN_CAP_RATIO = 0.90      # 2026-11 기준 1,010/1,020 = 99%
MAX_DROP_RATIO = 0.20     # 직전 대비 20% 넘게 줄면 이상으로 본다


def summarize(data):
    return {
        "n": len(data),
        "regions": len({d["region"] for d in data}),
        "with_cap": sum(1 for d in data if (d.get("cap") or 0) > 0),
        "with_nb": sum(1 for d in data if d.get("nbMin") or d.get("nbMax")),
    }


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
    if cur["n"] < MIN_FACILITIES:
        errors.append(f"기관 수 {cur['n']}곳 < 최소 {MIN_FACILITIES}곳")
    if cur["regions"] != EXPECTED_REGIONS:
        errors.append(f"구 개수 {cur['regions']}개 ≠ {EXPECTED_REGIONS}개")
    cap_ratio = cur["with_cap"] / cur["n"] if cur["n"] else 0
    if cap_ratio < MIN_CAP_RATIO:
        errors.append(f"정원 정보 있는 기관 비율 {cap_ratio:.0%} < {MIN_CAP_RATIO:.0%}")
    if prev:
        for key, label in (("n", "기관 수"), ("with_nb", "비급여 정보 있는 기관 수")):
            if prev[key] and cur[key] < prev[key] * (1 - MAX_DROP_RATIO):
                errors.append(
                    f"{label} 급감: {prev[key]} → {cur[key]} "
                    f"({(prev[key] - cur[key]) / prev[key]:.0%} 감소, 허용 {MAX_DROP_RATIO:.0%})"
                )
    return errors


def main(argv):
    cur_data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    cur = summarize(cur_data)
    prev_data = load_prev(argv)
    prev = summarize(prev_data) if prev_data else None

    print(f"이번 데이터: {cur}")
    print(f"직전 데이터: {prev if prev else '(비교 대상 없음)'}")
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
