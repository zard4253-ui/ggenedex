"""
ggendb_character_pipeline_v1.py
= ggendb /api/characters 에서 캐릭터(파일럿) 전체를 받아 pilot.js 로 만드는 스크립트 =
(유닛용 Ggendb-Full-Pipeline-V48.py 와 같은 구조: 목록 -> 개별 상세 -> 슬림 -> js)

[왜 이게 유닛보다 쉬운가]
  - 맵병기 / 무장 / SSP 무장 / 커스텀코어 / ULT / 변형 이 전부 없음.
  - 캐릭터는 stats · skills · abilities · series · tags 정도라서 개별 상세 1회씩만 받으면 끝.

[사용법]
  python Ggendb-Character-Pipeline-V1.py --probe     # 1명만 받아서 실제 필드 구조 확인 (먼저 이것부터)
  python Ggendb-Character-Pipeline-V1.py --limit 20  # 20명만 테스트
  python Ggendb-Character-Pipeline-V1.py             # 전체 (중간에 끊겨도 이어받기 됨)

[출력]
  02_raw_data/ggendb_char_list_kr.json      목록 원본
  02_raw_data/ggendb_char_details_kr.json   상세 원본 (캐시, 이어받기용)
  04_processed_data/pilots_ggendb_kr_slim.json
  05_web/assets/pilot.js                    const sampleData = [...];   (VAR_NAME 으로 변경 가능)

[슬림 구조]  SP 규칙: stats = SP 이전, sp_stats_detail = SP 이후
  id, name, rarity, role, thum, portrait, acquisition{route,label}, is_limited, has_sp,
  series[], tags[],
  stats / sp_stats                       {스탯명: 값}
  skills / skills_sp                     [{id,name,level,text}]
  abilities                              [{id,name,text,sp_only,sp_replacement}]  (원본 평면 목록)
  abilities_sp                           {"before":[...], "after":[...]}  (SP 전/후, ssp_tag = up/new)
  recommend_unit                         연결 유닛 {id,name,thum} (API 가 주면)

[주의] 캐릭터 상세 JSON 의 정확한 필드명은 실제 응답을 못 보고 유닛 쪽 규칙으로 추정했다.
       그래서 pick() 으로 여러 후보 키를 시도하고, 실행 끝에 '아무도 읽지 않은 키' 목록을 출력한다.
       그 목록이나 --probe 결과를 보면 어디를 고쳐야 하는지 바로 나온다.
"""

import argparse
import os
import sys
import json
import re
import time
from collections import Counter
from pathlib import Path

import requests
from tqdm import tqdm

BASE = "https://ggendb.up.railway.app"
BASE_LIST = f"{BASE}/api/characters"
BASE_DETAIL = f"{BASE}/api/character"

VAR_NAME = "sampleData"          # pilot.js 안의 전역 변수명 (기존 검색기가 읽는 이름에 맞춰 변경)

PROJECT_ROOT = Path(".")
RAW_DIR = PROJECT_ROOT / "02_raw_data"
PROC_DIR = PROJECT_ROOT / "04_processed_data"
WEB_DIR = PROJECT_ROOT / "05_web" / "assets"
for d in (RAW_DIR, PROC_DIR, WEB_DIR):
    d.mkdir(parents=True, exist_ok=True)

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
    "Referer": BASE + "/",
    "Origin": BASE,
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
}

# 사이트가 browser_required 로 막을 때를 위한 우회용.
# 브라우저 F12 → Network → api/characters 요청 → 우클릭 Copy as cURL 에서
# Cookie / 추가 헤더(x-... 같은 것)를 아래에 그대로 붙여넣으면 된다.
EXTRA_HEADERS = {}
if os.environ.get("GGENDB_COOKIE"):
    EXTRA_HEADERS["Cookie"] = os.environ["GGENDB_COOKIE"].strip()
HEADERS.update(EXTRA_HEADERS)


ACQUISITION = {
    # 최종 3분류: 가챠, 배포, 스카우트 (개발산=스카우트, 이벤트=배포로 통합)
    "1": "가챠", "2": "스카우트", "3": "배포", "4": "스카우트", "0": "스카우트",
    1: "가챠", 2: "스카우트", 3: "배포", 4: "스카우트", 0: "스카우트",
    # 영문
    "gacha": "가챠", "gacha_only": "가챠", "gacha_product": "가챠", "gacha_char": "가챠",
    "gasha": "가챠", "gasha_only": "가챠",
    "develop": "스카우트", "development": "스카우트", "develop_product": "스카우트",
    "distribution": "배포", "dist": "배포", "deploy": "배포", "free": "배포", "free_reward": "배포",
    "scout": "스카우트", "scout_product": "스카우트", "scout_char": "스카우트",
    "event": "배포", "event_reward": "배포",  # 이벤트는 배포로 통합 (검색기에 이벤트 별도 카테고리 없음)
    "shop": "배포",
    "mission": "스카우트", "quest": "스카우트",
    # 한글 - 3개로 정규화
    "가챠": "가챠", "가챠산": "가챠", "가차": "가챠",
    "개발": "스카우트", "개발산": "스카우트",
    "배포": "배포", "배포산": "배포",
    "스카우트": "스카우트", "스카우트산": "스카우트",
    "이벤트": "배포", "이벤트산": "배포",
}
RARITY_ORDER = {"UR": 0, "SSR": 1, "SR": 2, "R": 3}
# SP화(SSP) 자체가 존재하지 않는 희귀도. 원본에 sp_stats 값이 들어 있어도 무시하고 SP 이전 값(stats)만 쓴다.
NO_SP_RARITIES = {"UR"}


