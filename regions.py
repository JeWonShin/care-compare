"""
지역 설정: 시도·시군구 코드와 이름, URL 슬러그, 공개 범위, 검증 기준.

수집(fetch_*), 빌드(build_data), 검증(validate_data), 사이트 생성(generate_site)이 모두 이 파일을 본다.

공개 범위는 `enabled`로 정한다. 구조는 전국용이고, 시도를 켜려면
  1) SIGUNGU에 그 시도의 시군구 코드→이름 표가 있어야 하고(아래 "이름을 얻는 방법"),
  2) MIN_FACILITIES에 최소 기관 수 하한을 넣고,
  3) enabled=True로 바꾼다. (tests: python3 regions.py 로 일관성 검사)

시군구 이름을 얻는 방법
  기관 목록 API 응답에는 시군구 이름이 없고 코드(siGunGuCd 3자리)만 있다. 그래서 probe_regions.py가
  코드별 대상 기관 1곳의 주소(일반현황 API)를 찍어 주면, 주소의 "OO시 OO구"/"OO군" 부분을 이름으로 쓴다.
  행정구역 개편(2026 인천 구 신설, 화성시 구 신설 등)이 반영된 최신 이름이다.
  한 시군구가 코드 여러 개를 쓰면(경기 화성 590·591) 같은 이름으로 합쳐서 한 페이지가 된다.

URL 규칙(이미 검색엔진에 제출된 서울 주소는 절대 바꾸지 않는다)
  서울 시군구: /gu/<slug>/   (기존 그대로)      서울 시도 페이지: /seoul/
  그 밖의 시도: /<시도 slug>/<시군구 slug>/     시도 페이지: /<시도 slug>/
"""

# ---- 시도 ------------------------------------------------------------------------------
# prefixes: 기관 주소가 그 시도인지 판정할 때 주소 첫 단어가 시작해야 하는 말(행정구역-실주소 불일치 경고용)
SIDO = {
    "11": dict(name="서울특별시", short="서울", slug="seoul", prefixes=("서울",), enabled=True),
    "41": dict(name="경기도", short="경기", slug="gyeonggi", prefixes=("경기",), enabled=True),
    "28": dict(name="인천광역시", short="인천", slug="incheon", prefixes=("인천",), enabled=True),
    # --- 아직 공개하지 않음: 시군구 이름 표 수집 후 enabled=True ---
    "26": dict(name="부산광역시", short="부산", slug="busan", prefixes=("부산",), enabled=False),
    "27": dict(name="대구광역시", short="대구", slug="daegu", prefixes=("대구",), enabled=False),
    "30": dict(name="대전광역시", short="대전", slug="daejeon", prefixes=("대전",), enabled=False),
    "31": dict(name="울산광역시", short="울산", slug="ulsan", prefixes=("울산",), enabled=False),
    "36": dict(name="세종특별자치시", short="세종", slug="sejong", prefixes=("세종",), enabled=False),
    "51": dict(name="강원특별자치도", short="강원", slug="gangwon", prefixes=("강원",), enabled=False),
    "43": dict(name="충청북도", short="충북", slug="chungbuk", prefixes=("충청북도", "충북"), enabled=False),
    "44": dict(name="충청남도", short="충남", slug="chungnam", prefixes=("충청남도", "충남"), enabled=False),
    "52": dict(name="전북특별자치도", short="전북", slug="jeonbuk", prefixes=("전북",), enabled=False),
    "47": dict(name="경상북도", short="경북", slug="gyeongbuk", prefixes=("경상북도", "경북"), enabled=False),
    "48": dict(name="경상남도", short="경남", slug="gyeongnam", prefixes=("경상남도", "경남"), enabled=False),
    "50": dict(name="제주특별자치도", short="제주", slug="jeju", prefixes=("제주",), enabled=False),
    # 광주(29)·전남(46)은 2026-11 조사에서 응답이 0건 — 코드가 바뀐 것으로 보임. 새 코드 확인 후 추가.
}

