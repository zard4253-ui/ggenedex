"""
[v53] 누락 복원: 무장 아이콘/레벨별 수치, 어빌리티 아이콘/적용 조건, 태그·시리즈 id/로고,
      기구 아이콘, 조건부 보너스 필드 (units_kr.js 의 weapons 중복은 제거)

[v52] v51 + SP 단계 추가 + 조건부 스탯 키 이름 수정
  - has_sp / sp_stats / lb_sp_stats / lb_sp_stats_detail 추가 (원본 sp_stats_no_cond / sp_stats_with_cond)
  - stats 는 논SP(stats_no_cond), sp_stats 는 SP, ssp_stats 는 SSP. has_sp=False 유닛은 sp_stats=None
  - 버그 수정: lb_stats_detail / lb_ssp_stats_detail 이 항상 None 이던 문제
    (코드가 "stats"/"ssp_stats" 키를 찾았지만 원본 키는 "stats_with_cond"/"ssp_stats_with_cond")
  - slim_lb: 논SP 가 비었을 때 SP 로 대체하던 폴백 제거 (SP 값이 논SP 로 섞이는 것 방지)

ggendb_full_pipeline_v50.py  (= v49 + browser_required 대응)
= v47: v46 + recommend_character(연결 캐릭터) 추가 = v3 슬림 출력에 SSP / 변형 / ULT / 입수처 / 한정 / 효과태그 필드를 추가한 버전 =

[v3 대비 변경점]
 유닛
  - acquisition        : 입수처 {"route","label"}  (1=가챠, 2=개발, 3=배포)
  - is_limited         : 한정 여부 (is_limited_time)
  - has_ssp            : SSP 대상 여부 (has_sp 또는 SSP 무장 보유)
  - abilities          : 기존 평면 목록 + ssp_only / ssp_replacement 플래그 유지
  - abilities_ssp      : {"before": [...], "after": [...]}  (SSP 전/후 어빌리티)
  - terrain_ssp        : SSP 후 지형 (name->level),  terrain_ssp_changed: 바뀐 지형 이름 목록
  - ssp_stats          : SSP 후 스탯 (has_ssp 일 때만, 아니면 None)
  - lb_ssp_stats       : 한계돌파 단계별 SSP 후 스탯
  - movement           : {"before","after"}  이동력 SSP 전/후
  - weapon_sets        : {"before":[무장id], "after":[무장id]}  (SSP 후 = 일반 무장 + SSP 추가 무장)
  - map_weapon_ssp     : {"before","after"}  MAP병기 SSP 전/후  (map_weapon 은 기존 bool 유지)
  - ssp                : {"unlock":[...], "custom_core":[...]}  (표시용)
  - transform_partner_id / transform_of / is_transform_alternate : 변형 연결
  - is_ultimate / ult  : ULT 묶음 {"group","stage","stages","final"}
  - ult_alteration     : ULT 강화 {"phases","missions","skills","primary_material","available_materials","weapons","siblings",...} (is_ultimate 유닛만)
  - recommend_character: 연결 캐릭터 {"id","is_limited_time","name","thum"} (없으면 None)   ← v47 추가
 무장
  - is_ssp / is_ult / is_preemptive / ammo / sort / attack_types / elements
  - ssp_replaces       : (v47-fix) 항상 None — SSP 무장은 일반 무장을 대체하지 않는다
  - ssp_added          : SSP 무장은 모두 True (SSP 후 추가되는 무장)
  - effect_tags / effect_detail / max_effect_percent  (traits 문장에서 파생, 한국어 태그)
  - custom_core        : ssp_power_bonus / ssp_range_bonus / ssp_ammo_bonus / ssp_traits (원본 보너스 값)
  - ssp_bonus / ssp_final : (v48) SSP 보너스(+사거리, +POWER, +탄수 등)를 합산한 SSP 후 최종 수치. 기본 power/max_range 는 SSP 전 값 그대로

[규칙 요약]
  - 어빌리티: ssp_only=True 는 SSP 후에만 추가, ssp_replacement 가 있으면 SSP 후에 그 내용으로 교체
  - 무장: SSP 무장(is_ssp_weapon)은 교체가 아니라 SSP 후에 추가된다. 일반 무장은 SSP 후에도 그대로 유지
          (v48) ssp_*_bonus 는 ssp_final 에 따로 합산해 두고, 기본 수치(power/max_range 등)는 SSP 전 값으로 유지 → 이중계산 방지
  - 변형 유닛은 목록(transform_alt_browse_rows)에서 ID를 받아 상세까지 수집
  - 문구 보정: "效果" -> "효과", 2x2 기구 설명(중국어 번체) -> 한국어
  - Map-Shape-Dict-W-Corrected.json 필요 (같은 폴더 또는 03_parsers/translation_dicts)
"""

import requests
import json
import time
from pathlib import Path
from tqdm import tqdm

BASE_LIST = "https://ggendb.up.railway.app/api/units"
BASE_DETAIL = "https://ggendb.up.railway.app/api/unit"

PROJECT_ROOT = Path(".")
RAW_DIR = PROJECT_ROOT / "02_raw_data"
PROC_DIR = PROJECT_ROOT / "04_processed_data"
TRANS_DIR = PROJECT_ROOT / "03_parsers" / "translation_dicts"
WEB_DIR = PROJECT_ROOT / "05_web" / "assets"

# Map shape dict paths - 같은 폴더 또는 translation_dicts에 두면 자동 로드
MAP_SHAPE_DICT_PATH = PROJECT_ROOT / "Map-Shape-Dict-W-Corrected.json"
MAP_SHAPE_DICT_ALT = TRANS_DIR / "Map-Shape-Dict-W-Corrected.json"

for d in [RAW_DIR, PROC_DIR, TRANS_DIR, WEB_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# --- v50: browser_required 대응 -------------------------------------------------
# 서버가 requests 같은 비브라우저 요청에 아래를 200 + JSON으로 돌려준다:
#   {"error":"browser_required","message":"Open this data through the GGen Eternal Database site."}
# v49는 이걸 정상 응답으로 착각했다. rows=[] -> 빈 목록으로 종료,
# 상세는 에러 dict를 유닛 데이터로 저장 -> 파싱이 깨진다.
# v50은 (1) 이 페이로드를 즉시 차단으로 판정, (2) 브라우저 흉내 헤더+쿠키 워밍업,
# (3) 차단 시 빈 파일 쓰지 않고 즉시 중단, (4) --browser(Playwright) / 쿠키 주입 폴백을 제공한다.
import os, sys, re as _re2

BASE_SITE = "https://ggendb.up.railway.app/"

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7,ja;q=0.6",
    "Accept-Encoding": "gzip, deflate, br",
    "Referer": BASE_SITE,
    "Origin": BASE_SITE.rstrip("/"),
    "Sec-Ch-Ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
    "Connection": "keep-alive",
}
HEADERS = BROWSER_HEADERS

class BrowserBlockedError(RuntimeError):
    """서버가 browser_required / 봇 차단을 돌려준 경우. 빈 데이터로 진행하면 안 된다."""
    pass

def _is_blocked_payload(data):
    if not isinstance(data, dict):
        return False
    err = str(data.get("error") or "").lower()
    msg = str(data.get("message") or "").lower()
    if err == "browser_required":
        return True
    if "browser" in err and ("required" in err or "block" in err):
        return True
    if "open this data through" in msg:
        return True
    if err and "rows" not in data and "id" not in data and "name" not in data:
        return True
    return False

def _check_json_or_raise(r, where=""):
    ctype = (r.headers.get("Content-Type") or "").lower()
    text = r.text or ""
    if "text/html" in ctype or text.lstrip().startswith(("<!DOCTYPE", "<html")):
        raise BrowserBlockedError(
            f"[{where}] 서버가 JSON 대신 HTML 차단 페이지를 돌려줬다 (HTTP {r.status_code}). "
            "브라우저로 사이트가 열리는지 먼저 확인하고, --browser 또는 쿠키 주입을 써라."
        )
    try:
        data = r.json()
    except Exception as e:
        raise BrowserBlockedError(f"[{where}] JSON 파싱 실패 (HTTP {r.status_code}): {e}. 앞 300자: {text[:300]!r}")
    if _is_blocked_payload(data):
        raise BrowserBlockedError(
            f"[{where}] 서버 차단: {data!r}\n"
            "-> requests만으로는 안 뚫리는 상태. 아래 중 하나를 써라:\n"
            "   1) python Ggendb-Full-Pipeline-V50.py --browser   (Playwright 실브라우저로 fetch)\n"
            "   2) 브라우저 DevTools > Network > /api/units 우클릭 > Copy as cURL > 쿠키를 ggendb_cookies.txt에 저장 후 재실행\n"
            "   3) GGENDB_COOKIE 환경변수에 브라우저 쿠키 전체를 넣고 재실행"
        )
    return data