def get_acquisition_info(kr):
    """최종 3분류: 가챠/배포/스카우트 - 스카우트는 아이콘 없음, 가챠/배포는 아이콘 있음"""
    route_raw = None
    label_in_dict = None
    icon_url = None

    # acquisition 필드가 dict로 오는 경우
    acq_field = kr.get("acquisition")
    if isinstance(acq_field, dict):
        for k in ("route", "type", "code", "id", "value", "key", "route_code"):
            if acq_field.get(k) not in (None, "", []):
                route_raw = acq_field.get(k)
                break
        label_in_dict = acq_field.get("label") or acq_field.get("name") or acq_field.get("text") or acq_field.get("value_label")
        icon_url = acq_field.get("icon") or acq_field.get("icon_url") or acq_field.get("acquisition_icon")
        USED_KEYS.add("acquisition")

    # 아이콘 URL 확보 (샘플: UI_Common_Icon_Source_Gasha.webp)
    if not icon_url:
        icon_url = pick(kr,
            "acquisition_icon", "source_icon", "obtain_icon",
            "acquisition_icon_url", "source_icon_url"
        )
    if not icon_url:
        for k,v in (kr or {}).items():
            if "acquisition" in k.lower() and "icon" in k.lower() and isinstance(v, str) and v:
                icon_url = v
                break

    # route 추출
    if route_raw is None:
        route_raw = pick(kr,
            "acquisition_route", "acquire_route", "acquisition_type",
            "obtain_type", "source_type", "get_type", "origin_type",
            "acquisition_code", "source_code", "obtain_route",
            "how_to_get", "get_method", "origin", "acquisition",
            "obtain", "source_type_code", "acquisition_method"
        )

    if isinstance(route_raw, dict):
        for k in ("route", "type", "code", "id", "label", "name", "value"):
            if route_raw.get(k) not in (None, "", []):
                route_raw = route_raw.get(k)
                break
        else:
            try:
                route_raw = next(iter(route_raw.values()))
            except:
                route_raw = None

    if isinstance(route_raw, (int, float)):
        route_str = str(int(route_raw)) if isinstance(route_raw, float) and route_raw.is_integer() else str(route_raw)
    else:
        route_str = str(route_raw).strip() if route_raw not in (None, "") else ""

    route_key = route_str.lower().replace(" ", "_")
    route_key_nospace = route_str.lower().replace(" ", "")

    # --- 아이콘 기반 판별 (가장 확실) ---
    icon_label = None
    if icon_url and isinstance(icon_url, str) and icon_url.strip():
        low = icon_url.lower()
        # ggendb 원본 아이콘
        if "gasha" in low or "gacha" in low:
            icon_label = "가챠"
        elif "scout" in low:
            icon_label = "스카우트"
        elif "dist" in low or "distribution" in low or "free" in low or "event" in low or "shop" in low:
            icon_label = "배포"
        # ggenchara_3.html 커스텀 아이콘 (kusoge.xyz)
        elif "source_1" in low:
            icon_label = "가챠"
        elif "source_3" in low:
            # 검색기에서는 배포/스카우트/개발산이 모두 Source_3를 쓰지만, 새 규칙상 아이콘 있는 건 배포로 본다
            # (스카우트는 아이콘 없음이 원칙)
            icon_label = "배포"
        elif "source_2" in low:
            icon_label = "배포"

    # --- route 기반 판별 ---
    label = icon_label
    if not label:
        for cand in (route_raw, route_str, route_key, route_key_nospace, route_str.lower()):
            if cand in ACQUISITION:
                label = ACQUISITION[cand]
                break
        if not label and route_str:
            try:
                f = float(route_str)
                i = int(f)
                if str(i) in ACQUISITION:
                    label = ACQUISITION[str(i)]
                elif i in ACQUISITION:
                    label = ACQUISITION[i]
            except:
                pass

    # --- 별도 라벨 필드 ---
    if not label:
        label = label_in_dict or pick(kr,
            "source", "acquisition_label", "acquisition_name",
            "obtain_label", "source_label", "origin_label",
            "get_source", "acquisition_text", "obtain_text",
            "source_text", "acquisition_method_label"
        )
    if isinstance(label, dict):
        label = label.get("label") or label.get("name") or label.get("text")

    # 정규화
    normalized = None
    if label:
        lab_str = str(label).strip()
        lab_low = lab_str.lower()
        if lab_low in ACQUISITION:
            normalized = ACQUISITION[lab_low]
        elif lab_str in ACQUISITION:
            normalized = ACQUISITION[lab_str]
        else:
            if "가챠" in lab_str or "가차" in lab_str or "gacha" in lab_low or "gasha" in lab_low:
                normalized = "가챠"
            elif "스카우트" in lab_str or "scout" in lab_low or "개발" in lab_str or "develop" in lab_low or "mission" in lab_low or "quest" in lab_low:
                normalized = "스카우트"
            elif "배포" in lab_str or "이벤트" in lab_str or "dist" in lab_low or "free" in lab_low or "event" in lab_low or "shop" in lab_low:
                normalized = "배포"
            else:
                normalized = lab_str

    # route_str 자체에서 유추
    if not normalized and route_str:
        rs_low = route_str.lower()
        if "가챠" in route_str or "가차" in route_str or "gacha" in rs_low or "gasha" in rs_low:
            normalized = "가챠"
        elif "배포" in route_str or "이벤트" in route_str or "dist" in rs_low or "event" in rs_low or "free" in rs_low:
            normalized = "배포"

    # 최종 fallback: 너가 말한 규칙 - 아이콘 없고 route도 없으면 스카우트
    if not normalized:
        if not icon_url:  # 아이콘 없는 건 스카우트 (배포/가챠는 아이콘 있음)
            normalized = "스카우트"
        else:
            # 아이콘은 있는데도 못 잡은 경우 - 그래도 배포로
            normalized = "배포"

    # 라벨이 없으면 normalized를 라벨로 사용
    if not label:
        label = normalized

    return route_str, normalized, route_raw, label, icon_url



# 읽은 키 / 못 읽은 키 추적용
SEEN_KEYS = Counter()
USED_KEYS = set()
UNKNOWN_ROUTES = set()
FAILED_IDS = []


