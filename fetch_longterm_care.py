#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
장기요양기관 데이터 수집 스크립트 — 시도 단위 (서울·경기·인천 …)

- 공공데이터포털 "국민건강보험공단_장기요양기관 검색 서비스" (B550928) 사용
- 기관목록(검색, 시도 코드만으로 시도 전체) → 입소인원 상세조회(정원/현원/빈자리) → 비급여현황 상세조회
- 사이트가 쓰는 유형(A03 노인요양시설·A04 공동생활가정·B03 주야간보호)만 상세조회한다.
- 시도 하나를 한 번에 수집해 output/facilities_<시도코드>.csv, output/nonbenefit_<시도코드>.csv로 저장한다.
  (GitHub Actions에서는 시도별로 병렬 실행하고 병합 job이 합친다: .github/workflows/refresh-data.yml)

사용
  DATA_GO_KR_API_KEY=... python3 fetch_longterm_care.py --sido 41            # 경기 전체
  python3 fetch_longterm_care.py --sido 28 --limit 20                        # 인천 20곳만(시험)
  FETCH_WORKERS=3  동시에 보낼 상세조회 수(기본 3). 서울 1,020곳 직렬 34분 → 3개면 약 12분.
  NONBENEFIT_MODE=auto|always|never   비급여는 KST 월요일에만 받는다(auto).

엔드포인트/파라미터는 "장기요양기관 시설별 상세조회 서비스 활용가이드"로 검증:
  - 검색(기관목록): B550928/searchLtcInsttService02/getLtcInsttSeachList02 (siDoCd만으로 시도 전체 조회 가능 — 2026-11 확인)
  - 상세조회 계열(B550928/getLtcInsttDetailInfoService02/...): longTermAdminSym + adminPttnCd 필수.
    단, 비급여(getNonBenefitSttusDetailInfoList02)는 longTermAdminSym + pageNo + numOfRows만 필요.