def _load_cookie_from_env_or_file():
    cookie = os.environ.get("GGENDB_COOKIE", "").strip()
    if cookie:
        return cookie
    for p in [Path("ggendb_cookies.txt"), Path("02_raw_data/ggendb_cookies.txt")]:
        if p.exists():
            v = p.read_text(encoding="utf-8").strip()
            m = _re2.search(r"[Cc]ookie:\s*([^\n\r'\"]+)", v)
            if m:
                return m.group(1).strip()
            if v and ("=" in v) and ("curl" not in v.lower()):
                return v
    return ""

def _new_session():
    sess = requests.Session()
    sess.headers.update(BROWSER_HEADERS)
    cookie = _load_cookie_from_env_or_file()
    if cookie:
        sess.headers["Cookie"] = cookie
    try:
        sess.get(BASE_SITE, timeout=15)
    except Exception as e:
        print(f"[워밍업] 홈페이지 GET 실패 (계속 진행): {e}")
    return sess

def _get_json(sess, url, params, where, max_retries=3):
    last = None
    for attempt in range(1, max_retries + 1):
        try:
            return _gf.fetch_json(sess, url, params, where=where)
        except _gf.BlockedError as e:
            raise BrowserBlockedError(str(e)) from e
        except BrowserBlockedError:
            raise
        except Exception as e:
            last = e
            print(f"[{where}] 시도 {attempt}/{max_retries} 실패: {e}")
            time.sleep(2 * attempt)
    raise RuntimeError(f"[{where}] {max_retries}회 재시도 후에도 실패: {last}")

def _fetch_via_playwright(url, params):
    import ggendb_fetch
    try:
        return ggendb_fetch._BROWSER.fetch_json(url, params)
    except ggendb_fetch.BlockedError as e:
        raise BrowserBlockedError(str(e)) from e

def _fetch_via_playwright_old(url, params):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise BrowserBlockedError("Playwright가 없다. pip install playwright && playwright install chromium 후 --browser 로 다시 실행해라.") from e
    from urllib.parse import urlencode
    full = url + ("?" + urlencode(params) if params else "")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(user_agent=BROWSER_HEADERS["User-Agent"], locale="ko-KR")
        page.goto(BASE_SITE, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1500)
        data = page.evaluate("""async (u) => {
            const r = await fetch(u, {headers: {'Accept': 'application/json'}, credentials: 'include'});
            const t = await r.text();
            try { return {status: r.status, json: JSON.parse(t)}; }
            catch(e) { return {status: r.status, json: null, text: t.slice(0, 500)}; }
        }""", full)
        browser.close()
    if data.get("json") is None:
        raise BrowserBlockedError(f"[playwright] JSON이 아님 (HTTP {data.get('status')}): {str(data.get('text'))[:300]}")
    if _is_blocked_payload(data["json"]):
        raise BrowserBlockedError(f"[playwright] 브라우저로도 차단됨: {data['json']!r}")
    return data["json"]

import ggendb_fetch as _gf
USE_PLAYWRIGHT = _gf.mode() == "browser"
if USE_PLAYWRIGHT:
    print("[v50] --browser 모드: Playwright 실브라우저로 요청한다.")


def slim_stats(arr): return {s.get("name"): s.get("total") for s in arr} if arr else {}

# --- v49: 조건부 스탯(+알파) 보존 -------------------------------------
# slim_stats 는 total 만 남겨서 "+5,023" 같은 조건 가산분이 사라진다.
# 원본 스탯 항목의 name/total 외 모든 필드(가산분·조건 등)를 그대로 보존한다.
def slim_stats_detail(arr):
    """{스탯명: {"total":.., 그 외 원본 필드(가산/조건 등)...}} — 가산분이 없으면 total 만"""
    out = {}
    for s in arr or []:
        extra = {k: v for k, v in s.items() if k not in ("name", "total", "icon") and v not in (None, "", [], {})}
        out[s.get("name")] = {"total": s.get("total"), **extra}
    return out

def slim_lb_detail(lb_data, key):
    """lb_data 각 단계의 key(예: 'stats_with_cond','sp_stats_with_cond','ssp_stats_with_cond') 배열을 상세 형태로. 없으면 None"""
    out = []
    for i, stage in enumerate(lb_data or []):
        arr = stage.get(key)
        if not arr:
            return None
        out.append({"level": i, **slim_stats_detail(arr)})
    return out or None

def probe_raw_stats(kr):
    """한 번 돌려서 원본 스탯/한계돌파 필드 구조를 확인하는 용도"""
    print("kr.stats[0]      :", (kr.get("stats") or [None])[0])
    lb = (kr.get("lb_data") or [{}])
    print("lb_data[0] keys  :", list(lb[0].keys()))
    for k in lb[0]:
        if "stats" in k and lb[0][k]:
            print(f"  lb_data[0][{k}][:2]:", lb[0][k][:2])
    for a in kr.get("abilities", [])[:3]:
        print("ability keys     :", list(a.keys()), "| detail0:", (a.get("details") or [None])[0])
def slim_lb(lb_data):
    out=[]
    for i, stage in enumerate(lb_data or []):
        base = stage.get("stats_no_cond") or []
        out.append({"level": i, **slim_stats(base)})
    return out

def map_shape_id_from_weapon(w):
    """build_map_dict.py 와 동일한 id 생성 로직"""
    import hashlib, json as _json
    def _canon(coords):
        items = sorted(_json.dumps(c, sort_keys=True, ensure_ascii=False) for c in (coords or []))
        return "[" + ",".join(items) + "]"
    shoot = bool(w.get("shooting_coords"))
    body = "|".join([
        str(w.get("map_range_type")), str(bool(w.get("is_dash"))), str(bool(w.get("map_dash_dual_wide"))),
        str(bool(w.get("map_single_pou"))), _canon(w.get("map_coords")), _canon(w.get("shooting_coords")),
        _canon(w.get("map_dash_dual_end_coords")),
    ])
    h = hashlib.md5(body.encode("utf-8")).hexdigest()[:6]
    n = len(w.get("map_coords") or [])
    return f"{w.get('map_range_type')}{'S' if shoot else ''}-{n}-{h}"

# --- Map shape dict & icons ---
def load_map_shape_dict():
    for p in [MAP_SHAPE_DICT_PATH, MAP_SHAPE_DICT_ALT, Path("/mnt/data/Map-Shape-Dict-W-Corrected.json"), Path("/mnt/data/Map-Shape-Dict-W-Corrected.json".replace("Map-", "map-"))]:
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except:
                pass
    print("Map-Shape-Dict-W-Corrected.json 못 찾음 - 빈 dict로 진행")
    return {}

MAP_SHAPE_DICT = load_map_shape_dict()