# =====================================================================
# 수집
# =====================================================================
def fetch_json(sess, url, params, tries=5):
    import ggendb_fetch
    for i in range(tries):
        try:
            return ggendb_fetch.fetch_json(sess, url, params, where=url.rsplit("/", 1)[-1])
        except ggendb_fetch.BlockedError as e:
            raise SystemExit(f"\n⛔ 차단됨: {e}\n   GGENDB_MODE=browser 또는 GGENDB_COOKIE secret 을 확인하세요.")
        except Exception as e:
            print(f"  재시도 {i + 1}/{tries}: {url} {e}")
            time.sleep(min(2 ** i * 1.5, 20))
    return None

def rows_of(data):
    for k in ("rows", "characters", "items", "data", "results"):
        if isinstance(data.get(k), list):
            return data[k]
    return []


def fetch_list_all(lang="KR", per_page=50):
    sess = __import__('ggendb_fetch').new_session()
    out, page, total_pages = [], 1, None
    while True:
        params = {"lang": lang, "page": page, "per_page": per_page,
                  "sort": "rarity", "dir": "desc", "q": "", "grid_skills": 1}
        data = fetch_json(sess, BASE_LIST, params)
        if data is None:
            raise SystemExit(f"목록 page {page} 를 받지 못했습니다. (네트워크 / URL 확인)")
        if total_pages is None:
            total_pages = data.get("total_pages", 1)
            print(f"[{lang}] total {data.get('total')} / pages {total_pages}")
        rows = rows_of(data)
        if not rows:
            break
        out.extend(rows)
        if page >= total_pages:
            break
        page += 1
        time.sleep(0.2)
    return out


def fetch_all_details(ids, lang, save_path, existing=None):
    sess = __import__('ggendb_fetch').new_session()
    result = existing or {}
    todo = [i for i in ids if i not in result]
    print(f"[{lang}] 상세 {len(todo)}개 남음 (이미 {len(result)}개 있음)")
    failed = []
    for idx, cid in enumerate(tqdm(todo, desc=lang)):
        d = fetch_json(sess, f"{BASE_DETAIL}/{cid}", {"lang": lang}, tries=4)
        if d:
            result[cid] = d
        else:
            failed.append(cid)
        if idx % 50 == 0:
            save_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        time.sleep(0.12)
    if failed:                                   # 서버가 안정된 뒤 실패분만 한 번 더
        print(f"실패 {len(failed)}개 — 30초 후 재시도")
        time.sleep(30)
        for cid in list(failed):
            d = fetch_json(sess, f"{BASE_DETAIL}/{cid}", {"lang": lang}, tries=4)
            if d:
                result[cid] = d
                failed.remove(cid)
            time.sleep(0.5)
    FAILED_IDS.extend(failed)
    save_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


# =====================================================================
# 슬림 변환 helpers
# =====================================================================
def pick(d, *keys, default=None):
    """여러 후보 키 중 값이 있는 첫 번째를 반환. 읽은 키는 USED_KEYS 에 기록."""
    for k in keys:
        if k in d and d[k] not in (None, "", []):
            USED_KEYS.add(k)
            return d[k]
    return default


_ICON_RX = re.compile(r"icon|thum|img|image|portrait", re.I)


def icons_of(d):
    """이름에 icon/thum/img/image/portrait 가 들어간 키를 값 그대로 복사 (필드명을 몰라도 안 버리기 위해)."""
    out = {}
    for k, v in (d or {}).items():
        if _ICON_RX.search(k) and isinstance(v, (str, int, float, dict)) and v not in ("", None):
            out[k] = v
            USED_KEYS.add(k)
    return out


def text_of(x):
    """details:[{text}] / text / description 어느 쪽이든 한 줄 문자열로."""
    if not isinstance(x, dict):
        return str(x) if x else ""
    det = x.get("details")
    if isinstance(det, list) and det:
        return " / ".join(str(t.get("text", "")) for t in det if isinstance(t, dict))
    return x.get("text") or x.get("description") or ""


# ---- 스탯 정규화 --------------------------------------------------------
# ggenchara.html 이 기대하는 형태:
#   stats           = {shoot, melee, awake, guard, react}            (정수)
#   sp_stats_detail = {Ranged:{total}, Melee:{total}, Awaken:{total}, Defense:{total}, Reaction:{total}}
# 원본 API 가 한/영/일 어느 이름으로 주든 여기서 위 형태로 맞춘다.
STAT_ALIASES = {
    "shoot": ("ranged", "range", "shoot", "shooting", "rng", "사격", "射撃"),
    "melee": ("melee", "격투", "格闘"),
    "awake": ("awaken", "awake", "awakening", "각성", "覚醒"),
    "guard": ("defense", "defence", "guard", "def", "수비", "방어", "守備"),
    "react": ("reaction", "react", "반응", "反応"),
}
STAT_DETAIL_KEY = {"shoot": "Ranged", "melee": "Melee", "awake": "Awaken",
                   "guard": "Defense", "react": "Reaction"}
_STAT_LOOKUP = {a.lower(): canon for canon, al in STAT_ALIASES.items() for a in al}
UNKNOWN_STAT_NAMES = set()


def _to_int(v, default=0):
    if isinstance(v, bool):
        return default
    if isinstance(v, (int, float)):
        return int(v)
    m = re.search(r"-?\d[\d,]*", str(v or ""))
    return int(m.group(0).replace(",", "")) if m else default


def _stat_value(v):
    if isinstance(v, dict):
        for k in ("total", "value", "max", "final", "sum"):
            if v.get(k) not in (None, ""):
                return _to_int(v[k])
        return 0
    return _to_int(v)


def _stat_items(arr):
    """[{name,total}] 든 {name:{total}} 든 {name:값} 이든 (name, 값) 쌍으로."""
    if isinstance(arr, dict):
        return list(arr.items())
    out = []
    for s in arr or []:
        if not isinstance(s, dict):
            continue
        name = next((s[k] for k in ("name", "key", "stat", "stat_name", "type", "label", "id")
                     if s.get(k) not in (None, "")), None)
        out.append((name, s))
    return out