"""

import csv
import io
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import urllib.request
import urllib.parse
import urllib.error
import http.client
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime, timezone, timedelta

import regions

SERVICE_KEY = os.environ.get("DATA_GO_KR_API_KEY", "")  # 공공데이터포털 인증키

LIST_API_URL = "https://apis.data.go.kr/B550928/searchLtcInsttService02/getLtcInsttSeachList02"
OCCUPANCY_API_URL = "https://apis.data.go.kr/B550928/getLtcInsttDetailInfoService02/getAceptncNmprDetailInfoItem02"
NONBENEFIT_API_URL = "https://apis.data.go.kr/B550928/getLtcInsttDetailInfoService02/getNonBenefitSttusDetailInfoList02"

OUTPUT_DIR = Path(__file__).parent / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

# 빈자리(vacancy) 계산이 의미 있는 시설 유형 (입소형·주야간보호형)
# A03=노인요양시설, A04=노인요양공동생활가정, B03=주야간보호
CAPACITY_RELEVANT_CODES = {"A03", "A04", "B03"}

# 비급여항목 종류 코드 정의 (활용가이드 "공통항목" 참조)
NONPAY_KIND_NAMES = {
    "1": "식재료비",
    "2": "상급침실사용료",
    "3": "이미용비",
    "4": "경관영양유동식비",
    "5": "간식비",
    "6": "상급침실사용료(2인실)",
    "7": "기타",
}

REQUEST_INTERVAL_SEC = 0.3  # API 호출 간 최소 간격 (과도한 트래픽 방지)


class TrafficExceededError(Exception):
    """해당 오퍼레이션의 일일 트래픽(10,000건) 한도를 초과했을 때 발생."""



# 공공데이터포털 게이트웨이는 가끔 TLS 핸드셰이크 타임아웃·연결 끊김·5xx를 낸다.
# 매일 6천 건 넘게 호출하는 전체 재수집이 일시적 오류 한 번에 통째로 실패하지 않도록,
# 네트워크성 오류와 5xx만 지수 백오프로 재시도한다(4xx·트래픽 초과는 재시도하지 않음).
RETRY_ATTEMPTS = 5
RETRY_BASE_SEC = 2
REQUEST_TIMEOUT_SEC = 30


# 초당 요청 제한(LIMITED_NUMBER_OF_SERVICE_REQUESTS_PER_SECOND_EXCEEDS_ERROR, HTTP 429)을 넘지 않도록
# 이 프로세스의 모든 스레드가 공유하는 최소 호출 간격을 둔다. 그래도 걸리면 길게 쉬었다가 다시 시도한다.
# (2026-12-01: 시도 3곳×3스레드를 동시에 돌리다 이 한도에 걸려 전체 갱신이 실패했다. 일일 한도와는 다른 오류.)
MIN_CALL_GAP_SEC = 0.4
RATE_LIMIT_WAITS = (5, 10, 20, 40, 60)
_throttle_lock = threading.Lock()
_next_call_at = 0.0


def _throttle():
    global _next_call_at
    with _throttle_lock:
        now = time.monotonic()
        wait = _next_call_at - now
        _next_call_at = max(now, _next_call_at) + MIN_CALL_GAP_SEC
    if wait > 0:
        time.sleep(wait)


def _urlopen_with_retry(req):
    rate_tries = 0
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        _throttle()
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SEC) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code == 429:
                body = e.read()
                if b"PER_SECOND" in body and rate_tries < len(RATE_LIMIT_WAITS):
                    wait = RATE_LIMIT_WAITS[rate_tries]
                    rate_tries += 1
                    print(f"  [초당 한도 초과 {rate_tries}/{len(RATE_LIMIT_WAITS)}] {wait}초 쉬고 다시 시도", flush=True)
                    time.sleep(wait)
                    continue
                # 일일 한도 등 다른 429: 호출부가 본문을 읽을 수 있게 본문을 되살려 다시 던진다
                raise urllib.error.HTTPError(e.url, e.code, e.msg, e.hdrs, io.BytesIO(body))
            if e.code < 500 or attempt == RETRY_ATTEMPTS:
                raise
            reason = f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as e:
            if attempt == RETRY_ATTEMPTS:
                raise
            reason = repr(e)
        wait = RETRY_BASE_SEC * 2 ** (attempt - 1)
        print(f"  [재시도 {attempt}/{RETRY_ATTEMPTS - 1}] {reason} — {wait}초 후 다시 시도", flush=True)
        time.sleep(wait)


def call_api(base_url: str, params: dict) -> ET.Element:
    """공공데이터포털 표준 REST API 호출 (XML 응답).

    data.go.kr 게이트웨이는 User-Agent 헤더가 없는 요청(파이썬 기본 urllib 등)을
    403 Forbidden으로 차단하는 경우가 있어, 브라우저처럼 보이는 User-Agent를 넣어 호출한다.
    """
    query = urllib.parse.urlencode(params, safe=",")
    url = f"{base_url}?{query}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
            )
        },
    )
    try:
        body = _urlopen_with_retry(req)
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        if "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR" in err_body:
            raise TrafficExceededError(err_body) from e
        print(f"  [API 에러 응답 본문]\n{err_body}\n")
        raise
    return ET.fromstring(body)


def fetch_region_list(region_cd: str, page_no: int = 1, rows: int = 100):
    """기관목록(검색) API 1페이지 호출.

    region_cd는 5자리(예: 11320 도봉구)를 받아서 siDoCd(앞 2자리)와
    siGunGuCd(뒤 3자리)로 쪼갠다. (활용가이드의 법정동코드 설명: 시도(2)+시군구(3)+...)
    이 검색 API 자체의 요청 파라미터 명세는 활용가이드에 없어 추정치이니,
    여전히 지역 필터가 안 먹으면 이 함수의 params만 고치면 된다.
    """
    si_do_cd = region_cd[:2]
    si_gun_gu_cd = region_cd[2:]
    params = {
        "serviceKey": SERVICE_KEY,
        "pageNo": page_no,
        "numOfRows": rows,
        "siDoCd": si_do_cd,
        "siGunGuCd": si_gun_gu_cd,
    }
    root = call_api(LIST_API_URL, params)
    items = root.findall(".//item")
    total_count = root.findtext(".//totalCount", default="0")
    return items, int(total_count)


def fetch_occupancy(long_term_admin_sym: str, admin_pttn_cd: str):
    """입소인원 상세조회(정원/현원/빈자리). longTermAdminSym + adminPttnCd 둘 다 필수."""
    params = {
        "serviceKey": SERVICE_KEY,
        "longTermAdminSym": long_term_admin_sym,
        "adminPttnCd": admin_pttn_cd,
    }
    root = call_api(OCCUPANCY_API_URL, params)
    items = root.findall(".//item")
    return items[0] if items else None


def fetch_nonbenefit(long_term_admin_sym: str) -> list:
    """비급여현황 상세조회(식재료비 등). 기관당 0~n건의 항목이 올 수 있음."""
    params = {
        "serviceKey": SERVICE_KEY,
        "longTermAdminSym": long_term_admin_sym,
        "pageNo": 1,
        "numOfRows": 20,
    }
    root = call_api(NONBENEFIT_API_URL, params)
    items = root.findall(".//item")
    rows = []
    seen = set()
    for item in items:
        d = xml_item_to_dict(item)
        d["nonpayKindName"] = NONPAY_KIND_NAMES.get(d.get("nonpayKind", ""), "")
        # 같은 기관이 (항목종류, 금액, 산출근거, 등록일)이 완전히 같은 행을
        # 병실/입소자 수만큼 중복 등록해두는 경우가 흔해 (한 사례는 180건 중 실제로는 2종류뿐이었음),
        # 비용 계산기에서 중복 합산되지 않도록 여기서 중복 제거한다.
        key = (d.get("nonpayKind"), d.get("nonpayTgtAmt"), d.get("prodBase"), d.get("uptDt"))
        if key in seen:
            continue
        seen.add(key)
        rows.append(d)
    return rows


def xml_item_to_dict(item: ET.Element) -> dict:
    return {child.tag: (child.text or "").strip() for child in item}


def _to_int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def classify_vacancy(row: dict) -> dict:
    """정원/현원 필드로 실제 빈자리 수를 계산하고, 빈자리 로직 적용 가능 여부를 덧붙인다.

    입소인원 조회 API(getAceptncNmprDetailInfoItem02)는 totPer(정원)·maNowPer(현원_남)·
    fmNowPer(현원_여)만 주고 '빈자리'를 직접 주지 않으므로, 여기서 직접 계산한다.
    """
    code = row.get("adminPttnCd", "")
    tot_per_i = _to_int(row.get("totPer"))
    now_sum = _to_int(row.get("maNowPer")) + _to_int(row.get("fmNowPer"))

    row["nowPerSum"] = now_sum
    row["vacancy"] = tot_per_i - now_sum

    if code in CAPACITY_RELEVANT_CODES and tot_per_i > 0:
        row["vacancy_meaningful"] = "Y"
    else:
        # 재가형(방문요양 등)은 정원 개념이 없으므로 빈자리 필터 대상에서 제외
        row["vacancy_meaningful"] = "N"
    return row


def fetch_sido_list(si_do: str, page_no: int, rows: int = 100):
    """기관목록(검색) API 1페이지. 시도 코드(siDoCd)만으로 그 시도 전체가 조회된다."""
    params = {
        "serviceKey": SERVICE_KEY,
        "pageNo": page_no,
        "numOfRows": rows,
        "siDoCd": si_do,
    }
    root = call_api(LIST_API_URL, params)
    items = root.findall(".//item")
    total_count = int(root.findtext(".//totalCount", default="0") or 0)
    return items, total_count


def list_targets(si_do: str) -> list:
    """시도의 기관 목록 중 사이트가 쓰는 유형(A03/A04/B03)만 모은다."""
    targets, page_no, seen = [], 1, 0
    while True:
        items, total = fetch_sido_list(si_do, page_no)
        if not items:
            break
        for item in items:
            seen += 1
            base = xml_item_to_dict(item)
            if base.get("siDoCd") and base["siDoCd"] != si_do:
                raise RuntimeError(f"시도 필터가 적용되지 않음: 요청 {si_do}, 응답 {base['siDoCd']}")
            if base.get("adminPttnCd") in CAPACITY_RELEVANT_CODES and base.get("longTermAdminSym"):
                targets.append(base)
        if page_no * 100 >= total:
            break
        page_no += 1
        time.sleep(REQUEST_INTERVAL_SEC)
    print(f"  목록 {seen}건 중 대상 유형 {len(targets)}건 (A03·A04·B03)", flush=True)
    return targets


MAX_DETAIL_FAILURE_RATIO = 0.01  # 상세조회가 재시도 후에도 실패한 기관이 1%를 넘으면 그 시도 수집을 실패로 본다


def collect_sido(si_do: str, fetch_nb: bool = True, workers: int = 3, limit: int = None):
    """한 시도의 기관 정보(빈자리 포함)와 비급여 항목을 반환한다.

    상세조회는 기관마다 1번씩 호출해야 하는 API라 호출 수가 곧 실행 시간이다(약 1.6초/건).
    workers개를 동시에 보내 시간을 줄인다(API가 느려지면 재시도·백오프로 흡수).
    """
    info = regions.SIDO[si_do]
    print(f"[{info['short']}({si_do})] 기관목록 수집 중...", flush=True)
    targets = list_targets(si_do)
    if limit is not None:
        targets = targets[:limit]
    # 상세조회가 일시 실패한 기관은 빈자리 정보가 비지 않도록 전날 수집값(저장소의 기존 CSV)을 유지한다.
    prev_rows = {}
    prev_path = OUTPUT_DIR / f"facilities_{si_do}.csv"
    if prev_path.exists():
        with open(prev_path, newline="", encoding="utf-8-sig") as pf:
            prev_rows = {(r.get("longTermAdminSym"), r.get("adminPttnCd")): r for r in csv.DictReader(pf)}
    stop = threading.Event()
    counter = {"done": 0, "failed": 0, "kept_prev": 0}
    lock = threading.Lock()
    unknown_codes = set()

    def work(base: dict):
        if stop.is_set():
            return None
        sym, pttn = base["longTermAdminSym"], base["adminPttnCd"]
        gungu = base.get("siGunGuCd", "")
        name = regions.region_name(si_do, gungu)
        if name is None:
            with lock:
                unknown_codes.add(gungu)
            name = f"{info['short']} 코드{gungu}"
        occ, failed = {}, False
        try:
            time.sleep(REQUEST_INTERVAL_SEC)
            occ_item = fetch_occupancy(sym, pttn)
            if occ_item is not None:
                occ = xml_item_to_dict(occ_item)
            nb_rows = []
            if fetch_nb:
                time.sleep(REQUEST_INTERVAL_SEC)
                for nb in fetch_nonbenefit(sym):
                    nb["adminNm"] = base.get("adminNm", "")
                    nb["regionName"] = name
                    nb_rows.append(nb)
        except TrafficExceededError:
            stop.set()
            raise
        except Exception as e:  # noqa: BLE001 — 한 기관의 일시 실패가 시도 전체를 막지 않게(비율 한도는 아래에서 검사)
            failed, nb_rows = True, []
            print(f"  [경고] {base.get('adminNm', '')}({sym}) 상세조회 실패: {repr(e)[:120]}", flush=True)
        prev = prev_rows.get((sym, pttn)) if failed else None
        if prev is not None:
            merged = dict(prev)  # 전날 값 유지(이름·지역 등 목록 정보는 최신으로 덮어씀)
            merged.update({k: v for k, v in base.items() if v not in (None, "")})
            merged["regionName"] = name
        else:
            merged = {**base, **occ}
            merged["regionName"] = name
            merged = classify_vacancy(merged)
        with lock:
            counter["done"] += 1
            counter["failed"] += 1 if failed else 0
            counter["kept_prev"] += 1 if prev is not None else 0
            if counter["done"] % 100 == 0:
                print(f"  {counter['done']}/{len(targets)} 상세조회 완료 (실패 {counter['failed']})", flush=True)
        return merged, nb_rows

    facility_rows, nonbenefit_rows = [], []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for result in ex.map(work, targets):  # map은 입력 순서를 유지한다
            if result is None:
                continue
            facility_rows.append(result[0])
            nonbenefit_rows.extend(result[1])
    if counter["failed"] > max(3, MAX_DETAIL_FAILURE_RATIO * len(targets)):
        raise RuntimeError(f"상세조회 실패 {counter['failed']}/{len(targets)}곳 — 허용 한도 초과")
    if unknown_codes:
        print(f"::warning::시군구 코드표에 없는 코드 {sorted(unknown_codes)} — regions.py SIGUNGU에 추가해야 사이트에 나옴", flush=True)
    print(f"  -> 기관 {len(facility_rows)}건, 비급여 항목 {len(nonbenefit_rows)}건 수집 완료 (상세조회 실패 {counter['failed']}, 전날 값 유지 {counter['kept_prev']})", flush=True)
    return facility_rows, nonbenefit_rows


def save_csv(rows: list, path: Path):
    if not rows:
        return
    fieldnames = sorted({k for row in rows for k in row.keys()})
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def should_fetch_nonbenefit(si_do: str) -> bool:
    """비급여를 이번 실행에서 받을지 결정한다.

    NONBENEFIT_MODE 환경변수: always / never / auto(기본).
    auto면 KST 월요일이거나, 그 시도의 비급여 파일이 아직 없을 때만 받는다.
    """
    mode = os.environ.get("NONBENEFIT_MODE", "auto").strip().lower() or "auto"
    if mode == "always":
        return True
    if mode == "never":
        return False
    if not (OUTPUT_DIR / f"nonbenefit_{si_do}.csv").exists():
        return True
    return datetime.now(timezone(timedelta(hours=9))).weekday() == 0  # 0 = 월요일


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not SERVICE_KEY:
        print("SERVICE_KEY가 비어 있습니다. DATA_GO_KR_API_KEY 환경변수로 넣고 다시 실행해 주세요.")
        return 1
    if "--sido" not in argv:
        print("사용: python3 fetch_longterm_care.py --sido <시도코드> [--limit N]  (예: 41=경기, 28=인천, 11=서울)")
        return 2
    si_do = argv[argv.index("--sido") + 1]
    if si_do not in regions.SIDO:
        print(f"알 수 없는 시도 코드: {si_do} (regions.py SIDO 참고)")
        return 2
    limit = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else None
    workers = int(os.environ.get("FETCH_WORKERS", "3"))

    fetch_nb = should_fetch_nonbenefit(si_do)
    print(f"비급여 조회: {'이번 실행에서 함께 받음' if fetch_nb else '생략(기존 파일 유지, 주 1회 갱신)'} · 동시 호출 {workers}", flush=True)
    started = time.time()
    try:
        facility_rows, nonbenefit_rows = collect_sido(si_do, fetch_nb=fetch_nb, workers=workers, limit=limit)
    except TrafficExceededError:
        print("\n일일 트래픽 한도(오퍼레이션당 10,000건)를 초과했습니다. 아무것도 저장하지 않고 실패 처리합니다(기존 데이터 유지).")
        return 1
    if not facility_rows:
        print("수집된 기관이 0건이라 저장하지 않고 실패 처리합니다.")
        return 1
    save_csv(facility_rows, OUTPUT_DIR / f"facilities_{si_do}.csv")
    print(f"저장: output/facilities_{si_do}.csv ({len(facility_rows)}건)")
    # 비급여를 생략한 실행에서는 비급여 파일을 만들지 않는다(빈 파일로 덮어쓰지 않도록, 기존 파일 유지).
    if fetch_nb:
        save_csv(nonbenefit_rows, OUTPUT_DIR / f"nonbenefit_{si_do}.csv")
        print(f"저장: output/nonbenefit_{si_do}.csv ({len(nonbenefit_rows)}건)")
    print(f"소요 {round((time.time() - started) / 60, 1)}분")
    return 0


if __name__ == "__main__":
    sys.exit(main())