MAP_TYPE_ICONS = {
  "正面1×1": "https://appmedia.jp/wp-content/uploads/2026/08/145614_tprkl.webp",
  "直線1×5": "https://appmedia.jp/wp-content/uploads/2025/03/140629_9rwm8.webp",
  "直線1×6": "https://appmedia.jp/wp-content/uploads/2025/01/130527_as9ey.webp",
  "直線1×7": "https://appmedia.jp/wp-content/uploads/2025/10/190707_acusb.webp",
  "直線2×5": "https://appmedia.jp/wp-content/uploads/2025/01/131818_3xc6v.webp",
  "直線3×2": "https://appmedia.jp/wp-content/uploads/2025/10/172340_5ugnc.webp",
  "直線3×3": "https://appmedia.jp/wp-content/uploads/2026/04/125352_xrqj5.webp",
  "直線3×5": "https://appmedia.jp/wp-content/uploads/2025/01/130913_oj15z.webp",
  "直線3×6": "https://appmedia.jp/wp-content/uploads/2025/08/154541_bl9x0.webp",
  "直線4×5": "https://appmedia.jp/wp-content/uploads/2025/05/134720_pebrx.webp",
  "直線4×6": "https://appmedia.jp/wp-content/uploads/2026/03/131541_16xvd.webp",
  "W直1×5": "https://appmedia.jp/wp-content/uploads/2026/04/192840_cz94m.webp",
  "W直2×6": "https://appmedia.jp/wp-content/uploads/2026/01/123019_5cf62.webp",
  "W直VSBR": "https://appmedia.jp/wp-content/uploads/2026/06/121716_k0v73.webp",
  "山形4": "https://appmedia.jp/wp-content/uploads/2026/04/124216_8rhxw.webp",
  "扇形4": "https://appmedia.jp/wp-content/uploads/2025/01/130300_9zmra.webp",
  "大扇形4": "https://appmedia.jp/wp-content/uploads/2025/01/130732_l1m25.webp",
  "範囲3": "https://appmedia.jp/wp-content/uploads/2025/01/133615_o8gcx.webp",
  "範囲4": "https://appmedia.jp/wp-content/uploads/2025/01/131306_7lxqn.webp",
  "大範囲4": "https://appmedia.jp/wp-content/uploads/2025/01/132526_2ya93.webp",
  "ギャン": "https://appmedia.jp/wp-content/uploads/2025/08/171915_9imwr.webp",
  "移動1×4": "https://appmedia.jp/wp-content/uploads/2025/08/171916_yf6cq.webp",
  "移動2×4": "https://ggene.dothome.co.kr/img/map1.jpg",
  "移動3×4": "https://appmedia.jp/wp-content/uploads/2025/01/132314_vl9h1.webp",
  "移動4×4": "https://appmedia.jp/wp-content/uploads/2025/05/122746_zpq28.webp",
  "移動光の翼": "https://appmedia.jp/wp-content/uploads/2026/09/122204_r5a46.webp",
  "狙撃1(2-3)": "https://appmedia.jp/wp-content/uploads/2026/05/161243_y2zx1.webp",
  "狙撃1(1-4)": "https://appmedia.jp/wp-content/uploads/2026/05/161401_u57hy.webp",
  "狙撃1(3-4)": "https://appmedia.jp/wp-content/uploads/2025/01/132002_ebrxy.webp",
  "狙撃1(2-5)": "https://appmedia.jp/wp-content/uploads/2026/06/132833_x58uo.webp",
  "狙撃1(3-5)": "https://appmedia.jp/wp-content/uploads/2026/07/123812_nj37y.webp",
  "狙撃1(4-5)": "https://appmedia.jp/wp-content/uploads/2026/04/160256_5l9p4.webp",
  "狙撃2(2-3)": "https://appmedia.jp/wp-content/uploads/2025/08/171915_g07jf.webp",
  "狙撃2(3-4)": "https://appmedia.jp/wp-content/uploads/2025/11/130202_efns3.webp",
  "狙撃3(3-4)": "https://appmedia.jp/wp-content/uploads/2025/12/194954_rfdgs.webp",
  "狙撃3(3-5)": "https://appmedia.jp/wp-content/uploads/2026/05/123753_3gcox.webp",
  "狙撃4(4-4)": "https://appmedia.jp/wp-content/uploads/2025/08/171915_1j2bn.webp",
  "大狙撃3(3-4)": "https://appmedia.jp/wp-content/uploads/2026/08/130538_wsija.webp",
  "LOVE": "https://appmedia.jp/wp-content/uploads/2025/03/160506_lspmr.webp",
  "TWC": "https://appmedia.jp/wp-content/uploads/2026/08/125533_zecjb.webp"
}

# --- v46: W直1×5 대응 ---
# 실제 맵좌표 기반으로 추정한 W直1×5 ID: 3-10-53c6f4 (x=-1,1 / y=1..5, gap=2, 대칭형)
# 기존 dict에 없어도 좌표 패턴으로 자동 분류되도록 fallback을 둔다.
UNKNOWN_SHAPES = []  # {"id": shapeId, "name": weaponName, "coords": ...}
INFERRED_W15 = []    # W直1×5로 추론된 무장들

def infer_map_type_from_coords(w):
    """dict에 없는 형상을 좌표 패턴으로 추론. W直1×5 / 직선계열을 우선 처리."""
    if not w.get("is_map"):
        return None
    coords = w.get("map_coords") or []
    if not coords:
        return None
    n = len(coords)
    mrt = w.get("map_range_type")
    xs = [c.get("x", 0) for c in coords]
    ys = [c.get("y", 0) for c in coords]
    distinct_x = sorted(set(xs))
    distinct_y = sorted(set(ys))

    # weapon name 기반 강제 매칭 (리본즈 캐논)
    wname = (w.get("name") or "").lower()
    if n == 10 and mrt == 3:
        if any(k in wname for k in ["리본즈 캐논", "리본즈캐논", "리본즈", "reborn", "リボーンズ"]):
            # 리본즈 캐논은 W직선 1x5로 고정
            if "캐논" in wname or "cannon" in wname or "キャノン" in wname or "reborn" in wname:
                return "W直1×5"

    if mrt == 3:
        if n == 10 and len(distinct_x) == 2 and len(distinct_y) == 5:
            gap = abs(distinct_x[1] - distinct_x[0])
            if gap >= 2:
                return "W直1×5"
            elif gap == 1:
                return "直線2×5"
        if n == 5 and len(distinct_x) == 1 and len(distinct_y) == 5:
            return "直線1×5"
        if n == 24 and len(distinct_x) == 4:
            # W直2×6은 2×6 블록 2개가 gap 2로 분리된 패턴 (x=-2,-1,1,2)
            return "W直2×6"
        if n == 14:
            # W直VSBR은 14셀, 기존 dict에도 있지만 fallback
            # 좌표가 2개 라인으로 갈라지는 형태면 W직으로 간주
            if len(distinct_x) >= 2:
                return "W直VSBR"
    return None


def fetch_list_all(lang="KR", per_page=100):
    # v50: 차단 페이로드를 rows=[]로 착각하지 않음. 차단이면 즉시 중단 (빈 파일 쓰기 방지). 무한 루프 제거.
    all_rows=[]; page=1; total_pages=None; sess=_new_session()
    while True:
        params={"lang":lang,"page":page,"per_page":per_page,"sort":"rarity","dir":"desc","q":"","grid_skills":1}
        if USE_PLAYWRIGHT:
            data=_fetch_via_playwright(BASE_LIST, params)
        else:
            data=_get_json(sess, BASE_LIST, params, where=f"list p{page}")
        if total_pages is None:
            total_pages=data.get("total_pages",1); print(f"[{lang}] total {data.get('total')} pages {total_pages}")
        rows=data.get("rows",[])
        if not isinstance(rows, list):
            raise RuntimeError(f"[{lang}] page {page} rows가 리스트가 아님: {type(rows)} / {str(data)[:300]}")
        if not rows: break
        all_rows.extend(rows)
        if page>=total_pages: break
        page+=1; time.sleep(0.2)
    return all_rows

def fetch_detail(uid, lang, sess):
    url=f"{BASE_DETAIL}/{uid}"
    # v50: 404만 None. browser_required는 절대 None/에러dict로 삼키지 않고 위로 던진다.
    for attempt in range(3):
        try:
            if USE_PLAYWRIGHT:
                return _fetch_via_playwright(url, {"lang": lang})
            return _gf.fetch_json(sess, url, {"lang": lang}, where=f"detail {uid}")
        except _gf.BlockedError as e:
            raise BrowserBlockedError(str(e)) from e
        except BrowserBlockedError:
            raise
        except Exception as e:
            print(f"[detail {uid}] 시도 {attempt+1}/3 실패: {e}")
            time.sleep(1 * (attempt + 1))
    return None

def fetch_all_details(id_list, lang, save_path, existing=None):
    sess=_new_session(); result=existing or {}
    todo=[i for i in id_list if i not in result]
    print(f"[{lang}] 상세 {len(todo)}개 남음 (이미 {len(result)}개 있음)")
    for idx, uid in enumerate(tqdm(todo, desc=f"{lang}")):
        d=fetch_detail(uid, lang, sess)
        if d: result[uid]=d
        if idx%50==0 and save_path:
            save_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            time.sleep(0.3)
        else: time.sleep(0.12)
    if save_path: save_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result