def slim_stats(arr):
    """원본 스탯 -> {shoot, melee, awake, guard, react}. 모르는 이름은 UNKNOWN_STAT_NAMES 에 기록."""
    res = {}
    for name, val in _stat_items(arr):
        canon = _STAT_LOOKUP.get(re.sub(r"[\s_\-]", "", str(name)).lower())
        if canon is None:
            UNKNOWN_STAT_NAMES.add(str(name))
            continue
        res[canon] = _stat_value(val)
    return res


# ---- 어빌리티 등으로 인한 증가분(+108 같은 값) ---------------------------
# 원본 스탯 dict 에서 "총합" 외에 증가분을 담고 있을 만한 키 후보.
BONUS_KEYS = ("bonus", "ability", "ability_bonus", "ability_stat", "add", "added", "plus",
              "extra", "up", "increase", "increment", "diff", "delta", "buff", "boost",
              "ability_up", "abilityup", "bonus_value", "add_value", "추가", "증가", "어빌리티")
_SKIP_KEYS = {"total", "value", "max", "final", "sum", "name", "key", "stat", "stat_name",
              "type", "label", "id", "icon", "icons", "thum", "image", "img", "base", "min", "lv", "level"}
UNKNOWN_STAT_EXTRA_KEYS = set()   # 보너스 후보인지 확신 못 한 숫자성 키 (실행 후 출력)


def _bonus_value(v):
    """스탯 원본 하나에서 증가분(+N) 정수를 뽑는다. 없으면 0."""
    if not isinstance(v, dict):
        return 0
    lowered = {str(k).lower(): k for k in v}
    for bk in BONUS_KEYS:
        k = lowered.get(bk.lower())
        if k is not None and v[k] not in (None, ""):
            USED_KEYS.add(k)
            return _to_int(v[k])
    # base 와 total 이 둘 다 있으면 차이가 증가분
    if v.get("base") not in (None, "") and v.get("total") not in (None, ""):
        d = _to_int(v["total"]) - _to_int(v["base"])
        if d:
            return d
    # 후보에 없는데 숫자처럼 보이는 키는 기록만 해둔다 (이름 알려주면 BONUS_KEYS 에 추가)
    for k, x in v.items():
        if str(k).lower() not in _SKIP_KEYS and isinstance(x, (int, float, str)) and re.search(r"[+-]?\d", str(x) or ""):
            UNKNOWN_STAT_EXTRA_KEYS.add(str(k))
    return 0


def slim_stats_bonus(arr):
    """원본 스탯 -> {shoot, melee, awake, guard, react} 각각의 증가분. 증가분 0 이어도 키는 채운다."""
    res = {}
    for name, val in _stat_items(arr):
        canon = _STAT_LOOKUP.get(re.sub(r"[\s_\-]", "", str(name)).lower())
        if canon is None:
            continue
        res[canon] = _bonus_value(val)
    return res


def stats_detail(flat, bonus=None):
    """{shoot:..} -> {Ranged:{total:.., bonus:.., base:..}, ...}  (HTML 의 spStatsOf 는 total 만 읽으므로 호환)"""
    out = {}
    for k, v in (flat or {}).items():
        if k not in STAT_DETAIL_KEY:
            continue
        b = int((bonus or {}).get(k, 0) or 0)
        out[STAT_DETAIL_KEY[k]] = {"total": v, "bonus": b, "base": v - b}
    return out


def slim_skill(s):
    icon_val = pick(s, "icon", "icon_url", "thum", "thumb", "thumbnail", "img", "image", default=None)
    base = icons_of(s)
    if not icon_val:
        icon_val = base.get("icon") or base.get("thum")
    txt = text_of(s)
    return {
        "id": s.get("id"),
        "name": s.get("name") or s.get("display_name"),
        "level": s.get("level"),
        "text": txt,
        "desc": txt,  # 기존 ggenchara.html은 desc를 봄
        **base,
        "icon": icon_val or base.get("icon"),
        "thum": icon_val or base.get("thum"),
    }


# ---- 어빌리티 조건(conds) 이름 해석 ----------------------------------------
# HTML 은 cond 를 {k, id, n} 으로 읽고 k 가 없으면 '조건', n 이 없으면 id(숫자)를 보여준다.
# 원본 cond 가 종류(k)/이름(n) 없이 id 만 주는 경우를 여기서 보정한다.
#   종류 추정: id 가 role_N 이면 타입 / 아니면 어빌리티 문장의 '태그'·'시리즈'·'타입'·'유닛' 단어를 힌트로 사용
#   이름 출처: 캐릭터 상세의 series/tags/role, 그리고 로컬에 있는 유닛 목록 파일(아래 UNIT_FILES)
NAME_MAP = {}            # {(종류, "id"): 이름}
UNRESOLVED_CONDS = Counter()
COND_SAMPLE_KEYS = set()
COND_DEBUG = []          # 못 푼 cond 원본 샘플 -> 02_raw_data/cond_debug.json
KIND_LABEL = {"tag": "태그", "tags": "태그", "series": "시리즈", "unit": "유닛",
              "character": "캐릭터", "chara": "캐릭터", "pilot": "캐릭터",
              "role": "타입", "type": "타입"}
HINT_WORDS = (("태그", "tag"), ("시리즈", "series"), ("타입", "role"), ("유닛", "unit"))
# 유닛 id->이름 이 들어있는 로컬 파일 (유닛 파이프라인 결과). 없으면 건너뜀. 필요하면 경로 추가.
UNIT_FILES = ["04_processed_data/units_ggendb_kr_slim.json", "04_processed_data/units_slim.json",
              "02_raw_data/ggendb_unit_list_kr.json", "02_raw_data/ggendb_list_kr.json"]


