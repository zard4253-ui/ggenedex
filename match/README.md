# 제압전 덱 이미지 매칭 (GitHub Pages 단독)

서버 없이 브라우저에서 매칭하는 가벼운 편의 기능용 페이지.
관리자가 미리 계산한 특징점 DB를 방문자가 한 번 받아 캐시하고,
이미지 매칭은 방문자 브라우저에서 AKAZE 특징점으로 수행한다.

## 파일

- `index.html` / `matcher.js` — 방문자용 매칭 페이지
- `admin.html` / `admin.js` — 관리자용 DB 빌더 (브라우저에서 계산해
  `db.bin`/`groups.json`/`manifest.json` 다운로드)
- `db.bin` (약 14MB) / `groups.json` / `manifest.json` — 미리 만든 DB
- `build_db.py` — 로컬 파이썬으로 같은 DB를 만들 때 (선택)

## 배포

1. 이 폴더를 GitHub 저장소에 올리고 Pages를 켠다.
2. 덱 페이지(ggene.dothome.co.kr)에서 아래 연계 코드를 붙인다.

## 트래픽 / jsDelivr

`db.bin`이 약 14MB라 GitHub Pages에서 직접 받으면 방문자마다
그만큼 트래픽이 나간다. jsDelivr로 빼는 걸 권장한다
(GitHub 파일 CDN, 파일당 20MB 제한 안쪽이다).

1. DB 파일들을 저장소에 커밋하고 버전 태그를 단다 (예: `db-20261225`).
2. `index.html`의 `window.DB_BASE`를 바꾼다.

```js
window.DB_BASE = "https://cdn.jsdelivr.net/gh/사용자/저장소@db-20261225/";
```

태그 주소는 내용이 안 바뀌는 주소라 CDN/브라우저 캐시가 오래 유지된다.
DB를 갱신하면 새 태그를 달고 `DB_BASE`만 바꾸면 된다.
OpenCV.js도 CDN에서 받으므로 Pages 트래픽은 HTML/JS 몇십 KB뿐이다.

## 덱 페이지 연계 (JSON 다운로드 없이 바로 적용)

덱 페이지에서 매칭 페이지를 iframe으로 열고 `postMessage`로 주고받는다.

- 덱 페이지 → 매칭: `{type:"deck-match-open", tab:"expertg", base:기존덱JSON|null}`
  - `base`를 주면 차 있는 칸은 잠기고 빈 칸만 매칭으로 채워진다.
- 매칭 → 덱 페이지: `{type:"deck-match-ready"}`
- 매칭 → 덱 페이지: `{type:"deck-match-result", payload:덱JSON}`
  - 덱 페이지는 이 payload를 기존 "JSON 넣기" 로직에 그대로 넘기면 된다.

덱 페이지 쪽 예시:

```html
<button onclick="openMatcher()">이미지로 매칭</button>
<div id="matcherWrap" style="display:none;position:fixed;inset:0;
     background:rgba(0,0,0,.5);z-index:9999">
  <iframe id="matcherFrame" style="width:100%;height:100%;border:0"></iframe>
</div>
<script>
const MATCHER_URL = "https://사용자.github.io/저장소/";
const MATCHER_ORIGIN = new URL(MATCHER_URL).origin;
let matcherBase = null;   // 현재 게시물 덱 JSON (없으면 null)
let matcherTab = "expertg";
function openMatcher() {
  document.getElementById("matcherWrap").style.display = "block";
  document.getElementById("matcherFrame").src = MATCHER_URL;
}
window.addEventListener("message", (e) => {
  if (e.origin !== MATCHER_ORIGIN) return;
  if (e.data.type === "deck-match-ready") {
    document.getElementById("matcherFrame").contentWindow.postMessage(
      { type: "deck-match-open", tab: matcherTab, base: matcherBase },
      MATCHER_ORIGIN);
  }
  if (e.data.type === "deck-match-result") {
    document.getElementById("matcherWrap").style.display = "none";
    applyDeckJson(e.data.payload);  // 기존 JSON 넣기 로직에 연결
  }
});
</script>
```

## DB 갱신 (관리자)

1. `admin.html`을 열고 `Rawsupport.js`를 선택한 뒤 [DB 만들기].
   최신 유닛/파일럿 데이터 파일명을 자동으로 찾아 아이콘을 받는다.
2. 다운로드된 `db.bin`/`groups.json`/`manifest.json`을 저장소에 커밋.
3. 새 태그를 달고 `index.html`의 `DB_BASE`를 새 태그로 교체.

## 한계

- exe(SIFT)보다 정확도가 낮다. 큰 카드 화면은 잘 잡히지만
  편성 목록의 작은 아이콘은 후보 확인이 필수다.
- 같은 그림 등급 변형은 후보에 함께 뜨니 테두리 보고 고른다.