import re
from collections import defaultdict

# =====================================================================
# 문구 보정
# =====================================================================
TEXT_FIXES = [(re.compile(r"(?<=[A-Za-z])效果"), " 효과"),   # "Custom Core效果" -> "Custom Core 효과"
              (re.compile(r"效果"), "효과")]                  # 커스텀 코어 문구 등에 섞인 일본어 한자
MECH_DESC_FIX = {                        # KR 응답인데 번역이 없어 중국어 번체로 내려오는 설명
    "以2x2的尺寸在戰場上出擊。": "2x2 크기로 전장에 출격합니다.",
}
_HANGUL = re.compile(r"[가-힯]")
_HANZI = re.compile(r"[一-鿿]")
UNTRANSLATED = set()                     # 보정 후에도 한자만 남은 문구 (실행 끝에 출력)

def fix_text(s):
    if not isinstance(s, str):
        return s
    for rx, rep in TEXT_FIXES:
        s = rx.sub(rep, s)
    return s

def fix_mech_desc(s):
    if not isinstance(s, str):
        return s
    if s in MECH_DESC_FIX:
        return MECH_DESC_FIX[s]
    s = fix_text(s)
    if _HANZI.search(s) and not _HANGUL.search(s):
        UNTRANSLATED.add(s)
    return s

# =====================================================================
# 입수처
# =====================================================================
ACQUISITION = {"1": "가챠", "2": "개발", "3": "배포"}
UNKNOWN_ROUTES = set()

def slim_acquisition(kr):
    route = str(kr.get("acquisition_route") or "")
    if route and route not in ACQUISITION:
        UNKNOWN_ROUTES.add(route)
    return {"route": route or None, "label": ACQUISITION.get(route)}

# =====================================================================
# 무장 효과 태그 (traits 문장 -> 한국어 태그)
#   - 조건부("전투를 실행하는 적이 '...' 태그를 포함하면") 문장은 '태그 특효'만 부여
# =====================================================================
_N = r"[\d.]+"
EFFECT_RULES = [
    (r"선제 공격", "선제공격"),
    (r"절대 명중", "절대 명중"),
    (r"무장 속성 대미지 감소 무효", "속성 대미지 감소 무효"),
    (rf"'공격력 {_N}% 감소'", "공격력 감소"),
    (rf"'방어력 {_N}% 감소'", "방어력 감소"),
    (rf"적의 방어력을 {_N}% 감소시킨 상태로 공격", "방어력 감소"),
    (rf"'명중률 {_N}% 감소'", "명중률 감소"),
    (rf"'기동력 {_N}% 감소'", "기동력 감소"),
    (rf"'이동력 {_N} 감소'", "이동력 감소"),
    (rf"'빔 무장으로 받는 대미지 {_N}% 상승'", "빔 피격 상승"),
    (rf"'물리 무장으로 받는 대미지 {_N}% 상승'", "물리 피격 상승"),
    (rf"'특수 무장으로 받는 대미지 {_N}% 상승'", "특수 피격 상승"),
    (rf"크리티컬 대미지가 {_N}% 상승", "크리티컬 대미지 상승"),
    (rf"'빔 무장 POWER {_N}% 감소'", "빔 POWER 감소"),
    (rf"'물리 무장 POWER {_N}% 감소'", "물리 POWER 감소"),
    (rf"'특수 무장 POWER {_N}% 감소'", "특수 POWER 감소"),
    (r"남은 HP가 많을수록 무장 POWER", "HP 많을수록 POWER 상승"),
    (r"남은 HP가 적을수록 무장 POWER", "HP 적을수록 POWER 상승"),
    (r"적과 가까울수록 무장 POWER", "근거리 POWER 상승"),
    (r"적과 멀수록 무장 POWER", "원거리 POWER 상승"),
    (r"MP가 많을수록 무장 POWER", "MP 많을수록 POWER 상승"),
    (r"EN가 많을수록 무장 POWER", "EN 많을수록 POWER 상승"),
    (rf"명중한 적의 MP가 {_N} 감소", "MP 감소"),
    (rf"최대 사정거리가 {_N} 감소", "사정거리 감소"),
    (r"사용 후 이동 가능", "사용 후 이동"),
    (r"자신의 HP를 회복", "HP 회복"),
    (r"적의 EN에 대미지|자신의 EN를 회복", "EN 흡수"),
    (r"명중 시 찬스 스텝", "찬스 스텝"),
    (r"명중률 고정", "명중률 고정"),
    (rf"최대 {_N}곳까지 지정", "다중 지정"),
]
EFFECT_RULES = [(re.compile(p), tag) for p, tag in EFFECT_RULES]
RESTRICTION_RULES = [
    (re.compile(rf"MP를 {_N} 상승"), "아군 MP 상승"),
    (re.compile(rf"HP를 {_N}% 회복"), "HP 회복"),
]
TAG_COND = "태그를 포함하면"
# 수치(%)를 뽑아 max_effect_percent 에 반영할 태그 (구형 percentKeywords 와 동일한 성격)
PERCENT_TAGS = {
    "공격력 감소", "방어력 감소", "기동력 감소", "명중률 감소",
    "빔 피격 상승", "물리 피격 상승", "특수 피격 상승", "크리티컬 대미지 상승",
    "빔 POWER 감소", "물리 POWER 감소", "특수 POWER 감소",
    "HP 많을수록 POWER 상승", "HP 적을수록 POWER 상승", "근거리 POWER 상승",
    "원거리 POWER 상승", "MP 많을수록 POWER 상승", "EN 많을수록 POWER 상승",
}
_PCT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
UNMAPPED_TRAITS = set()

def effects_from_trait(t):
    """trait 문장 하나 -> [(tag, percent|None)]"""
    out = []
    head = t
    cond = TAG_COND in t
    if cond:
        head = t.split("전투를 실행하는 적이")[0]
    for rx, tag in EFFECT_RULES:
        if rx.search(head):
            pct = None
            if tag in PERCENT_TAGS:
                m = _PCT.search(head)
                if m:
                    v = float(m.group(1))
                    pct = int(v) if v.is_integer() else v
            out.append((tag, pct))
    if cond:
        out.append(("태그 특효", None))
    if not out:
        UNMAPPED_TRAITS.add(t)
    return out

def build_effects(traits, restrictions):
    detail, seen = [], set()
    for t in traits or []:
        for tag, pct in effects_from_trait(t):
            detail.append({"tag": tag, "percent": pct})
            seen.add(tag)
    for r in restrictions or []:
        for rx, tag in RESTRICTION_RULES:
            if rx.search(r) and tag not in seen:
                detail.append({"tag": tag, "percent": None})
                seen.add(tag)
    tags = []
    for d in detail:
        if d["tag"] not in tags:
            tags.append(d["tag"])
    pcts = [d["percent"] for d in detail if d["percent"] is not None]
    return tags, detail, (max(pcts) if pcts else 0)

# =====================================================================
# 슬림 변환
# =====================================================================
def slim_lb_ssp(lb_data):
    """한계돌파 단계별 SSP 후 스탯. 없으면 None"""
    out = []
    for i, stage in enumerate(lb_data or []):
        arr = stage.get("ssp_stats_no_cond")
        if not arr:
            return None
        out.append({"level": i, **slim_stats(arr)})
    return out or None

def slim_lb_sp(lb_data):
    """한계돌파 단계별 SP 스탯 (원본 sp_stats_no_cond). 없으면 None"""
    out = []
    for i, stage in enumerate(lb_data or []):
        arr = stage.get("sp_stats_no_cond")
        if not arr:
            return None
        out.append({"level": i, **slim_stats(arr)})
    return out or None

_ATTR_KO = {"빔": "빔", "Physical": "물리", "Special": "특수"}

def weapon_elements(w):
    """속성(빔/물리/특수) + 공격 타입(격투/사격/각성) -> 한국어 elements"""
    els = []
    for a in str(w.get("attribute") or "").split("/"):
        a = a.strip()
        if a:
            els.append(_ATTR_KO.get(a, a))
    for t in w.get("attack_types") or []:
        label = t.get("label")
        if label and label not in els:
            els.append(label)
    return els

UNKNOWN_SSP_BONUS_KEYS = {}   # ssp_*_bonus 중 코드가 모르는 키 (이름 -> 등장 횟수) : 리포트로 확인