def _read_unit_rows(fp):
    text = fp.read_text(encoding="utf-8")
    if fp.suffix == ".js":                      # units_kr1031.js:  const rawUnits = [ {...}, ... ];
        m = re.search(r"rawUnits\s*=\s*\[", text) or re.search(r"=\s*\[", text)
        if not m:
            return []
        return json.JSONDecoder().raw_decode(text[m.end() - 1:])[0]
    rows = json.loads(text)
    if isinstance(rows, dict):
        rows = rows.get("rows") or rows.get("items") or rows.get("data") or list(rows.values())
    return rows


def load_unit_names():
    cands = [PROJECT_ROOT / f for f in UNIT_FILES]
    cands += sorted(PROJECT_ROOT.rglob("units_kr*.js"))[:3]      # 유닛 도감용 데이터(units_kr1031.js 등)
    n = 0
    for fp in cands:
        if not fp.exists():
            continue
        try:
            rows = _read_unit_rows(fp)
        except Exception as e:
            print(f"유닛 파일 읽기 실패 {fp.name}: {e}")
            continue
        for r in rows if isinstance(rows, list) else []:
            if isinstance(r, dict) and r.get("id") not in (None, "") and r.get("name"):
                NAME_MAP[("unit", str(r["id"]))] = r["name"]
                n += 1
    print(f"유닛 이름 {n}개 로드" + ("" if n else "  (units_kr*.js 를 프로젝트 폴더에 두면 유닛 조건이 이름으로 바뀝니다)"))


def build_name_map(details):
    for d in details.values():
        for kind, key in (("series", "series"), ("tag", "tags")):
            for t in d.get(key) or []:
                if isinstance(t, dict) and t.get("id") not in (None, "") and t.get("name"):
                    NAME_MAP[(kind, str(t["id"]))] = t["name"]
        for key in ("role", "type"):
            v = d.get(key)
            if isinstance(v, dict) and v.get("id") not in (None, "") and v.get("name"):
                NAME_MAP[("role", str(v["id"]))] = v["name"]
        if d.get("id") not in (None, "") and d.get("name"):
            NAME_MAP[("character", str(d["id"]))] = d["name"]
    load_unit_names()


def _first(d, *keys):
    for k in keys:
        if d.get(k) not in (None, ""):
            return d[k]
    return None


def _kind_norm(k):
    k = str(k or "").lower()
    return {"tags": "tag", "type": "role", "types": "role", "chara": "character", "pilot": "character"}.get(k, k)


def _hint_kinds(text):
    t = text or ""
    found = sorted((t.find(w), kind) for w, kind in HINT_WORDS if w in t)
    return [kind for _, kind in found]


def _lookup_name(kinds, cid):
    if cid in (None, ""):
        return None, None
    ids = [str(cid)]
    if str(cid).startswith("role_"):
        ids.append(str(cid)[5:])
    for kk in kinds:
        for i in ids:
            if (kk, i) in NAME_MAP:
                return kk, NAME_MAP[(kk, i)]
    return None, None


def norm_cond(c, hint_text=""):
    if not isinstance(c, dict):
        return {"k": "", "id": None, "n": str(c)}
    COND_SAMPLE_KEYS.update(c.keys())
    k = _kind_norm(_first(c, "k", "kind", "type", "category", "target_type"))
    cid = _first(c, "id", "tag_id", "series_id", "unit_id", "target_id", "value")
    n = _first(c, "n", "name", "label", "title", "text", "display_name",
               "tag_name", "series_name", "unit_name", "target_name")
    if not k and str(cid).startswith("role_"):
        k = "role"
    if n is None or str(n).strip().isdigit() or str(n) == str(cid):
        kinds = ([k] if k else []) + _hint_kinds(hint_text) + ["tag", "series", "unit", "role", "character"]
        got_k, got_n = _lookup_name(kinds, cid if cid is not None else n)
        if got_n:
            n = got_n
            k = k or got_k
        elif n is not None and str(n) == str(cid):
            n = None
    if n is None or str(n).strip().isdigit():
        UNRESOLVED_CONDS[(str(k), str(cid))] += 1
        if len(COND_DEBUG) < 60:
            COND_DEBUG.append({"cond": c, "text": hint_text[:80]})
        n = None
    out = dict(c)                                       # 원본 키는 보존
    out.update({"k": KIND_LABEL.get(k, k) or "", "id": cid, "n": n})
    return out


def conv_details(raw):
    out = []
    for d in raw if isinstance(raw, list) else []:
        if isinstance(d, dict):
            conds = d.get("conds") or d.get("conditions") or []
            txt = d.get("text") or d.get("description") or ""
            out.append({"text": txt, "conds": [norm_cond(c, txt) for c in conds if c is not None]})
        elif isinstance(d, str):
            out.append({"text": d, "conds": []})
    return out


def slim_ability(a):
    rep = a.get("sp_replacement") or a.get("ssp_replacement")
    # details 배열 원본 보존 (기존 HTML 검색이 a.details[].text 를 본다)
    raw_details = a.get("details") or a.get("detail") or []
    details = conv_details(raw_details)
    txt = text_of(a)
    # sp_replacement도 details 보존
    rep_obj = None
    if isinstance(rep, dict):
        rep_raw_details = rep.get("details") or rep.get("detail") or []
        rep_details = conv_details(rep_raw_details)
        rep_txt = text_of(rep)
        rep_obj = {
            "id": rep.get("id"),
            "name": rep.get("name") or rep.get("display_name"),
            "text": rep_txt,
            "desc": rep_txt,
            "details": rep_details,
            **icons_of(rep)
        }
    return {
        "id": a.get("id"),
        "name": a.get("name") or a.get("display_name"),
        "text": txt,
        "desc": txt,  # 기존 ggenchara.html은 desc를 검색/표시함
        "details": details,  # 검색 핵심
        **icons_of(a),
        "sp_only": bool(a.get("sp_only", a.get("ssp_only", False))),
        "sp_replacement": rep_obj,
    }