# ---- 시군구 코드(3자리, API의 siGunGuCd) → 이름 ---------------------------------------------
SIGUNGU = {
    "11": {
        "110": "종로구", "140": "중구", "170": "용산구", "200": "성동구", "215": "광진구",
        "230": "동대문구", "260": "중랑구", "290": "성북구", "305": "강북구", "320": "도봉구",
        "350": "노원구", "380": "은평구", "410": "서대문구", "440": "마포구", "470": "양천구",
        "500": "강서구", "530": "구로구", "545": "금천구", "560": "영등포구", "590": "동작구",
        "620": "관악구", "650": "서초구", "680": "강남구", "710": "송파구", "740": "강동구",
    },
    "41": {
        "111": "수원시 장안구", "113": "수원시 권선구", "115": "수원시 팔달구", "117": "수원시 영통구",
        "131": "성남시 수정구", "133": "성남시 중원구", "135": "성남시 분당구", "150": "의정부시",
        "171": "안양시 만안구", "173": "안양시 동안구", "192": "부천시 원미구", "194": "부천시 소사구",
        "196": "부천시 오정구", "210": "광명시", "220": "평택시", "250": "동두천시",
        "271": "안산시 상록구", "273": "안산시 단원구", "281": "고양시 덕양구", "285": "고양시 일산동구",
        "287": "고양시 일산서구", "290": "과천시", "310": "구리시", "360": "남양주시", "370": "오산시",
        "390": "시흥시", "410": "군포시", "430": "의왕시", "450": "하남시", "461": "용인시 처인구",
        "463": "용인시 기흥구", "465": "용인시 수지구", "480": "파주시", "500": "이천시", "550": "안성시",
        "570": "김포시", "590": "화성시 만세구", "591": "화성시 만세구", "593": "화성시 효행구",
        "595": "화성시 병점구", "597": "화성시 동탄구", "610": "광주시", "630": "양주시", "650": "포천시",
        "670": "여주시", "800": "연천군", "820": "가평군", "830": "양평군",
    },
    "28": {
        "125": "제물포구", "155": "영종구", "177": "미추홀구", "185": "연수구", "200": "남동구",
        "237": "부평구", "245": "계양구", "275": "서해구", "290": "검단구", "710": "강화군", "720": "옹진군",
    },
}

# 서울은 이미 검색엔진에 제출된 영문 슬러그를 그대로 쓴다(바꾸면 색인이 끊긴다).
SEOUL_SLUG = {
    "종로구": "jongno-gu", "중구": "jung-gu", "용산구": "yongsan-gu",
    "성동구": "seongdong-gu", "광진구": "gwangjin-gu", "동대문구": "dongdaemun-gu",
    "중랑구": "jungnang-gu", "성북구": "seongbuk-gu", "강북구": "gangbuk-gu",
    "도봉구": "dobong-gu", "노원구": "nowon-gu", "은평구": "eunpyeong-gu",
    "서대문구": "seodaemun-gu", "마포구": "mapo-gu", "양천구": "yangcheon-gu",
    "강서구": "gangseo-gu", "구로구": "guro-gu", "금천구": "geumcheon-gu",
    "영등포구": "yeongdeungpo-gu", "동작구": "dongjak-gu", "관악구": "gwanak-gu",
    "서초구": "seocho-gu", "강남구": "gangnam-gu", "송파구": "songpa-gu",
    "강동구": "gangdong-gu",
}

# 시도별 기관 수 하한(validate_data.py). 2026-11 조사 기준 대상 수(A03·A04·B03)의 약 75%.
MIN_FACILITIES = {"11": 900, "41": 2500, "28": 550}
# 시군구 페이지가 이 비율 이상 있어야 정상으로 본다(기관이 0곳인 시군구가 있을 수 있어 100%는 요구하지 않음).
MIN_REGION_RATIO = 0.90


# ---- 조회 함수 -----------------------------------------------------------------------------
def enabled_codes():
    return [c for c, s in SIDO.items() if s["enabled"]]


def region_name(sido, gungu_code):
    """시군구 코드 → 이름. 표에 없으면 None."""
    return SIGUNGU.get(sido, {}).get(gungu_code)


def distinct_regions(sido):
    """시도의 시군구 이름 목록(코드 여러 개가 같은 이름이면 한 번만, 코드 순서 유지)."""
    seen, out = set(), []
    for code in sorted(SIGUNGU.get(sido, {})):
        n = SIGUNGU[sido][code]
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def sido_by_slug(slug):
    for code, s in SIDO.items():
        if s["slug"] == slug:
            return code
    return None


def display_region(sido, region):
    """페이지 제목 등에 쓰는 지역 표기. 서울은 기존 제목을 유지하려고 시도 이름을 붙이지 않는다."""
    return region if sido == "11" else f"{SIDO[sido]['short']} {region}"


# ---- 슬러그 ---------------------------------------------------------------------------------
# 한글 → 로마자(개정 로마자 표기법의 자모 대응, 음운 변화는 반영하지 않는 단순 전사). URL 식별용이라
# 발음 정확도보다 결정적이고 충돌 없는 것이 중요하다.
_CHO = ["g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s", "ss", "", "j", "jj", "ch", "k", "t", "p", "h"]
_JUNG = ["a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae", "oe", "yo", "u", "wo", "we",
         "wi", "yu", "eu", "ui", "i"]