_KNOWN_BONUS = {"ssp_power_bonus", "ssp_range_bonus", "ssp_ammo_bonus"}

def _num(v):
    try:
        return float(v) if v is not None and v != "" else None
    except (TypeError, ValueError):
        return None

def _add(base, bonus):
    """base + bonus. base 가 숫자가 아니면 그대로 둔다. 정수면 정수로 돌려준다."""
    b, d = _num(base), _num(bonus)
    if b is None or not d:
        return base
    r = b + d
    return int(r) if r == int(r) else r

def ssp_bonus_final(w):
    """SSP 보너스(+사거리 / +POWER / +탄수 / 그 외 ssp_*_bonus)를 반영한 최종 수치.
       반환: (bonus dict, final dict) — 보너스가 하나도 없으면 (None, None)"""
    bonus = {}
    for k, v in w.items():
        if k.startswith("ssp_") and k.endswith("_bonus") and _num(v):
            bonus[k[4:-6]] = _num(v) if _num(v) != int(_num(v)) else int(_num(v))
            if k not in _KNOWN_BONUS:
                UNKNOWN_SSP_BONUS_KEYS[k] = UNKNOWN_SSP_BONUS_KEYS.get(k, 0) + 1
    if not bonus:
        return None, None
    final = {
        "power": _add(w.get("power"), bonus.get("power")),
        "min_range": w.get("min_range"),
        "max_range": _add(w.get("max_range"), bonus.get("range")),
        "ammo": _add(w.get("ammo", 0), bonus.get("ammo")),
        "accuracy": _add(w.get("accuracy"), bonus.get("accuracy")),
        "critical": _add(w.get("critical"), bonus.get("critical")),
        "en_cost": _add(w.get("en_cost"), bonus.get("en") or bonus.get("en_cost")),
    }
    final["range"] = f"{final['min_range']}~{final['max_range']}"
    return bonus, final

# v53: 원본에 있는데 빠지던 항목. 기존 키는 그대로 두고 "추가"만 한다.
def keep(src, keys):
    return {k: src[k] for k in keys if src.get(k) not in (None, "", [], {})}

WEAPON_EXTRA = ["icon", "overlay", "icon_color", "ssp_icon_color", "ssp_icon", "levels",
                "map_supply", "map_can_use_after_move", "map_impact_point_max_select_count",
                "hp_recovery_rate", "en_recovery_rate", "mp_recovery", "is_shockwave_attack"]
UNIT_EXTRA = ["rarity_icon", "role_icon", "acquisition_icon", "special_icons", "koma_model",
              "limit_break_movie_id", "gacha_pull_movie_id", "is_large", "is_sd",
              "has_cond_stats", "has_cond_stats_ssp", "has_cond_weapon_range", "has_cond_weapon_range_ssp",
              "has_pilot_cond_passive", "cp_weapon_range_mods", "cp_weapon_range_mods_ssp",
              "pilot_weapon_effect_bonuses", "pilot_tag_weapon_stat_bonuses", "pilot_en_cost_reduction_pct",
              "weapon_passive_pct", "weapon_en_cost_increase_pct", "ability_passive_crit_dmg_pct",
              "unit_combat_count_atk", "unit_combat_count_atk_ssp",
              "unit_damage_taken_def", "unit_damage_taken_def_ssp",
              "unit_hp_atk_tiers", "unit_hp_atk_tiers_ssp"]

def slim_weapon(w):
    try:
        _sid = map_shape_id_from_weapon(w) if w.get("is_map") else None
    except Exception:
        _sid = None
    _mtype = MAP_SHAPE_DICT.get(_sid) if _sid else None

    # v46 fallback: dict에 없으면 좌표 패턴으로 추론 (W直1×5 대응)
    _inferred = None
    if not _mtype and w.get("is_map"):
        _inferred = infer_map_type_from_coords(w)
        if _inferred:
            _mtype = _inferred
            if _inferred == "W直1×5":
                INFERRED_W15.append({"id": w.get("id"), "name": w.get("name"), "_shapeId": _sid, "map_coords": w.get("map_coords")})

    _icon = MAP_TYPE_ICONS.get(_mtype) if _mtype else None

    # unknown shape 로깅 (나중에 dict에 추가할 수 있도록)
    if w.get("is_map") and not _mtype and _sid:
        UNKNOWN_SHAPES.append({"_shapeId": _sid, "name": w.get("name"), "id": w.get("id"),
                               "map_range_type": w.get("map_range_type"), "n": len(w.get("map_coords") or []),
                               "map_coords": w.get("map_coords")})

    tags, detail, max_pct = build_effects(w.get("traits", []), w.get("usage_restrictions", []))
    cc = {
        "power_bonus": w.get("ssp_power_bonus", 0) or 0,
        "range_bonus": w.get("ssp_range_bonus", 0) or 0,
        "ammo_bonus": w.get("ssp_ammo_bonus", 0) or 0,
        "traits": [fix_text(t) for t in (w.get("ssp_traits") or [])],
    }
    has_cc = bool(cc["power_bonus"] or cc["range_bonus"] or cc["ammo_bonus"] or cc["traits"])
    _bonus, _final = ssp_bonus_final(w)
    if _final is not None:
        _final["traits_added"] = cc["traits"]

    return {
        **keep(w, WEAPON_EXTRA),
        "attack_type_icons": [t.get("icon") for t in (w.get("attack_types") or [])],
        "id": w.get("id"), "name": w.get("name"), "attribute": w.get("attribute"),
        "power": w.get("power"), "accuracy": w.get("accuracy"), "critical": w.get("critical"),
        "en_cost": w.get("en_cost"), "min_range": w.get("min_range"), "max_range": w.get("max_range"),
        "range": f"{w.get('min_range')}~{w.get('max_range')}",
        "is_map": w.get("is_map", False), "is_ex": w.get("is_ex", False),
        "is_ssp": bool(w.get("is_ssp_weapon", False)),
        "is_ult": bool(w.get("is_ult_weapon", False)),
        "is_preemptive": bool(w.get("is_preemptive", False)),
        "ammo": w.get("ammo", 0),
        "sort": w.get("sort"),
        "attack_types": [t.get("key") for t in (w.get("attack_types") or [])],
        "elements": weapon_elements(w),
        "traits": w.get("traits", []), "usage_restrictions": w.get("usage_restrictions", []),
        "effect_tags": tags, "effect_detail": detail, "max_effect_percent": max_pct,
        "custom_core": cc if has_cc else None,      # 원본 보너스 값 (표시용)
        "ssp_bonus": _bonus,                        # v48: {"power":+X,"range":+A,"ammo":+N,...}
        "ssp_final": _final,                        # v48: SSP 후 최종값 (보너스 합산). 없으면 None
        "ssp_replaces": None,                       # pair_ssp_weapons() 가 채움
        "ssp_added": False,
        "map_range_type": w.get("map_range_type"),
        "is_dash": w.get("is_dash", False),
        "map_dash_dual_wide": w.get("map_dash_dual_wide", False),
        "map_single_pou": w.get("map_single_pou", False),
        "map_coords": w.get("map_coords", []),
        "shooting_coords": w.get("shooting_coords", []),
        "map_dash_dual_end_coords": w.get("map_dash_dual_end_coords", []),
        "_shapeId": _sid,
        "_mapType": _mtype,
        "_mapIcon": _icon,
    }

def _ab_text(a): return " / ".join([d.get("text", "") for d in a.get("details", [])])

def slim_ability(a):
    rep = a.get("ssp_replacement")
    return {
        "id": a.get("id"), "name": a.get("name") or a.get("display_name"),
        "text": _ab_text(a),
        "icon": a.get("icon"),
        "details": a.get("details", []),          # 문장별 적용 조건(conditions / condition_groups)
        "ssp_only": bool(a.get("ssp_only", False)),
        "ssp_replacement": ({"id": rep.get("id"), "name": rep.get("name") or rep.get("display_name"),
                             "text": _ab_text(rep),
                             "icon": rep.get("icon"), "details": rep.get("details", [])} if rep else None),
    }