def ability_phases(abilities):
    """SP 전/후 어빌리티. sp_only 는 SP 후에만 추가('new'), sp_replacement 는 SP 후 교체('up')."""
    before, after = [], []
    for a in abilities:
        base = {k: v for k, v in a.items() if k not in ("sp_only", "sp_replacement")}
        if a["sp_only"]:
            after.append({**base, "ssp_tag": "new"})
        elif a["sp_replacement"]:
            before.append(base)
            after.append({**a["sp_replacement"], "ssp_tag": "up"})
        else:
            before.append(base)
            after.append(base)
    return {"before": before, "after": after}


def parse_cs_atk_def(abilities_raw):
    """
    CS/ATK/DEF 파싱 - 최종 검증 로직
    base CS 1
    '찬스 스텝'+N, '무조건 찬스 스텝'+N, 찬스스텝+N -> CS
    '지원 공격'+N, '지원 공격/반격'+N, 지원공격+N, 지원 반격+N -> ATK
    '지원 방어'+N, 지원방어+N -> DEF
    """
    import re
    cs = 1
    atk = 0
    defe = 0
    cs_patterns = [
        r"(?:무조건\s*)?찬스\s*스텝[^\d\+]*\+(\d+)회",
        r"찬스스텝[^\d\+]*\+(\d+)회",
    ]
    atk_patterns = [
        r"지원\s*공격(?:/반격)?[^\d\+]*\+(\d+)회",
        r"지원공격(?:/반격)?[^\d\+]*\+(\d+)회",
        r"지원\s*반격[^\d\+]*\+(\d+)회",
    ]
    def_patterns = [
        r"지원\s*방어[^\d\+]*\+(\d+)회",
        r"지원방어[^\d\+]*\+(\d+)회",
    ]
    for ab in (abilities_raw or []):
        details = ab.get("details") or ab.get("detail") or []
        texts = []
        if isinstance(details, list):
            for d in details:
                if isinstance(d, dict):
                    texts.append(d.get("text") or d.get("description") or "")
                elif isinstance(d, str):
                    texts.append(d)
        elif isinstance(details, dict):
            texts.append(details.get("text") or "")
        if ab.get("text"):
            texts.append(ab.get("text"))
        if ab.get("desc"):
            texts.append(ab.get("desc"))
        for txt in texts:
            if not txt:
                continue
            for pat in cs_patterns:
                for m in re.finditer(pat, txt):
                    try:
                        cs += int(m.group(1))
                    except:
                        pass
            for pat in atk_patterns:
                for m in re.finditer(pat, txt):
                    try:
                        atk += int(m.group(1))
                    except:
                        pass
            for pat in def_patterns:
                for m in re.finditer(pat, txt):
                    try:
                        defe += int(m.group(1))
                    except:
                        pass
    return cs, atk, defe


def names_of(arr):
    return [(t.get("name") if isinstance(t, dict) else t) for t in (arr or [])]


def slim_recommend_unit(ru):
    """연결(추천) 유닛 - 기존 ggenchara.html 호환: icon/thum 모두 보장"""
    if isinstance(ru, list):
        slimmed = [x for x in (slim_recommend_unit(i) for i in ru) if x]
        return slimmed[0] if len(slimmed)==1 else (slimmed if slimmed else None)
    if not isinstance(ru, dict):
        return None
    icon_val = pick(ru, "thum", "thumb", "thumbnail", "icon", "icon_url", "img", "image", "portrait", "face", default=None)
    base = icons_of(ru)
    if not icon_val:
        for k in ("thum","thumb","thumbnail","icon","icon_url","img","image"):
            if base.get(k):
                icon_val = base[k]
                break
    # ggenchara.html이 ru.icon만 봄
    return {
        "id": ru.get("id"),
        "name": ru.get("name") or ru.get("display_name"),
        "rarity": ru.get("rarity"),
        "role": ru.get("role") or ru.get("type"),
        "type": ru.get("role") or ru.get("type"),
        **base,
        "icon": icon_val,
        "thum": icon_val,
        "thumbnail": icon_val,
        "thumb": icon_val,
        "icon_url": icon_val,
    }


def recommend_of(kr):
    """recommend 로 시작하는 키를 전부 모은다 (recommend_unit / recommend_mech 등 이름 불확실)."""
    out = {}
    for k, v in kr.items():
        if k.startswith("recommend") and v:
            USED_KEYS.add(k)
            out[k] = slim_recommend_unit(v)
    return out