_JONG = ["", "k", "k", "k", "n", "n", "n", "t", "l", "k", "m", "l", "l", "l", "p", "l", "m", "p", "p", "t",
         "t", "ng", "t", "t", "k", "t", "p", "t"]
_SUFFIX = {"시": "si", "군": "gun", "구": "gu"}


def _romanize(word):
    out = []
    for ch in word:
        o = ord(ch) - 0xAC00
        if 0 <= o < 11172:
            out.append(_CHO[o // 588] + _JUNG[(o % 588) // 28] + _JONG[o % 28])
        elif ch.isascii() and ch.isalnum():
            out.append(ch.lower())
    return "".join(out)


def region_slug(sido, name):
    if sido == "11":
        return SEOUL_SLUG[name]
    parts = []
    for word in name.split():
        if len(word) > 1 and word[-1] in _SUFFIX:
            parts.append(f"{_romanize(word[:-1])}-{_SUFFIX[word[-1]]}")
        else:
            parts.append(_romanize(word))
    return "-".join(parts)


def region_path(sido, name):
    """사이트 루트 기준 상대 경로(끝에 / 포함). 서울은 기존 주소 /gu/<slug>/ 유지."""
    slug = region_slug(sido, name)
    return f"gu/{slug}/" if sido == "11" else f"{SIDO[sido]['slug']}/{slug}/"


# ---- 시 단위 묶음·통칭 -----------------------------------------------------------------------
# 사람들은 "용인 요양원"처럼 시 이름으로 검색하는데, 데이터 단위는 구(용인시 처인구…)라 시 이름만으로는
# 맞는 페이지가 없었다. 구가 둘 이상인 시는 시 단위 안내 페이지(구별 집계 표)를 따로 만든다.
# 통칭은 행정 명칭에 없는 흔한 이름(일산 등)을 제목·소개에 한 번 덧붙이는 용도. 틀리면 안 되므로
# 행정구역과 확실히 일치하는 것만 둔다.
ALIASES = {
    ("41", "고양시 일산동구"): "일산",
    ("41", "고양시 일산서구"): "일산",
    ("41", "성남시 분당구"): "분당",
}


def alias_of(sido, region):
    return ALIASES.get((sido, region))


def city_groups(sido):
    """{시 이름: [구가 붙은 시군구 이름…]} — 같은 시 아래 구가 2개 이상인 경우만. 서울은 해당 없음."""
    if sido == "11":
        return {}
    groups = {}
    for name in distinct_regions(sido):
        parts = name.split()
        if len(parts) == 2 and parts[0].endswith("시") and parts[1].endswith("구"):
            groups.setdefault(parts[0], []).append(name)
    return {c: rs for c, rs in groups.items() if len(rs) >= 2 and c not in distinct_regions(sido)}


def city_of(sido, region):
    for c, rs in city_groups(sido).items():
        if region in rs:
            return c
    return None


def sido_path(sido):
    return f"{SIDO[sido]['slug']}/"


def address_in_sido(addr, sido):
    """주소가 그 시도에 속하는가(첫 단어가 prefixes 중 하나로 시작)."""
    tokens = (addr or "").split()
    return bool(tokens) and any(tokens[0].startswith(p) for p in SIDO[sido]["prefixes"])


def address_has_region(addr, region):
    """주소에 시군구 이름이 단어 경계로 들어 있는가. "수원시 장안구"처럼 두 단어인 이름도 순서대로 찾는다."""
    return f" {region} " in f" {' '.join((addr or '').split())} "


def self_check():
    errors = []
    for code in enabled_codes():
        if code not in SIGUNGU:
            errors.append(f"{code}({SIDO[code]['short']}): 켜져 있는데 SIGUNGU 표가 없음")
        if code not in MIN_FACILITIES:
            errors.append(f"{code}({SIDO[code]['short']}): MIN_FACILITIES 하한이 없음")
    slugs = [s["slug"] for s in SIDO.values()]
    if len(slugs) != len(set(slugs)):
        errors.append("시도 슬러그 중복")
    for code in SIGUNGU:
        paths = [region_path(code, n) for n in distinct_regions(code)]
        if len(paths) != len(set(paths)):
            errors.append(f"{code}: 시군구 URL 중복")
    for n in SEOUL_SLUG:
        if n not in SIGUNGU["11"].values():
            errors.append(f"서울 슬러그가 시군구 표에 없음: {n}")
    return errors


if __name__ == "__main__":
    errs = self_check()
    for c in enabled_codes():
        names = distinct_regions(c)
        print(f"{SIDO[c]['short']}: 코드 {len(SIGUNGU[c])}개 → 시군구 페이지 {len(names)}개, 예) {region_path(c, names[0])}")
    print("OK" if not errs else "\n".join(errs))
    raise SystemExit(1 if errs else 0)