def ability_phases(abilities):
    """SSP 전/후 어빌리티.
       before: ssp_only 제외, 원래 내용
       after : ssp_replacement 가 있으면 교체, ssp_only 는 추가. ssp_tag = "up"(강화) / "new"(추가)"""
    before, after = [], []
    for a in abilities:
        base = {k: a[k] for k in ("id", "name", "text", "icon", "details")}
        if a["ssp_only"]:
            after.append({**base, "ssp_tag": "new"})
        elif a["ssp_replacement"]:
            before.append(base)
            after.append({**a["ssp_replacement"], "ssp_tag": "up"})
        else:
            before.append(base)
            after.append(base)
    return {"before": before, "after": after}

def slim_mech(m):
    return {"name": m.get("name"), "description": fix_mech_desc(m.get("description")), "icon": m.get("icon")}

# v51: 유닛 스킬 (원본 최상위 "skills"). 슬림화 때 통째로 누락되던 항목.
#   ※ ult_alteration.skills (ULT 강화 해금 스킬)와는 별개.
def slim_unit_skill(sk):
    return {
        "id": sk.get("id"),
        "name": sk.get("name"),
        "icon": sk.get("icon"),
        "text": "\n".join(sk.get("details") or []),
        **keep(sk, ["multi_target_type_index", "multi_target_range_min", "multi_target_range_max", "multi_target_count"]),
        "usage_limit": sk.get("usage_limit") or 0,    # 1 배틀당 사용 횟수
        "duration": sk.get("duration") or 0,
        "is_sp": bool(sk.get("is_sp", False)),
        "traits": [{"name": t.get("name"), "desc": t.get("desc"), "value": t.get("trait_value"),
                    "weapon_attrs": t.get("active_weapon_attrs") or []}
                   for t in sk.get("traits", []) or []],
    }

def slim_recommend_character(rc):
    """연결(추천) 캐릭터: 표시에 필요한 id / 한정 여부 / 이름 / 썸네일만 남긴다."""
    if not rc or not isinstance(rc, dict):
        return None
    return {
        "id": rc.get("id"),
        "is_limited_time": bool(rc.get("is_limited_time", False)),
        "name": rc.get("name"),
        "thum": rc.get("thum"),
        **keep(rc, ["rarity", "rarity_icon", "role", "role_icon"]),
    }

def slim_terrain(arr): return {t.get("name"): t.get("level") for t in arr} if arr else {}

def slim_ssp_materials(sm):
    if not sm:
        return {"unlock": [], "custom_core": []}
    return {
        "unlock": [{"name": u.get("name"), "count": u.get("count")} for u in sm.get("unlock", [])],
        "custom_core": [{"level": c.get("level"),
                         "name": (c.get("material") or {}).get("name"),
                         "count": (c.get("material") or {}).get("count"),
                         "release_point": c.get("release_point")} for c in sm.get("custom_core", [])],
    }

# =====================================================================
# SSP 무장 교체 매칭
# =====================================================================
_SSP_SUFFIX = re.compile(r"\s*SSP\s*$")
_NORM = re.compile(r"[^0-9a-z\uac00-\ud7af]")
UNMATCHED_SSP = []
UNMATCHED_DETAIL = []   # 매칭 실패 진단용 (ssp_unmatched.json 으로 저장)
ADDED_SSP_MAP = []   # 짝 없는 SSP 맵병기 (추가 무장으로 취급)

# 이름만으로 못 찾는 SSP 무장은 여기에 직접 지정: {SSP무장 id: 대체되는 일반 무장 id}
#   (예: '베스바 SSP' 처럼 일반판과 이름이 전혀 다른 경우. 게임에서 확인 후 채우면 된다)
SSP_REPLACE_OVERRIDE = {}

def _brief(w):
    return {k: w.get(k) for k in ("id", "name", "attribute", "min_range", "max_range", "power", "is_map", "attack_types")}

def _norm_name(s):
    """띄어쓰기/괄호/따옴표 표기 차이 제거 ('택티컬 암즈 (개틀링 폼)' == '택티컬 암즈(개틀링 폼)')"""
    return _NORM.sub("", (s or "").lower())

def pair_ssp_weapons(ws, unit_id=None):
    """SSP 무장(is_ssp)은 일반 무장을 '교체'하지 않고 SSP 후에 '추가'되는 무장이다.
       -> before = 일반 무장만 / after = 일반 무장 + SSP 무장 (일반 무장은 절대 빠지지 않는다)
       ssp_replaces 는 항상 None, SSP 무장은 모두 ssp_added=True"""
    before, after = [], []
    for w in ws:
        w["ssp_replaces"] = None
        w["ssp_added"] = bool(w["is_ssp"])
        if not w["is_ssp"]:
            before.append(w["id"])
        after.append(w["id"])
    return before, after

# =====================================================================
# 유닛 후처리: ULT 묶음 / 변형 역참조
# =====================================================================
# =====================================================================
# ULT Alteration (얼티밋 강화: 단계별 보너스 스탯 / 미션 / 유닛 스킬 / 재료)
#   원본 상세 JSON 의 "ult_alteration" 을 표시에 필요한 것만 남겨 슬림화한다.
#   (level_curve / 미션 stage 상세 / 아이콘 프레임 등 부피 큰 것은 요약)
# =====================================================================
def slim_ult_alteration(raw):
    if not raw or not isinstance(raw, dict):
        return None
    prim = raw.get("primary_material") or {}
    missions = []
    for m in raw.get("missions", []) or []:
        stg = m.get("stage") or {}
        cs = m.get("challenge_stages") or []
        missions.append({
            "phase": m.get("phase"),
            "unlock_alt_lv": m.get("unlock_total_alt_lv"),
            "text": m.get("description"),
            "count": m.get("target_count"),
            "label": m.get("icon_name") or m.get("series_name") or m.get("challenge_series_name"),
            "icon": m.get("icon"),
            "open_stage": stg.get("name"),
            "challenge_stages": [{"name": s.get("name"), "is_hard": bool(s.get("is_hard"))} for s in cs] or None,
        })
    skills = []
    for s in raw.get("skills", []) or []:
        skills.append({
            "phase": s.get("phase"),
            "unlock_alt_lv": s.get("unlock_total_alt_lv"),
            "options": [{"name": o.get("name"),
                         "text": "\n".join(o.get("details") or []),
                         "icon": o.get("icon")} for o in s.get("options", []) or []],
        })
    return {
        "group_id": raw.get("group_id"),
        "ult_type_index": raw.get("ult_type_index"),
        "total_alt_lv_max": raw.get("total_alt_lv_max"),
        "max_add_stats": raw.get("max_add_stats") or {},
        "phases": [{"phase": p.get("phase"), "max_level": p.get("max_level"),
                    "growth_pct": p.get("growth_pct"), "unlock_alt_lv": p.get("unlock_total_alt_lv"),
                    "stats": p.get("stats") or {}} for p in raw.get("phases", []) or []],
        "primary_material": ({"name": prim.get("name"), "add_exp": prim.get("add_exp"), "icon": prim.get("icon")}
                             if prim else None),
        "available_materials": [{"name": x.get("name"), "add_exp": x.get("add_exp")}
                                for x in raw.get("available_materials", []) or []],
        "level_curve": [[x.get("level"), x.get("exp"), x.get("growth_pct")]
                        for x in raw.get("level_curve", []) or []],
        "missions": missions,
        "skills": skills,
        "weapons": [{"phase": w.get("phase"), "id": (w.get("weapon") or {}).get("id"),
                     "name": (w.get("weapon") or {}).get("name")} for w in raw.get("weapons", []) or []],
        "siblings": [{"id": x.get("id"), "name": x.get("name"), "thum": x.get("thum"),
                      "ult_type_index": x.get("ult_type_index")} for x in raw.get("siblings", []) or []],
    }

def attach_ult_groups(units):
    """ULT 기체: ID 앞 8자리가 묶음, 끝 두 자리 00/01/02 = 1/2/3단계.
       묶음 안에 is_ultimate 유닛이 하나라도 있을 때만 적용한다
       (일반 유닛도 앞 8자리가 같을 수 있으므로 is_ultimate 가 기준)."""
    by_prefix = defaultdict(list)
    for u in units:
        by_prefix[u["id"][:8]].append(u)
    groups = 0
    for prefix, members in by_prefix.items():
        if not any(m["is_ultimate"] for m in members):
            continue
        stage_units = sorted([m for m in members if m["id"][8:] in ("00", "01", "02")],
                             key=lambda m: m["id"])
        if len(stage_units) < 2:
            continue
        ids = [m["id"] for m in stage_units]
        for m in stage_units:
            m["ult"] = {"group": prefix, "stage": int(m["id"][8:]) + 1, "stages": ids,
                        "final": m["id"] == ids[-1]}
        groups += 1
    return groups

