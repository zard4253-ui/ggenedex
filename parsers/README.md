# 데이터 업데이트 자동화 (수동 실행)

ggendb에서 유닛·무장·파일럿·서포터 데이터를 받아
`units_krMMDD.js` / `weapons_krMMDD.js` / `pilotMMDD.js` / `Rawsupport.js`를
저장소 루트에 커밋하는 GitHub Actions 워크플로우입니다. 스케줄은 없고,
업데이트가 있을 때 직접 눌러서 실행합니다.

## 사용법

1. GitHub 저장소 → **Actions** 탭 → **update-data** → **Run workflow**
2. 옵션은 기본값 그대로면 됩니다.
   - `full_refresh`: 상세 캐시를 무시하고 전부 다시 받습니다. 기존 유닛/파일럿
     스탯이 바뀐 업데이트(밸런스 패치 등) 때 켜세요. 평소에는 끄면 신규만
     받아서 빠릅니다.
   - `fetch_mode`: `auto`면 requests로 시도하고 `browser_required` 차단이
     오면 Playwright 브라우저로 자동 전환합니다.
   - `date_override`: 파일명 날짜를 강제로 지정할 때만 (MMDD).
3. 끝나면 요약에 유닛/무장/파일럿/서포터 개수와 바뀐 파일이 표시됩니다.
   내용이 이전과 같으면 커밋하지 않습니다.

## 구조

| 파일 | 역할 |
|---|---|
| `unit_pipeline.py` | 유닛+무장 (기존 v53 패치본) |
| `pilot_pipeline.py` | 파일럿 (기존 v8v4_fixedR2 패치본) |
| `supporter_pipeline.py` | 서포터 (신규, `/api/supporters` 목록만) |
| `ggendb_fetch.py` | 공용 수집기 (requests → 브라우저 자동 전환, 브라우저 1개 재사용) |
| `publish.py` | 검증(개수 급감·중복 ID·무장 참조·20MB) 후 날짜 파일명으로 게시 |
| `Map-Shape-Dict-W-Corrected.json` | MAP 형상 사전 |

실행 순서: 유닛 → 파일럿(유닛 데이터로 조건 이름 보정) → 서포터 → 검증/게시.
원본 상세 데이터는 Actions 캐시에 보관되어 다음 실행 때 신규분만 받습니다.

## 쿠키가 필요해지면

브라우저 모드로도 차단되면 저장소 Settings → Secrets and variables →
Actions에 `GGENDB_COOKIE` secret을 추가하세요. 값은 브라우저에서
ggendb 접속 후 DevTools Network의 `/api/units` 요청 Cookie 헤더입니다.
코드에 직접 넣지 마세요 (공개 저장소라 노출됩니다).

## 주의

- 검증에 실패하면 아무것도 커밋하지 않고 워크플로우가 실패로 끝납니다.
  기존 데이터 파일은 그대로 유지됩니다.
- `Rawsupport.js`는 이 저장소 루트에 커밋됩니다. dothome 쪽 파일을 읽는
  페이지가 있으면 그쪽 주소도 이 저장소(jsDelivr) 쪽으로 바꾸거나,
  dothome 업로드는 따로 해야 합니다.
