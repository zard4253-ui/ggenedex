"use strict";
/* 관리자용 DB 빌더: 최신 데이터 파일명을 찾아 아이콘을 받고
 * AKAZE 특징점을 계산해 db.bin/groups.json/manifest.json을 내려받는다.
 * 반영은 관리자가 저장소에 커밋해야 한다 (토큰을 페이지에 두지 않음). */
const $ = (id) => document.getElementById(id);
const log = (msg) => { $("log").textContent += msg + "\n"; };
const REPO = "zard4253-ui/ggenedex";
const CDN = `https://cdn.jsdelivr.net/gh/${REPO}/`;
const SUPPORT_URL = "https://ggene.dothome.co.kr/Rawsupport.js";
const RARITY = { UR: 5, SSR: 4, SR: 3, R: 2, N: 1 };

function cvReady() {
  return new Promise((resolve) => {
    const check = () => {
      if (window.cv && cv.Mat) resolve();
      else if (window.cv && cv.onRuntimeInitialized !== undefined) {
        const prev = cv.onRuntimeInitialized;
        cv.onRuntimeInitialized = () => { prev && prev(); resolve(); };
      } else setTimeout(check, 100);
    };
    window.__cvLoaded = check;
    check();
  });
}

async function latestDataUrls() {
  const urls = { units: CDN + "units_kr1212.js",
                 pilots: CDN + "pilot1212.js" };
  try {
    const list = await (await fetch(
      `https://api.github.com/repos/${REPO}/contents/`)).json();
    const names = list.map((x) => x.name);
    const pick = (re) => {
      const cands = names.map((n) => {
        const m = n.match(re);
        return m ? [[Number(m[1]), Number(m[2] || 0)], n] : null;
      }).filter(Boolean).sort((a, b) =>
        a[0][0] - b[0][0] || a[0][1] - b[0][1]);
      return cands.length ? cands[cands.length - 1][1] : null;
    };
    const u = pick(/^units_kr(\d+)(?:_(\d+))?\.js$/);
    const p = pick(/^pilot(\d+)(?:_(\d+))?\.js$/);
    if (u) urls.units = CDN + u;
    if (p) urls.pilots = CDN + p;
  } catch (e) { log("최신 파일명을 찾지 못해 기본 주소를 씁니다."); }
  return urls;
}

function parseJsArray(text) {
  return JSON.parse(text.slice(text.indexOf("["), text.lastIndexOf("]") + 1));
}

/* 서포터 데이터는 관리자가 직접 넣는 고정 주소에서 받는다.
 * dothome은 CORS 헤더가 없어 fetch가 막히므로 script 태그로 불러온다
 * (파일 안의 const rawsupport를 읽음). */
function loadSupporters() {
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = SUPPORT_URL + "?t=" + Date.now();
    s.onload = () => {
      try { resolve((0, eval)("rawsupport")); }
      catch (e) { reject(new Error("rawsupport 변수를 찾지 못함")); }
    };
    s.onerror = () => reject(new Error(SUPPORT_URL + " 로드 실패"));
    document.head.appendChild(s);
  });
}