def attach_transform_links(units):
    by_id = {u["id"]: u for u in units}
    for u in units:
        p = u.get("transform_partner_id")
        if p and p in by_id and not by_id[p].get("transform_partner_id"):
            by_id[p]["transform_of"] = u["id"]
        elif p and p in by_id:
            by_id[p].setdefault("transform_of", u["id"])

# =====================================================================
# 수집 보조 (변형 유닛 목록)
# =====================================================================
def fetch_alt_rows(lang="KR"):
    """목록 응답의 transform_alt_browse_rows (변형 유닛 ID 목록) 를 받아온다."""
    sess = _new_session()
    params = {"lang": lang, "page": 1, "per_page": 1, "sort": "rarity", "dir": "desc", "q": "", "grid_skills": 1}
    # v50: 에러 dict의 .get()이 []를 돌려줘서 변형이 0개로 보이는 문제를 막음. 차단은 예외로.
    if USE_PLAYWRIGHT:
        data = _fetch_via_playwright(BASE_LIST, params)
    else:
        data = _get_json(sess, BASE_LIST, params, where="alt_rows")
    rows = data.get("transform_alt_browse_rows", [])
    if not isinstance(rows, list):
        raise RuntimeError(f"alt_rows가 리스트가 아님: {str(data)[:300]}")
    return rows

def collect_partner_ids(details, known):
    """상세에서 transform_partner_id 로 참조되지만 아직 받지 않은 ID"""
    out = []
    for d in details.values():
        p = d.get("transform_partner_id")
        if p and p not in details and p not in known and p not in out:
            out.append(p)
    return out

# =====================================================================
# 유닛 슬림 빌드
# =====================================================================
def slim_unit(kr):
    weapons = [slim_weapon(w) for w in kr.get("weapons", [])]
    before_ids, after_ids = pair_ssp_weapons(weapons, kr.get("id"))
    has_ssp = bool(kr.get("has_sp")) or any(w["is_ssp"] for w in weapons)

    stats = slim_stats(kr.get("stats", []))
    lb = kr.get("lb_data", [])
    has_sp = bool(kr.get("has_sp"))
    lb_sp = slim_lb_sp(lb) if has_sp else None
    sp_stats = ({k: v for k, v in lb_sp[-1].items() if k != "level"} if lb_sp else None)
    lb_ssp = slim_lb_ssp(lb) if has_ssp else None
    ssp_stats = ({k: v for k, v in lb_ssp[-1].items() if k != "level"} if lb_ssp else None)

    abilities = [slim_ability(a) for a in kr.get("abilities", [])]
    by_id = {w["id"]: w for w in weapons}
    terr = slim_terrain(kr.get("terrain", []))
    terr_ssp = slim_terrain(kr.get("terrain_ssp", [])) if has_ssp else dict(terr)

    return {
        **keep(kr, UNIT_EXTRA),
        "tags_detail": kr.get("tags", []),       # id/type 포함
        "series_detail": kr.get("series", []),   # id/시리즈 로고 포함
        "id": kr.get("id"), "name": kr.get("name"), "model": kr.get("model"),
        "rarity": kr.get("rarity"), "role": kr.get("role"),
        "thum": kr.get("thum"), "portrait": kr.get("portrait"),
        "acquisition": slim_acquisition(kr),
        "is_limited": bool(kr.get("is_limited_time", False)),
        "is_ultimate": bool(kr.get("is_ultimate", False)),
        "ult_alteration": slim_ult_alteration(kr.get("ult_alteration")),
        "is_transform_alternate": bool(kr.get("is_transform_alternate", False)),
        "transform_partner_id": kr.get("transform_partner_id") or None,
        "has_sp": has_sp,
        "has_ssp": has_ssp,
        "stats": stats,                                                     # 논SP (원본 stats_no_cond 와 동일)
        "sp_stats": sp_stats,                                               # v52: SP (has_sp 일 때만)
        "ssp_stats": ssp_stats,
        "lb_stats": slim_lb(lb),
        "lb_sp_stats": lb_sp,                                               # v52
        "lb_ssp_stats": lb_ssp,
        "stats_detail": slim_stats_detail(kr.get("stats", [])),            # v49: 가산분 포함
        "lb_stats_detail": slim_lb_detail(lb, "stats_with_cond"),            # v49 -> v52: 키 이름 수정
        "lb_sp_stats_detail": slim_lb_detail(lb, "sp_stats_with_cond") if has_sp else None,   # v52
        "lb_ssp_stats_detail": slim_lb_detail(lb, "ssp_stats_with_cond") if has_ssp else None,
        "movement": {"before": stats.get("Move"),
                     "after": (ssp_stats or stats).get("Move")},
        "weapons": weapons,
        "weapon_sets": {"before": before_ids, "after": after_ids},
        "abilities": abilities,
        "abilities_ssp": ability_phases(abilities),
        "mechanisms": [slim_mech(m) for m in kr.get("mechanisms", [])],
        "unit_skills": [slim_unit_skill(x) for x in kr.get("skills", []) or []],   # v51
        "tags": [t.get("name") for t in kr.get("tags", [])],
        "terrain": terr,
        "terrain_ssp": terr_ssp,
        "terrain_ssp_changed": [t.get("name") for t in kr.get("terrain_ssp", []) if t.get("ssp_enhanced")] if has_ssp else [],
        "series": [s.get("name") for s in kr.get("series", [])],
        "recommend_character": slim_recommend_character(kr.get("recommend_character")),
        "map_weapon": any(w.get("is_map") for w in kr.get("weapons", [])),
        "map_weapon_ssp": {
            "before": any(by_id[i]["is_map"] for i in before_ids),
            "after": any(by_id[i]["is_map"] for i in after_ids),
        },
        "ssp": slim_ssp_materials(kr.get("ssp_materials")) if has_ssp else {"unlock": [], "custom_core": []},
    }

def build_slim(kr_details, ja_details):
    auto_dict = {"units": {}, "weapons": {}, "ability_terms": {}}
    slim_units = []
    for uid, kr in kr_details.items():
        ja = ja_details.get(uid, {})
        if ja.get("name") and kr.get("name") and ja["name"] != kr["name"]: auto_dict["units"][ja["name"]] = kr["name"]
        for kw, jw in zip(kr.get("weapons", []), ja.get("weapons", [])):
            if jw.get("name") and kw.get("name") and jw["name"] != kw["name"]: auto_dict["weapons"][jw["name"]] = kw["name"]
            for kt, jt in zip(kw.get("traits", []), jw.get("traits", [])):
                if jt and kt and jt != kt: auto_dict["ability_terms"][jt] = kt
        for ka, ja_ in zip(kr.get("abilities", []), ja.get("abilities", [])):
            if ja_.get("name") and ka.get("name"): auto_dict["ability_terms"][ja_["name"]] = ka["name"]
            for kd, jd in zip([d.get("text", "") for d in ka.get("details", [])], [d.get("text", "") for d in ja_.get("details", [])]):
                if jd and kd and jd != kd: auto_dict["ability_terms"][jd] = kd
        for km, jm in zip(kr.get("mechanisms", []), ja.get("mechanisms", [])):
            if jm.get("name") and km.get("name"): auto_dict["ability_terms"][jm["name"]] = km["name"]

        slim_units.append(slim_unit(kr))

    n_ult = attach_ult_groups(slim_units)
    attach_transform_links(slim_units)
    return auto_dict, slim_units, n_ult