def slim_character(kr):
    for k in kr:
        SEEN_KEYS[k] += 1

    # === 입수처(가챠/배포/스카우트) - 숫자 코드 + 아이콘 URL 대응 ===
    try:
        route_str, acq_label, route_raw, raw_label, acq_icon_url = get_acquisition_info(kr)
    except ValueError:
        # 구버전 호환 (4개 반환하던 시절)
        route_str, acq_label, route_raw, raw_label = get_acquisition_info(kr)
        acq_icon_url = None

    # 알 수 없는 코드 트래킹 (숫자여도 매핑 안 되면 기록)
    if route_str and route_str not in ACQUISITION and route_str.lower() not in ACQUISITION and route_raw not in ACQUISITION:
        # 숫자도 문자열로 한번 더 체크
        try:
            iv = int(float(route_str))
            if str(iv) not in ACQUISITION and iv not in ACQUISITION:
                UNKNOWN_ROUTES.add(route_str)
        except:
            UNKNOWN_ROUTES.add(route_str)

    # 라벨이 아예 없으면 raw를 그대로 라벨로 사용 (유실 방지)
    if not acq_label:
        acq_label = raw_label or route_str or None
        # 그래도 숫자면 숫자 자체를 라벨로 보존하지 말고 미분류로 두되 raw는 보존
        if acq_label and acq_label.isdigit():
            # 숫자 코드는 그대로 라벨로 쓰지 않고 raw로만 보존
            pass

    raw_stats = pick(kr, "stats", default=[])
    raw_sp_stats = pick(kr, "sp_stats_detail", "sp_stats", default=[])
    stats = slim_stats(raw_stats)
    sp_stats = slim_stats(raw_sp_stats)
    stats_bonus = slim_stats_bonus(raw_stats)        # 신규: 어빌리티 증가분
    sp_stats_bonus = slim_stats_bonus(raw_sp_stats)  # 신규
    # 원본의 has_sp 가 정답이다. (UR 은 has_sp=false 인데도 sp_stats 에 값이 채워져 있어서,
    # 예전처럼 `or bool(sp_stats)` 로 판정하면 UR 이 SP 있음으로 잘못 나온다.)
    # has_sp 키 자체가 없을 때만 sp_stats 유무로 추정한다.
    if "has_sp" in kr and kr.get("has_sp") is not None:
        has_sp = bool(kr.get("has_sp"))
    else:
        has_sp = bool(sp_stats)
    # 안전장치: 원본이 뭐라 하든 UR 은 SP화 없음
    if str(pick(kr, "rarity") or "").upper() in NO_SP_RARITIES:
        has_sp = False
    if not has_sp:
        sp_stats = {}
        sp_stats_bonus = {}
    USED_KEYS.update(("has_sp", "id"))

    skills = [slim_skill(s) for s in (pick(kr, "skills", default=[]) or [])]
    skills_sp = [slim_skill(s) for s in (pick(kr, "sp_skills", "skills_sp", default=[]) or [])]

    abilities = [slim_ability(a) for a in (pick(kr, "abilities", default=[]) or [])]
    # CS/ATK/DEF 파싱 - 원본 abilities 기준 (슬림 전)
    raw_abilities_for_cs = pick(kr, "abilities", default=[]) or []
    cs_val, atk_val, def_val = parse_cs_atk_def(raw_abilities_for_cs)

    thum_val = pick(kr, "thum", "thumb", "thumbnail", "icon", "icon_url", "img", "image")
    portrait_val = pick(kr, "portrait", "image", "img", "face", "illust", "card")
    role_val = pick(kr, "role", "type")
    rarity_val = pick(kr, "rarity")
    name_val = pick(kr, "name")

    rec_dict = recommend_of(kr)
    rec_raw = next(iter(rec_dict.values()), None)
    if isinstance(rec_raw, list):
        rec_unit = rec_raw[0] if rec_raw else None
    else:
        rec_unit = rec_raw

    # 정규화된 라벨 기준 boolean 플래그 (필터링용)
    is_gacha = acq_label == "가챠"
    is_scout = acq_label == "스카우트"
    is_dist = acq_label == "배포"
    is_develop = acq_label == "개발"

    # 기존 ggenchara.html이 기대하는 필드명을 모두 채워준다 (icon, type, source, series)
    return {
        "id": kr.get("id"),
        "name": name_val,
        "rarity": rarity_val,
        "role": role_val,
        "type": role_val,  # 기존 HTML은 type을 본다
        "thum": thum_val,
        "icon": thum_val,  # <-- 핵심: 기존 HTML은 icon을 본다
        "thumbnail": thum_val,
        "thumb": thum_val,
        "icon_url": thum_val,
        "portrait": portrait_val,
        "image": portrait_val,
        # --- 입수처: 숫자 코드 + 아이콘 URL 모두 보존 ---
        "acquisition": {
            "route": route_str or None,          # 정규화된 문자열 코드 (ex: "1", "4", "Gasha")
            "route_raw": route_raw,              # 원본 그대로 (int일 수도 있음)
            "label": acq_label,                  # 정규화된 한글 라벨 (가챠/배포/스카우트 등)
            "raw_label": raw_label,              # API가 준 원본 라벨
            "icon_url": acq_icon_url,            # 원본 acquisition_icon URL (ex: UI_Common_Icon_Source_Gasha.webp)
            "is_gacha": is_gacha,
            "is_scout": is_scout,
            "is_distribution": is_dist,
        },
        "source": acq_label,                     # 기존 HTML은 source 문자열을 본다
        "origin": acq_label,                     # alias
        "acquisition_label": acq_label,          # alias
        "acquisition_route": route_str or None,  # alias
        "acquisition_raw": route_raw,            # 디버그용
        "acquisition_icon": acq_icon_url,        # 아이콘 원본 보존
        # 필터용 플래그 (JS에서 바로 쓰기 편하게)
        "is_gacha": is_gacha,
        "is_scout": is_scout,
        "is_distribution": is_dist,
        "is_develop": is_develop,
        "is_limited": bool(pick(kr, "is_limited_time", "is_limited", default=False)),
        "has_sp": has_sp,
        "series": names_of(pick(kr, "series", default=[])),
        "series_detail": [t for t in (pick(kr, "series", default=[]) or []) if isinstance(t, dict)],
        "tags": names_of(pick(kr, "tags", default=[])),
        "tags_detail": [t for t in (pick(kr, "tags", default=[]) or []) if isinstance(t, dict)],
        "cs": str(cs_val),
        "atk": str(atk_val) if atk_val>0 else "",
        "def": str(def_val) if def_val>0 else "",
        "cs_raw": cs_val,
        "atk_raw": atk_val,
        "def_raw": def_val,
        "stats": stats,                                   # 기존 그대로 (최종값)
        "stats_bonus": stats_bonus,                       # 신규: 어빌리티 증가분 {shoot:30,...}
        "stats_base": {k: v - stats_bonus.get(k, 0) for k, v in stats.items()},  # 신규: 증가분 제외 값
        "stats_detail": stats_detail(stats, stats_bonus), # 신규: {Ranged:{total,bonus,base}}
        "sp_stats": sp_stats if has_sp else None,
        "sp_stats_bonus": sp_stats_bonus if has_sp else None,  # 신규
        "sp_stats_detail": stats_detail(sp_stats, sp_stats_bonus) if has_sp else None,
        "skills": skills,
        "skills_sp": skills_sp if has_sp else None,
        "abilities": abilities,
        "abilities_sp": ability_phases(abilities) if has_sp else None,
        "recommend": rec_dict,
        "recommend_unit": rec_unit,
        "icons": {k: v for k, v in icons_of(kr).items() },
    }


