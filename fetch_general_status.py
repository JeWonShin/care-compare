#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
기관별 주소·전화번호 수집 — 시도 단위, 이어서 수집(증분)

- 입력: output/facilities_<시도코드>.csv (fetch_longterm_care.py 산출물, 대상 유형만)
- 출력: output/general_status_<시도코드>.csv (이미 수집한 기관은 건너뛴다)
- 일반현황 상세조회(getGeneralSttusDetailInfoItem02)는 longTermAdminSym + adminPttnCd 필수, 기관당 1회.

사용
  python3 fetch_general_status.py --sido 41            # 경기 (처음엔 3천 곳 넘게 받으므로 시간이 걸림 — 병렬 3)
  python3 fetch_general_status.py --sido 28 --test     # 10건만 테스트
  FETCH_WORKERS=3  동시에 보낼 호출 수(기본 3)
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

SERVICE_KEY = os.environ.get("DATA_GO_KR_API_KEY", "")

GENERAL_API_URL = "https://apis.data.go.kr/B550928/getLtcInsttDetailInfoService02/getGeneralSttusDetailInfoItem02"

OUTPUT_DIR = Path(__file__).parent / "output"
OUTPUT_DIR.mkdir(exist_ok=True)


REQUEST_INTERVAL_SEC = 0.3

# 빈자리 계산이 의미 있는(=이 사이트에서 실제로 쓰는) 시설 유형만 조회 대상으로 삼는다.
CAPACITY_RELEVANT_CODES = {"A03", "A04", "B03"}


class TrafficExceededError(Exception):
    pass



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


def call_api(params: dict) -> ET.Element:
    query = urllib.parse.urlencode(params, safe=",")
    url = f"{GENERAL_API_URL}?{query}"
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


def xml_item_to_dict(item: ET.Element) -> dict:
    return {child.tag: (child.text or "").strip() for child in item}


def fetch_general_status(sym: str, admin_pttn_cd: str):
    params = {
        "serviceKey": SERVICE_KEY,
        "longTermAdminSym": sym,
        "adminPttnCd": admin_pttn_cd,
    }
    root = call_api(params)
    items = root.findall(".//item")
    if not items:
        return None
    d = xml_item_to_dict(items[0])
    tel_parts = [d.get("locTelNo_1", ""), d.get("locTelNo_2", ""), d.get("locTelNo_3", "")]
    tel = "-".join(p for p in tel_parts if p)
    return {
        "longTermAdminSym": sym,
        "adminAddr": d.get("adminAddr", ""),
        "tel": tel,
    }


def source_csv(si_do):
    return OUTPUT_DIR / f"facilities_{si_do}.csv"


def progress_csv(si_do):
    return OUTPUT_DIR / f"general_status_{si_do}.csv"


def load_done_syms(si_do):
    path = progress_csv(si_do)
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        return {row["longTermAdminSym"]: row for row in csv.DictReader(f)}


def save_all(si_do, rows_by_sym: dict):
    fieldnames = ["longTermAdminSym", "adminAddr", "tel"]
    with open(progress_csv(si_do), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows_by_sym.values())


CHUNK = 200  # 이만큼씩 병렬 처리하고 저장한다(중간에 끊겨도 이어서 수집)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not SERVICE_KEY:
        print("SERVICE_KEY가 비어 있습니다. DATA_GO_KR_API_KEY 환경변수를 설정하고 다시 실행해 주세요.")
        return 1
    if "--sido" not in argv:
        print("사용: python3 fetch_general_status.py --sido <시도코드> [--test]")
        return 2
    si_do = argv[argv.index("--sido") + 1]
    workers = int(os.environ.get("FETCH_WORKERS", "3"))
    src = source_csv(si_do)
    if not src.exists():
        print(f"{src} 가 없습니다. 먼저 fetch_longterm_care.py --sido {si_do}로 기관 목록을 수집해 주세요.")
        return 1

    with open(src, newline="", encoding="utf-8-sig") as f:
        facilities = list(csv.DictReader(f))
    # 같은 기관이 여러 급여유형으로 중복 등록된 경우가 있어 longTermAdminSym 기준으로 중복 제거
    unique_targets, seen_syms = [], set()
    for fac in facilities:
        sym = fac.get("longTermAdminSym")
        if fac.get("adminPttnCd") in CAPACITY_RELEVANT_CODES and sym and sym not in seen_syms:
            seen_syms.add(sym)
            unique_targets.append(fac)

    done = load_done_syms(si_do)
    todo = [t for t in unique_targets if t["longTermAdminSym"] not in done]
    print(f"[{si_do}] 대상 {len(unique_targets)}곳 중 이미 수집됨 {len(unique_targets) - len(todo)}곳 — 나머지 {len(todo)}곳 수집합니다.", flush=True)
    if "--test" in argv:
        todo = todo[:10]
        print("(테스트: 10건만)")

    failed = 0

    def work(fac):
        time.sleep(REQUEST_INTERVAL_SEC)
        try:
            return fac["longTermAdminSym"], fetch_general_status(fac["longTermAdminSym"], fac["adminPttnCd"]), None
        except TrafficExceededError:
            raise
        except Exception as e:  # noqa: BLE001 — 한 기관 실패는 건너뛰고 다음 실행에서 다시 시도
            return fac["longTermAdminSym"], None, repr(e)[:100]

    processed = 0
    try:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            for start in range(0, len(todo), CHUNK):
                for sym, info, err in ex.map(work, todo[start:start + CHUNK]):
                    processed += 1
                    if err:
                        failed += 1
                        print(f"  [경고] {sym} 주소·전화 조회 실패: {err}", flush=True)
                    elif info:
                        done[sym] = info
                save_all(si_do, done)  # 중간 저장
                print(f"  {min(start + CHUNK, len(todo))}/{len(todo)} 처리 (저장 {len(done)}곳, 실패 {failed})", flush=True)
    except TrafficExceededError:
        print("\n일일 트래픽 한도를 초과했습니다. 지금까지 수집된 내용은 저장해 두고 종료합니다(다음 실행 때 이어서 수집).")
        save_all(si_do, done)
        return 0
    save_all(si_do, done)
    print(f"\n완료: 총 {len(done)}곳의 주소·전화번호 -> {progress_csv(si_do).name} (이번 실패 {failed}곳은 다음 실행에서 재시도)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