def print_report(slim_units, n_ult):
    print("──────── v47 검증 리포트 (W直1×5 대응) ────────")
    print(f"유닛 {len(slim_units)}개 / SSP 대상 {sum(u['has_ssp'] for u in slim_units)}개 / ULT 묶음 {n_ult}개")
    print(f"SP 대상 {sum(u['has_sp'] for u in slim_units)}개 / sp_stats 수집 {sum(1 for u in slim_units if u.get('sp_stats'))}개 / 조건부 상세 lb_stats_detail {sum(1 for u in slim_units if u.get('lb_stats_detail'))}개")
    print(f"유닛 스킬 수집 {sum(1 for u in slim_units if u.get('unit_skills'))}기")
    print(f"ULT Alteration 수집 {sum(1 for u in slim_units if u.get('ult_alteration'))}/{sum(u['is_ultimate'] for u in slim_units)}기")
    print(f"변형 유닛 {sum(u['is_transform_alternate'] for u in slim_units)}개 / 변형 연결 {sum(1 for u in slim_units if u.get('transform_partner_id'))}개")
    acq = defaultdict(int)
    for u in slim_units: acq[u["acquisition"]["label"]] += 1
    print("입수처:", dict(acq))
    print(f"한정 {sum(u['is_limited'] for u in slim_units)}개")
    print(f"연결 캐릭터 보유 {sum(1 for u in slim_units if u.get('recommend_character'))}기")
    print(f"SSP 맵병기(짝 없음, 추가 무장 처리) {len(ADDED_SSP_MAP)}건")
    print(f"SSP 교체 매칭 실패(일반 무장) {len(UNMATCHED_SSP)}건", UNMATCHED_SSP[:10])
    print(f"미분류 trait {len(UNMAPPED_TRAITS)}종", list(UNMAPPED_TRAITS)[:5])
    print(f"알 수 없는 입수 코드 {sorted(UNKNOWN_ROUTES)}")
    print(f"번역 안 된 한자 문구 {len(UNTRANSLATED)}종", list(UNTRANSLATED)[:3])
    print(f"W直1×5 추론 성공 {len(INFERRED_W15)}건", INFERRED_W15[:5])
    print(f"미분류 맵 형상 {len(UNKNOWN_SHAPES)}건", UNKNOWN_SHAPES[:5])
    nb = sum(1 for u in slim_units for w in u["weapons"] if w.get("ssp_final"))
    print(f"SSP 보너스 반영 무장 {nb}건 / 처음 보는 ssp_*_bonus 키: {UNKNOWN_SSP_BONUS_KEYS}")

# v50: 차단 시 조용히 빈 파일 쓰고 끝내지 않도록 전역 예외 훅
def _v50_excepthook(exc_type, exc, tb):
    if issubclass(exc_type, BrowserBlockedError):
        print("\n" + "="*72)
        print("⛔ GGenDB가 브라우저 요청만 허용하고 있다 (browser_required).")
        print("빈 데이터로 파싱을 계속하지 않고 여기서 중단한다.")
        print("="*72)
        print(exc)
        print("\n해결법 (하나만 하면 됨):")
        print("  1) python Ggendb-Full-Pipeline-V50.py --browser")
        print("     (pip install playwright && playwright install chromium 필요)")
        print("  2) 브라우저에서 https://ggendb.up.railway.app/ 열고")
        print("     F12 > Network > /api/units 요청 우클릭 > Copy > Copy as cURL")
        print("     > 그 안의 Cookie: 값을 ggendb_cookies.txt에 저장하고 다시 실행")
        print("     또는  GGENDB_COOKIE='...' python Ggendb-Full-Pipeline-V50.py")
        print("  3) 이미 받아둔 02_raw_data/ggendb_list_kr.json, ggendb_details_kr.json이 있으면")
        print("     그 캐시를 쓰고 API 호출을 건너뛴다 (기존 동작 유지).")
        sys.exit(3)
    import traceback; traceback.print_exception(exc_type, exc, tb)
sys.excepthook = _v50_excepthook

if __name__ == "__main__":
    kr_list_path = RAW_DIR / "ggendb_list_kr.json"
    alt_list_path = RAW_DIR / "ggendb_list_alt_kr.json"

    _offline = os.environ.get("GGENDB_OFFLINE_CACHE") == "1"
    if _offline and kr_list_path.exists():
        kr_rows = json.loads(kr_list_path.read_text(encoding="utf-8"))
    else:
        kr_rows = fetch_list_all("KR")
        kr_list_path.write_text(json.dumps(kr_rows, ensure_ascii=False, indent=2), encoding="utf-8")

    # 변형 유닛 목록 (본 목록 rows 에는 없고 transform_alt_browse_rows 로 따로 온다)
    if _offline and alt_list_path.exists():
        alt_rows = json.loads(alt_list_path.read_text(encoding="utf-8"))
    else:
        alt_rows = fetch_alt_rows("KR")
        if alt_rows: alt_list_path.write_text(json.dumps(alt_rows, ensure_ascii=False, indent=2), encoding="utf-8")

    id_list = [r["id"] for r in kr_rows]
    alt_ids = [r["id"] for r in alt_rows if r["id"] not in set(id_list)]
    print(f"본 유닛 {len(id_list)}개 + 변형 유닛 {len(alt_ids)}개")
    all_ids = id_list + alt_ids

    kr_detail_path = RAW_DIR / "ggendb_details_kr.json"; ja_detail_path = RAW_DIR / "ggendb_details_ja.json"
    kr_existing = json.loads(kr_detail_path.read_text(encoding="utf-8")) if kr_detail_path.exists() else {}
    if os.environ.get("GGENDB_FULL_REFRESH") == "1":
        print("[full-refresh] detail cache ignored")
        kr_existing = {}
    # JA 는 수집하지 않는다 (자동 번역 사전용이었고 v4 에서는 불필요). 예전 캐시가 있으면 읽기만 한다.
    ja_details = json.loads(ja_detail_path.read_text(encoding="utf-8")) if ja_detail_path.exists() else {}
    kr_details = fetch_all_details(all_ids, "KR", kr_detail_path, kr_existing)

    # transform_partner_id 가 가리키는데 아직 못 받은 유닛이 있으면 추가 수집
    extra = collect_partner_ids(kr_details, set(all_ids))
    if extra:
        print(f"변형 짝 추가 수집 {len(extra)}개:", extra[:10])
        kr_details = fetch_all_details(extra, "KR", kr_detail_path, kr_details)

    _missing = [i for i in all_ids if i not in kr_details]
    if _missing:
        raise SystemExit(f"detail 수집 실패 {len(_missing)}개: {_missing[:10]} - 불완전한 데이터는 쓰지 않는다")
    auto_dict, slim_units, n_ult = build_slim(kr_details, ja_details)

    # jsDelivr(GitHub)는 파일당 20MB 제한: 무장은 weapons_kr.js 에만 저장
    units_out = [{k: v for k, v in u.items() if k != "weapons"} for u in slim_units]
    (PROC_DIR / "units_ggendb_kr_slim.json").write_text(json.dumps(units_out, ensure_ascii=False, indent=2), encoding="utf-8")
    (TRANS_DIR / "auto_translation_ggendb.json").write_text(json.dumps({"units": auto_dict["units"], "weapons": auto_dict["weapons"], "ability_terms": auto_dict["ability_terms"]}, ensure_ascii=False, indent=2), encoding="utf-8")

    weapons = []
    seen = set()
    for u in slim_units:
        for w in u["weapons"]:
            if w["id"] not in seen:
                weapons.append({**w, "unit_id": u["id"], "unit_name": u["name"]}); seen.add(w["id"])
    (PROC_DIR / "weapons_ggendb_kr_slim.json").write_text(json.dumps(weapons, ensure_ascii=False, indent=2), encoding="utf-8")

    for jf, jsf, varn in [("units_ggendb_kr_slim.json", "units_kr.js", "rawUnits"), ("weapons_ggendb_kr_slim.json", "weapons_kr.js", "rawWeapons")]:
        p = PROC_DIR / jf; d = WEB_DIR / jsf
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            d.write_text(f"const {varn} = {json.dumps(data, ensure_ascii=False)};", encoding="utf-8")
            print(f"{jsf} {d.stat().st_size/1024/1024:.2f} MB")

    (PROC_DIR / "ssp_unmatched.json").write_text(json.dumps(UNMATCHED_DETAIL, ensure_ascii=False, indent=2), encoding="utf-8")
    print_report(slim_units, n_ult)
    print(f"진단 파일: {PROC_DIR / 'ssp_unmatched.json'} ({len(UNMATCHED_DETAIL)}건)")
    print("✅ 완료: slim v53 (누락 항목 복원) - SSP 보너스 최종값 + 연결 캐릭터 + W直1×5 포함 - SSP/변형/ULT/입수처/한정/효과태그 포함")