def sort_key(c):
    return (RARITY_ORDER.get(str(c.get("rarity")), 9), str(c.get("name") or ""))


# =====================================================================
# main
# =====================================================================
def probe():
    sess = __import__('ggendb_fetch').new_session()
    data = fetch_json(sess, BASE_LIST, {"lang": "KR", "page": 1, "per_page": 1,
                                        "sort": "rarity", "dir": "desc", "q": "", "grid_skills": 1})
    if not data:
        raise SystemExit("목록 요청 실패")
    print("목록 최상위 키:", list(data.keys()))
    rows = rows_of(data)
    if not rows:
        raise SystemExit("rows 를 못 찾음 — 위 키 이름을 알려주세요 (rows_of 수정 필요)")
    print("목록 row 키:", list(rows[0].keys()))
    cid = rows[0]["id"]
    detail = fetch_json(sess, f"{BASE_DETAIL}/{cid}", {"lang": "KR"})
    (RAW_DIR / "probe_char_list_row.json").write_text(json.dumps(rows[0], ensure_ascii=False, indent=2), encoding="utf-8")
    (RAW_DIR / "probe_char_detail.json").write_text(json.dumps(detail, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"상세 id={cid} 키:", list(detail.keys()))
    print("→ 02_raw_data/probe_char_detail.json 저장 (이 파일을 보내주면 필드 매핑을 정확히 맞출 수 있어요)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true", help="1명만 받아 필드 구조 확인")
    ap.add_argument("--limit", type=int, default=0, help="앞에서 N명만 처리 (테스트)")
    ap.add_argument("--refresh-list", action="store_true", help="목록 캐시 무시하고 다시 받기")
    args = ap.parse_args()

    if args.probe:
        return probe()

    list_path = RAW_DIR / "ggendb_char_list_kr.json"
    if os.environ.get("GGENDB_OFFLINE_CACHE") != "1":
        args.refresh_list = True
    if list_path.exists() and not args.refresh_list:
        rows = json.loads(list_path.read_text(encoding="utf-8"))
        if not rows:
            print("목록 캐시가 비어 있어 다시 받습니다.")
            rows = fetch_list_all("KR")
            list_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        rows = fetch_list_all("KR")
        list_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    ids = [r["id"] for r in rows]
    if args.limit:
        ids = ids[:args.limit]
    print(f"캐릭터 {len(ids)}명")

    detail_path = RAW_DIR / "ggendb_char_details_kr.json"
    existing = json.loads(detail_path.read_text(encoding="utf-8")) if detail_path.exists() else {}
    existing = {k: v for k, v in existing.items() if not (isinstance(v, dict) and v.get("error"))}  # 차단 응답 제거
    if os.environ.get("GGENDB_FULL_REFRESH") == "1":
        print("[full-refresh] detail cache ignored")
        existing = {}
    details = fetch_all_details(ids, "KR", detail_path, existing)

    _missing = [i for i in ids if i not in details]
    if _missing and not args.limit:
        raise SystemExit(f"상세 수집 실패 {len(_missing)}개: {_missing[:10]} - 불완전한 pilot.js는 쓰지 않는다 (캐시는 저장됨, 재실행하면 이어받음)")
    build_name_map(details)
    slim = [slim_character(details[i]) for i in ids if i in details]
    slim.sort(key=sort_key)

    (PROC_DIR / "pilots_ggendb_kr_slim.json").write_text(json.dumps(slim, ensure_ascii=False, indent=2), encoding="utf-8")
    js_path = WEB_DIR / "pilot.js"
    js_path.write_text(f"const {VAR_NAME} = {json.dumps(slim, ensure_ascii=False)};", encoding="utf-8")
    print(f"pilot.js {js_path.stat().st_size / 1024 / 1024:.2f} MB")

    # ---- 리포트 ----
    print("──────── 검증 리포트 ────────")
    print(f"캐릭터 {len(slim)}명 / SP {sum(c['has_sp'] for c in slim)}명 / 한정 {sum(c['is_limited'] for c in slim)}명")
    print("희귀도:", dict(Counter(c["rarity"] for c in slim)))
    print("입수처:", dict(Counter(c["acquisition"]["label"] for c in slim)))
    print("알 수 없는 입수 코드:", sorted(UNKNOWN_ROUTES))
    print("스킬 없음:", sum(1 for c in slim if not c["skills"]), "/ 어빌리티 없음:", sum(1 for c in slim if not c["abilities"]))
    unused = {k: n for k, n in SEEN_KEYS.items() if k not in USED_KEYS}
    (RAW_DIR / "cond_debug.json").write_text(json.dumps(COND_DEBUG, ensure_ascii=False, indent=1), encoding="utf-8")
    print("cond 원본 키:", sorted(COND_SAMPLE_KEYS))
    print("이름 못 찾은 cond (종류,id):개수 →", dict(UNRESOLVED_CONDS.most_common(15)) or "없음")
    print("인식 못한 스탯 이름:", sorted(UNKNOWN_STAT_NAMES) or "없음")
    n_bonus = sum(1 for c in slim if any((c.get("stats_bonus") or {}).values()))
    print(f"스탯 증가분(+N) 잡힌 캐릭터: {n_bonus}/{len(slim)}명")
    print("보너스 후보인지 불명확한 스탯 키:", sorted(UNKNOWN_STAT_EXTRA_KEYS) or "없음",
          "← 증가분이 0명이면 이 키 이름을 BONUS_KEYS 에 추가")
    print("스탯 비어있는 캐릭터:", sum(1 for c in slim if not c["stats"]))
    print("읽지 않은 원본 키(필요하면 slim_character 에 추가):", unused)
    if FAILED_IDS:
        print(f"⚠ 수집 실패 {len(FAILED_IDS)}개 (pilot.js 에서 빠짐): {FAILED_IDS}")
        print("  → 같은 명령을 다시 실행하면 실패분만 이어받습니다.")
    print("✅ 완료")


if __name__ == "__main__":
    main()