async function fetchItems() {
  const urls = await latestDataUrls();
  const items = [];
  for (const [kind, url] of Object.entries(urls)) {
    log(`${kind} 데이터: ${url.split("/").pop()}`);
    const arr = parseJsArray(await (await fetch(url)).text());
    for (const a of arr) {
      const src = a.thum || a.portrait || a.thumbnail;
      if (a.id && a.name && src)
        items.push({ kind, id: String(a.id), name: a.name,
                     rarity: a.rarity || "", role: a.role || "",
                     tags: (a.tags || []).filter((t) => typeof t === "string"), src });
    }
  }
  let supArr = null, supSrc = "";
  const supFile = $("supportFile").files[0];
  if (supFile) {
    supArr = parseJsArray(await supFile.text());
    supSrc = supFile.name;
  } else {
    try {
      supArr = await loadSupporters();
      supSrc = SUPPORT_URL;
    } catch (e) {
      log("서포터 데이터를 받지 못해 서포터는 DB에서 빠집니다: " + e.message);
    }
  }
  if (supArr) {
    for (const a of supArr) {
      const src = a.thum || a.portrait || a.thumbnail;
      if (a.id && a.name && src)
        items.push({ kind: "supporters", id: String(a.id), name: a.name,
                     rarity: a.rarity || "", role: a.role || "",
                     tags: (a.tags || []).filter((t) => typeof t === "string"), src });
    }
    log(`서포터 ${supArr.length}개 (${supSrc})`);
  }
  const seen = new Set();
  return items.filter((it) => {
    const k = it.kind + ":" + it.id;
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
}

async function iconMat(src) {
  const blob = await (await fetch(src)).blob();
  const bmp = await createImageBitmap(blob);
  const scale = Math.max(bmp.width, bmp.height) < 256 ? 2 : 1;
  const canvas = document.createElement("canvas");
  canvas.width = bmp.width * scale;
  canvas.height = bmp.height * scale;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#808080";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(bmp, 0, 0, canvas.width, canvas.height);
  const mat = cv.imread(canvas);
  const gray = new cv.Mat();
  cv.cvtColor(mat, gray, cv.COLOR_RGBA2GRAY);
  mat.delete();
  return { gray, w: canvas.width, h: canvas.height };
}

function download(name, blob) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
}

async function build() {
  $("build").disabled = true;
  try {
    await cvReady();
    const items = await fetchItems();
    const groups = new Map();
    for (const it of items) {
      const k = it.kind + "|" + it.src;
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(it);
    }
    const groupList = [...groups.values()];
    log(`아이콘 ${groupList.length}개 특징점 계산 중…`);

    const akaze = new cv.AKAZE();
    const descChunks = [], owners = [], kpXY = [], groupMeta = [];
    let descSize = 0, done = 0;
    for (const g of groupList) {
      done++;
      if (done % 200 === 0) {
        log(`  ${done}/${groupList.length}`);
        await new Promise((r) => setTimeout(r, 10));
      }
      let icon;
      try { icon = await iconMat(g[0].src); } catch (e) { continue; }
      const kps = new cv.KeyPointVector();
      const des = new cv.Mat();
      akaze.detectAndCompute(icon.gray, new cv.Mat(), kps, des);
      icon.gray.delete();
      if (des.rows < 4) { des.delete(); kps.delete(); continue; }
      // 응답이 큰 특징점 최대 100개만
      const order = Array.from({ length: des.rows }, (_, i) => i)
        .sort((a, b) => kps.get(b).response - kps.get(a).response)
        .slice(0, 100);
      descSize = des.cols;
      const gi = groupMeta.length;
      for (const i of order) {
        descChunks.push(des.ucharPtr(i, 0).slice(0, des.cols));
        owners.push(gi);
        const pt = kps.get(i).pt;
        kpXY.push(Math.min(65535, Math.round(pt.x)),
                  Math.min(65535, Math.round(pt.y)));
      }
      groupMeta.push({
        kind: g[0].kind, icon_w: icon.w, icon_h: icon.h,
        items: g.map((x) => ({ id: x.id, name: x.name,
                               rarity: x.rarity, role: x.role, tags: x.tags || [] }))
          .sort((a, b) => (RARITY[b.rarity] || 0) - (RARITY[a.rarity] || 0)),
      });
      des.delete(); kps.delete();
    }

    const count = owners.length;
    const bin = new ArrayBuffer(20 + count * descSize + count * 2 + count * 4);
    const view = new DataView(bin);
    new Uint8Array(bin, 0, 4).set([68, 77, 68, 66]);  // DMDB
    view.setUint32(4, 1, true);
    view.setUint32(8, count, true);
    view.setUint32(12, groupMeta.length, true);
    view.setUint32(16, descSize, true);
    let off = 20;
    const descBytes = new Uint8Array(bin, off, count * descSize);
    descChunks.forEach((chunk, i) => descBytes.set(chunk, i * descSize));
    off += count * descSize;
    /* descSize(61)가 홀수라 off가 홀수가 될 수 있어 Uint16Array를
     * 직접 얹으면 정렬 오류가 난다. 바이트로 복사한다. */
    new Uint8Array(bin, off, count * 2)
      .set(new Uint8Array(new Uint16Array(owners).buffer));
    off += count * 2;
    new Uint8Array(bin, off, count * 4)
      .set(new Uint8Array(new Uint16Array(kpXY).buffer));

    const version = new Date().toISOString().replace(/[:.]/g, "-");
    download("db.bin", new Blob([bin], { type: "application/octet-stream" }));
    download("groups.json", new Blob(
      [JSON.stringify(groupMeta)], { type: "application/json" }));
    download("manifest.json", new Blob([JSON.stringify(
      { version, groups: groupMeta.length, descriptors: count }, null, 2)],
      { type: "application/json" }));
    log(`완료: 그룹 ${groupMeta.length}개, 특징점 ${count}개, ` +
        `db.bin ${(bin.byteLength / 1e6).toFixed(1)}MB`);
    log("다운로드된 3개 파일을 저장소에 커밋하면 반영됩니다.");
  } catch (err) {
    log("실패: " + err.message);
  } finally {
    $("build").disabled = false;
  }
}

$("build").onclick = build;
