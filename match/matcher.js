"use strict";
/* 제압전 덱 이미지 매칭 (GitHub Pages 단독 실행)
 * 관리자가 미리 만든 특징점 DB(db.bin/groups.json)를 받아
 * 방문자 브라우저에서 AKAZE 특징점 매칭을 한다.
 * 덱 페이지에서 iframe/팝업으로 열면 postMessage로 결과를 돌려준다.
 *   부모 -> {type:"deck-match-open", tab, base}   (base: 기존 덱 JSON|null)
 *   이쪽 -> {type:"deck-match-ready"}
 *   이쪽 -> {type:"deck-match-result", payload}  (적용 버튼)
 */
const $ = (id) => document.getElementById(id);
const status = (msg) => { $("status").textContent = msg; };

let DB = null;          // {descriptors:Uint8Array, descSize, owners, kpXY, groups}
let base = null;        // 기존 JSON (차 있는 칸 잠금)
let entries = [];       // {file, url, start, end, hint, el}
let stageSlots = [];    // [{stage, memo, units:[slot], pilots:[slot], supporter:slot}]
let parentOrigin = null;
let stageTags = null;   // stage-tags.json (스테이지별 출격 가능 태그)

/* 탭/스테이지 범위에 허용되는 그룹 집합. 설정이 없으면 null(전부 허용).
 * 유닛만 태그로 거르고 파일럿/서포터는 그대로 둔다.
 * 범위가 여러 스테이지면 태그 합집합으로 거른다. */
function allowedGroups(tab, start, end) {
  if (!stageTags || !$("tagFilter").checked) return null;
  const conf = stageTags[tab] ||
    stageTags[tab.replace(/g$/, "")] || null;
  if (!conf) return null;
  const tags = new Set();
  for (let s = start; s <= end; s++)
    (conf[String(s)] || []).forEach((t) => tags.add(t));
  if (!tags.size) return null;
  const allowed = new Set();
  DB.groups.forEach((grp, g) => {
    if (grp.kind !== "units" ||
        grp.items.some((it) => (it.tags || []).some((t) => tags.has(t))))
      allowed.add(g);
  });
  return allowed;
}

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

async function loadDB() {
  const baseUrl = window.DB_BASE || "";
  status("특징점 DB 받는 중… (처음 한 번만 오래 걸립니다)");
  let version = "";
  try {
    /* manifest는 같은 폴더(Pages)에서 읽는다. 커밋하면 바로 반영되고,
     * 버전이 바뀌면 아래 ?v= 때문에 jsDelivr 캐시도 새로 받는다.
     * 그래서 DB 갱신 때 릴리즈/태그/index 수정이 필요 없다. */
    const man = await (await fetch("manifest.json",
                                   { cache: "no-cache" })).json();
    version = man.version || "";
  } catch (e) { /* manifest 없어도 진행 */ }
  try {
    stageTags = await (await fetch("stage-tags.json",
                                   { cache: "no-cache" })).json();
  } catch (e) { stageTags = null; }
  const q = version ? "?v=" + encodeURIComponent(version) : "";
  const [bin, groups] = await Promise.all([
    fetch(baseUrl + "db.bin" + q).then((r) => {
      if (!r.ok) throw new Error("db.bin " + r.status);
      return r.arrayBuffer();
    }),
    fetch(baseUrl + "groups.json" + q).then((r) => r.json()),
  ]);
  const head = new DataView(bin);
  const magic = String.fromCharCode(...new Uint8Array(bin, 0, 4));
  if (magic !== "DMDB") throw new Error("db.bin 형식이 아닙니다");
  const count = head.getUint32(8, true);
  const descSize = head.getUint32(16, true);
  let off = 20;
  const descriptors = new Uint8Array(bin, off, count * descSize);
  off += count * descSize;
  const owners = new Uint16Array(bin.slice(off, off + count * 2));
  off += count * 2;
  const kpXY = new Uint16Array(bin.slice(off, off + count * 4));
  DB = { descriptors, descSize, owners, kpXY, groups, count };
  status(`준비 완료 (그룹 ${groups.length}개, 특징점 ${count}개` +
         (version ? `, DB ${version}` : "") + "). 이미지를 추가하세요.");
}

/* ---------- 매칭 ---------- */
function hintTokens(hint) {
  return (hint || "").split(/[,\s]+/).filter(Boolean)
    .map((t) => t.replace(/ /g, "").toLowerCase());
}
function hintMatch(name, tokens) {
  const flat = name.replace(/ /g, "").toLowerCase();
  return tokens.some((t) => flat.includes(t));
}

function dbscan(points, eps, minSamples) {
  const labels = new Array(points.length).fill(-1);
  const dist2 = (a, b) => (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2;
  let cluster = 0;
  for (let i = 0; i < points.length; i++) {
    if (labels[i] !== -1) continue;
    const neighbors = [];
    for (let j = 0; j < points.length; j++)
      if (dist2(points[i], points[j]) <= eps * eps) neighbors.push(j);
    if (neighbors.length < minSamples) continue;
    labels[i] = cluster;
    const queue = [...neighbors];
    while (queue.length) {
      const j = queue.pop();
      if (labels[j] === cluster) continue;
      labels[j] = cluster;
      const nb = [];
      for (let k = 0; k < points.length; k++)
        if (dist2(points[j], points[k]) <= eps * eps) nb.push(k);
      if (nb.length >= minSamples) queue.push(...nb);
    }
    cluster++;
  }
  return labels;
}

function iou(a, b) {
  const x0 = Math.max(a[0], b[0]), y0 = Math.max(a[1], b[1]);
  const x1 = Math.min(a[0] + a[2], b[0] + b[2]);
  const y1 = Math.min(a[1] + a[3], b[1] + b[3]);
  if (x1 <= x0 || y1 <= y0) return 0;
  const inter = (x1 - x0) * (y1 - y0);
  return inter / (a[2] * a[3] + b[2] * b[3] - inter);
}

async function matchImage(file, hint, allowed) {
  const bmp = await createImageBitmap(file);
  const origW = bmp.width, origH = bmp.height;
  const scale = Math.min(2.5, Math.max(1, 1600 / origW));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(origW * scale);
  canvas.height = Math.round(origH * scale);
  canvas.getContext("2d").drawImage(bmp, 0, 0, canvas.width, canvas.height);
  const src = cv.imread(canvas);
  const gray = new cv.Mat();
  cv.cvtColor(src, gray, cv.COLOR_RGBA2GRAY);
  const akaze = new cv.AKAZE();
  const kps = new cv.KeyPointVector();
  const qdes = new cv.Mat();
  akaze.detectAndCompute(gray, new cv.Mat(), kps, qdes);
  src.delete(); gray.delete();
  if (qdes.rows < 10) { qdes.delete(); return { dets: [], w: origW, h: origH }; }

  /* 속도: 전수 대조(쿼리 수천 × DB 21만)가 병목이라 2단계로 나눈다.
   * 1단계: 강한 쿼리 700개 × DB 절반(격행)으로 후보 그룹 160개를 추리고
   * 2단계: 쿼리 전체(최대 2000개)를 후보 그룹 특징점에만 대조한다. */
  const tokens = hintTokens(hint);
  const qOrder = Array.from({ length: qdes.rows }, (_, i) => i)
    .sort((a, b) => kps.get(b).response - kps.get(a).response)
    .slice(0, 2000);
  const subMat = (rows, getRow) => {
    const data = new Uint8Array(rows.length * DB.descSize);
    rows.forEach((r, i) =>
      data.set(getRow(r), i * DB.descSize));
    return cv.matFromArray(rows.length, DB.descSize, cv.CV_8U, data);
  };
  const qRow = (i) => qdes.ucharPtr(i, 0).slice(0, DB.descSize);
  const dbRow = (i) => DB.descriptors.subarray(
    i * DB.descSize, (i + 1) * DB.descSize);
  const bf = new cv.BFMatcher(cv.NORM_HAMMING);
  const knn = (qMat, tMat) => {
    const ms = new cv.DMatchVectorVector();
    bf.knnMatch(qMat, tMat, ms, 2);
    return ms;
  };

  // 1단계: 후보 그룹 추리기
  const q1 = qOrder.slice(0, 700);
  const dbSubIdx = [];
  for (let i = 0; i < DB.count; i += 2)
    if (!allowed || allowed.has(DB.owners[i])) dbSubIdx.push(i);
  const q1Mat = subMat(q1, qRow);
  const dbSubMat = subMat(dbSubIdx, dbRow);
  const m1 = knn(q1Mat, dbSubMat);
  q1Mat.delete(); dbSubMat.delete();
  const vote1 = new Map();
  for (let i = 0; i < m1.size(); i++) {
    const pair = m1.get(i);
    if (pair.size() < 2) continue;
    const m = pair.get(0), n = pair.get(1);
    if (m.distance >= 0.85 * n.distance) continue;
    const g = DB.owners[dbSubIdx[m.trainIdx]];
    vote1.set(g, (vote1.get(g) || 0) + 1 - m.distance / 128);
  }
  m1.delete();
  const candGroups = new Set([...vote1.entries()]
    .sort((a, b) => b[1] - a[1]).slice(0, 160).map(([g]) => g));
  if (tokens.length) {  // 힌트 그룹은 후보에 강제 포함
    let added = 0;
    DB.groups.forEach((grp, g) => {
      if (added < 40 && !candGroups.has(g) &&
          grp.items.some((it) => hintMatch(it.name, tokens))) {
        candGroups.add(g); added++;
      }
    });
  }
  const candIdx = [];
  for (let i = 0; i < DB.count; i++)
    if (candGroups.has(DB.owners[i])) candIdx.push(i);
  const useCand = candIdx.length >= 3000 && candIdx.length < DB.count;
  const trainIdx = useCand ? candIdx
    : Array.from({ length: DB.count }, (_, i) => i)
        .filter((i) => !allowed || allowed.has(DB.owners[i]));

  // 2단계: 후보에만 전수 대조
  const qMat = subMat(qOrder, qRow);
  const tMat = subMat(trainIdx, dbRow);
  const matches = knn(qMat, tMat);
  qMat.delete(); tMat.delete(); qdes.delete();

  const byGroup = new Map();  // group -> [{qx,qy,tx,ty,dist}]
  for (let i = 0; i < matches.size(); i++) {
    const pair = matches.get(i);
    if (pair.size() < 2) continue;
    const m = pair.get(0), n = pair.get(1);
    const tIdx = trainIdx[m.trainIdx];
    const g = DB.owners[tIdx];
    // 후보 안에서는 2등이 같은 그룹일 수 있어 그 경우 비율 검사를 면제
    if (m.distance >= 0.85 * n.distance &&
        DB.owners[trainIdx[n.trainIdx]] !== g) continue;
    const kp = kps.get(qOrder[m.queryIdx]);
    if (!byGroup.has(g)) byGroup.set(g, []);
    byGroup.get(g).push({
      qx: kp.pt.x / scale, qy: kp.pt.y / scale,
      tx: DB.kpXY[tIdx * 2], ty: DB.kpXY[tIdx * 2 + 1],
      dist: m.distance,
    });
  }
  matches.delete(); kps.delete();

  // 그룹별 투표 + 힌트 가산
  const votes = [...byGroup.entries()].map(([g, pts]) => {
    let v = pts.reduce((s, p) => s + 1 - p.dist / 128, 0);
    if (tokens.length &&
        DB.groups[g].items.some((it) => hintMatch(it.name, tokens))) v += 6;
    return [g, v];
  }).filter(([, v]) => v >= 1.2)
    .sort((a, b) => b[1] - a[1]).slice(0, 80);

  const eps = Math.min(60, Math.max(24, origW * 0.04));
  const raw = [];
  for (const [g] of votes) {
    const pts = byGroup.get(g);
    const labels = dbscan(pts.map((p) => [p.qx, p.qy]), eps, 3);
    const grp = DB.groups[g];
    const clusters = {};
    labels.forEach((lab, i) => {
      if (lab >= 0) (clusters[lab] = clusters[lab] || []).push(pts[i]);
    });
    for (const sub of Object.values(clusters)) {
      if (sub.length < 3) continue;
      let score = sub.reduce((s, p) => s + 1 - p.dist / 128 + 0.25, 0);
      let bbox = null;
      if (sub.length >= 6) {
        const srcPts = cv.matFromArray(sub.length, 1, cv.CV_32FC2,
          sub.flatMap((p) => [p.tx, p.ty]));
        const dstPts = cv.matFromArray(sub.length, 1, cv.CV_32FC2,
          sub.flatMap((p) => [p.qx, p.qy]));
        const mask = new cv.Mat();
        const H = cv.findHomography(srcPts, dstPts, cv.RANSAC, 4, mask);
        if (!H.empty()) {
          const corners = cv.matFromArray(4, 1, cv.CV_32FC2,
            [0, 0, grp.icon_w, 0, grp.icon_w, grp.icon_h, 0, grp.icon_h]);
          const proj = new cv.Mat();
          cv.perspectiveTransform(corners, proj, H);
          const xs = [], ys = [];
          for (let i = 0; i < 4; i++) {
            xs.push(proj.floatAt(i, 0)); ys.push(proj.floatAt(i, 1));
          }
          const x0 = Math.min(...xs), y0 = Math.min(...ys);
          const bw = Math.max(...xs) - x0, bh = Math.max(...ys) - y0;
          let inl = 0;
          for (let i = 0; i < mask.rows; i++) if (mask.ucharAt(i, 0)) inl++;
          if (inl >= 5 && bw > 14 && bw < origW * 0.6 && bh > 14 &&
              bh < origH * 0.8 && bw / bh > 0.35 && bw / bh < 2.8) {
            bbox = [x0, y0, bw, bh];
            score = inl * 0.9;
          }
          corners.delete(); proj.delete();
        }
        srcPts.delete(); dstPts.delete(); mask.delete(); H.delete();
      }
      if (!bbox) {
        if (score < 2.2) continue;
        const xs = sub.map((p) => p.qx).sort((a, b) => a - b);
        const ys = sub.map((p) => p.qy).sort((a, b) => a - b);
        const pick = (arr, q) => arr[Math.floor(q * (arr.length - 1))];
        bbox = [pick(xs, 0.05), pick(ys, 0.05),
                Math.max(pick(xs, 0.95) - pick(xs, 0.05), 20),
                Math.max(pick(ys, 0.95) - pick(ys, 0.05), 20)];
      }
      raw.push({ group: g, kind: grp.kind, bbox, score,
                 cx: bbox[0] + bbox[2] / 2, cy: bbox[1] + bbox[3] / 2 });
    }
  }

  // 겹치는 검출은 점수 높은 것만, 나머지는 후보로 흡수
  raw.sort((a, b) => b.score - a.score);
  const kept = [];
  for (const d of raw) {
    const host = kept.find((k) => iou(d.bbox, k.bbox) > 0.28 ||
      (d.cx > k.bbox[0] - 0.2 * k.bbox[2] && d.cx < k.bbox[0] + 1.2 * k.bbox[2] &&
       d.cy > k.bbox[1] - 0.2 * k.bbox[3] && d.cy < k.bbox[1] + 1.2 * k.bbox[3]));
    if (!host) { d.also = []; kept.push(d); }
    else if (d.kind === host.kind) host.also.push(d);
  }
  const dets = kept.filter((d) => {
    const a = d.bbox[2] / Math.max(d.bbox[3], 1);
    return d.kind === "supporters" ? (a > 0.45 && a < 3) : (a > 0.55 && a < 1.5);
  }).map((d) => {
    const cand = [];
    for (const sd of [d, ...d.also.slice(0, 5)])
      for (const it of DB.groups[sd.group].items) {
        let s = sd.score;
        if (tokens.length && hintMatch(it.name, tokens)) s += 5;
        cand.push({ ...it, score: Math.round(s * 10) / 10 });
      }
    cand.sort((a, b) => b.score - a.score);
    const seen = new Set(), uniq = [];
    for (const c of cand) {
      if (!seen.has(c.id)) { seen.add(c.id); uniq.push(c); }
      if (uniq.length >= 6) break;
    }
    return { kind: d.kind, cx: d.cx, cy: d.cy, bbox: d.bbox,
             score: d.score, candidates: uniq };
  });
  return { dets, w: origW, h: origH };
}

/* ---------- 스테이지/칸 배정 (exe와 같은 규칙) ---------- */
const PANEL_SLOT_FRAC = [0.14, 0.25, 0.36, 0.47, 0.58];

function assignSlots(units, pilots, panel, imgW) {
  const out = { units: Array(5).fill(null), pilots: Array(5).fill(null) };
  const dets = [...units, ...pilots];
  if (!dets.length) return out;
  const tol = panel ? Math.max(15, panel[2] * 0.045)
                    : Math.max(15, imgW * 0.015);
  const clusters = [];
  for (const d of [...dets].sort((a, b) => a.cx - b.cx)) {
    const last = clusters[clusters.length - 1];
    if (last && d.cx - last.sum / last.n < tol) {
      last.sum += d.cx; last.n++; last.members.push(d);
    } else clusters.push({ sum: d.cx, n: 1, members: [d] });
  }
  const centers = clusters.map((c) => c.sum / c.n);
  let idxs;
  if (panel) {
    idxs = centers.map((cx) => {
      const frac = (cx - panel[0]) / Math.max(panel[2], 1);
      return PANEL_SLOT_FRAC.indexOf(
        PANEL_SLOT_FRAC.reduce((best, f) =>
          Math.abs(f - frac) < Math.abs(best - frac) ? f : best));
    });
  } else if (centers.length === 1) idxs = [0];
  else {
    const gaps = centers.slice(1).map((c, i) => c - centers[i]);
    const pitch = Math.min(...gaps.filter((g) => g > 0));
    idxs = [0];
    for (const gap of gaps) idxs.push(idxs[idxs.length - 1] +
                                      Math.max(1, Math.round(gap / pitch)));
    if (idxs[idxs.length - 1] > 4)
      idxs = idxs.map((i) => Math.round(i * 4 / idxs[idxs.length - 1]));
  }
  clusters.forEach((c, ci) => {
    const idx = idxs[ci];
    for (const d of [...c.members].sort((a, b) => b.score - a.score)) {
      const slots = out[d.kind];
      if (!slots[idx]) slots[idx] = d;
      else {
        const empty = slots.map((s, i) => s ? -1 : i).filter((i) => i >= 0);
        if (empty.length)
          slots[empty.reduce((a, b) =>
            Math.abs(a - idx) < Math.abs(b - idx) ? a : b)] = d;
      }
    }
  });
  return out;
}

function splitLines(coords, parts, start, length) {
  if (parts <= 1) return [];
  const s = [...coords].sort((a, b) => a - b);
  const gaps = s.slice(1).map((v, i) => [v - s[i], (v + s[i]) / 2]);
  const lines = [];
  for (let k = 1; k < parts; k++) {
    const ideal = start + length * k / parts;
    const near = gaps.filter(([, mid]) => Math.abs(mid - ideal) < length * 0.16);
    lines.push(near.length ? near.reduce((a, b) => a[0] > b[0] ? a : b)[1]
                           : ideal);
  }
  return lines;
}

function groupStages(dets, expected, imgW, imgH) {
  const empty = () => ({ units: Array(5).fill(null),
                         pilots: Array(5).fill(null), supporter: null });
  if (expected > 1) {
    const cols = expected % 2 === 0 ? 2 : (expected === 9 ? 3 : 1);
    const rows = expected / cols;
    const pts = dets.filter((d) => d.kind !== "supporters");
    const xLines = splitLines(pts.map((d) => d.cx), cols, 0, imgW);
    const yLines = splitLines(pts.map((d) => d.cy), rows, 0, imgH);
    const stages = Array.from({ length: expected },
                              () => ({ units: [], pilots: [], supporter: null }));
    for (const d of dets) {
      const col = xLines.filter((l) => d.cx > l).length;
      const row = yLines.filter((l) => d.cy > l).length;
      const st = stages[Math.min(row, rows - 1) * cols + Math.min(col, cols - 1)];
      if (d.kind === "supporters") {
        if (!st.supporter || d.score > st.supporter.score) st.supporter = d;
      } else st[d.kind].push(d);
    }
    return stages.map((st, i) => {
      const panel = [(i % cols) * imgW / cols, Math.floor(i / cols) * imgH / rows,
                     imgW / cols, imgH / rows];
      const slots = assignSlots(st.units, st.pilots, panel, imgW);
      return { ...slots, supporter: st.supporter };
    });
  }
  const rowsOf = (kind) => {
    const list = dets.filter((d) => d.kind === kind)
                     .sort((a, b) => a.cy - b.cy);
    const rows = [];
    for (const d of list) {
      const row = rows.find((r) =>
        Math.abs(d.cy - r.reduce((s, x) => s + x.cy, 0) / r.length) <
        Math.max(28, imgH * 0.06));
      if (row) row.push(d); else rows.push([d]);
    }
    return rows.map((r) => r.sort((a, b) => a.cx - b.cx));
  };
  const units = rowsOf("units"), pilots = rowsOf("pilots");
  const supporters = dets.filter((d) => d.kind === "supporters")
                         .sort((a, b) => a.cy - b.cy || a.cx - b.cx);
  const n = Math.max(units.length, pilots.length, supporters.length ? 1 : 0, 1);
  return Array.from({ length: n }, (_, i) => {
    const slots = assignSlots(units[i] || [], pilots[i] || [], null, imgW);
    return { ...slots, supporter: supporters[i] || null };
  });
}

/* ---------- 기존 JSON 잠금 병합 ---------- */
function mergeBase(matched) {
  const baseBy = {};
  for (const st of (base && base.stages) || []) baseBy[st.stage] = st;
  const matchBy = {};
  for (const [no, st] of matched) matchBy[no] = st;
  const nos = [...new Set([...Object.keys(baseBy), ...Object.keys(matchBy)])]
    .map(Number).sort((a, b) => a - b);
  return nos.map((no) => {
    const b = baseBy[no], m = matchBy[no] || {};
    const stage = { stage: no, memo: b ? b.memo || "" : "", uopt: b ? b.uopt || [] : [], popt: b ? b.popt || [] : [] };
    for (const [kind, sKey, mKey] of [["units", "us", "um"],
                                      ["pilots", null, "pm"]]) {
      stage[kind] = Array.from({ length: 5 }, (_, i) => {
        const bid = b ? (b[kind][i] || "") : "";
        if (bid) return { locked: { id: bid,
                                    stars: sKey ? b[sKey][i] : 3,
                                    mode: b[mKey][i] || "" } };
        return { det: (m[kind] || [])[i] || null };
      });
    }
    stage.supporter = b && b.supporter
      ? { locked: { id: b.supporter, stars: b.ss ?? 3, mode: "" } }
      : { det: m.supporter || null };
    return stage;
  });
}

function nameLookup() {
  const map = {};
  if (DB) for (const g of DB.groups)
    for (const it of g.items) map[g.kind + ":" + it.id] = it;
  return map;
}

/* ---------- UI ---------- */
function makeSlot(kind, spec, lookup) {
  const wrap = document.createElement("div");
  wrap.className = "slot";
  const sel = document.createElement("select");
  const stars = document.createElement("input");
  stars.type = "number"; stars.min = 0; stars.max = 3; stars.value = 3;
  stars.style.width = "44px";
  const mode = document.createElement("select");
  for (const v of ["", "SP", "SSP", "sp", "ssp"]) {
    const o = document.createElement("option"); o.value = v; o.textContent = v || "-";
    mode.appendChild(o);
  }
  const slot = { kind, locked: spec.locked || null, candidates: [] };
  if (spec.locked) {
    const it = lookup[kind + ":" + spec.locked.id];
    const o = document.createElement("option");
    o.textContent = (it ? `${it.name} (${it.rarity})` : spec.locked.id) + " 🔒";
    sel.appendChild(o);
    sel.disabled = stars.disabled = mode.disabled = true;
    stars.value = spec.locked.stars;
    mode.value = spec.locked.mode || "";
    const note = document.createElement("span");
    note.className = "locked"; note.textContent = "기존 값 (잠금)";
    wrap.append(sel, note);
  } else {
    slot.candidates = spec.det ? spec.det.candidates : [];
    const none = document.createElement("option");
    none.value = ""; none.textContent = "(없음)";
    sel.appendChild(none);
    for (const c of slot.candidates) {
      const o = document.createElement("option");
      o.value = c.id;
      o.textContent = `${c.name} (${c.rarity}) ${c.score}`;
      sel.appendChild(o);
    }
    if (slot.candidates.length) sel.value = slot.candidates[0].id;
    sel.title = "ID 직접 입력도 가능 (선택 후 아래 칸에 입력)";
    const idInput = document.createElement("input");
    idInput.placeholder = "ID 직접 입력";
    idInput.style.width = "110px";
    slot.idInput = idInput;
    wrap.append(sel, idInput);
  }
  const sub = document.createElement("div");
  if (kind !== "pilots") sub.append("돌파 ", stars);
  if (kind !== "supporters") sub.append(" ", mode);
  wrap.appendChild(sub);
  slot.sel = sel; slot.stars = stars; slot.mode = mode;
  slot.value = () => {
    if (slot.locked) return { ...slot.locked };
    const id = (slot.idInput && slot.idInput.value.trim()) || sel.value;
    if (!id) return null;
    return { id, stars: Number(stars.value), mode: mode.value };
  };
  return { el: wrap, slot };
}

function showStages(matched) {
  const lookup = nameLookup();
  const box = $("results");
  box.innerHTML = "";
  stageSlots = [];
  for (const st of mergeBase(matched)) {
    const frame = document.createElement("div");
    frame.className = "stage";
    frame.innerHTML = `<b>STAGE ${st.stage}</b>`;
    const slots = { stage: st.stage, memo: st.memo, uopt: st.uopt || [], popt: st.popt || [], units: [], pilots: [] };
    for (const [kind, label] of [["units", "유닛"], ["pilots", "파일럿"]]) {
      const row = document.createElement("div");
      row.className = "row";
      row.innerHTML = `<b>${label}</b>`;
      for (const spec of st[kind]) {
        const { el, slot } = makeSlot(kind, spec, lookup);
        row.appendChild(el);
        slots[kind].push(slot);
      }
      frame.appendChild(row);
    }
    const row = document.createElement("div");
    row.className = "row";
    row.innerHTML = "<b>서포터</b>";
    const { el, slot } = makeSlot("supporters", st.supporter, lookup);
    row.appendChild(el);
    slots.supporter = slot;
    frame.appendChild(row);
    box.appendChild(frame);
    stageSlots.push(slots);
  }
}

function payload() {
  const stages = stageSlots.map((s) => {
    const u = s.units.map((x) => x.value());
    const p = s.pilots.map((x) => x.value());
    const sup = s.supporter.value();
    return {
      stage: s.stage,
      units: u.map((v) => v ? v.id : ""),
      us: u.map((v) => v ? v.stars : 3),
      um: u.map((v) => v ? v.mode : ""),
      pilots: p.map((v) => v ? v.id : ""),
      pm: p.map((v) => v ? v.mode : ""),
      supporter: sup ? sup.id : "",
      ss: sup ? sup.stars : 3,
      memo: s.memo || "",
      uopt: s.uopt || [],
      popt: s.popt || [],
    };
  });
  const out = { version: 1, tab: $("tab").value };
  if (base && base.title) out.title = base.title;
  out.stages = stages;
  return out;
}

function addEntry(file) {
  const start = entries.length ? entries[entries.length - 1].end + 1 : 1;
  const entry = { file, start, end: start, hint: "" };
  const el = document.createElement("div");
  el.className = "entry";
  el.innerHTML = `
    <b></b>
    <label>스테이지 <input type="number" class="start" min="1" max="22">
      ~ <input type="number" class="end" min="1" max="22"></label>
    <label>힌트 <input type="text" class="hint" size="28"
      placeholder="이름 일부 (예: 하이페리온, 세츠나)"></label>
    <button class="remove">✕</button>`;
  el.querySelector("b").textContent = file.name;
  const startEl = el.querySelector(".start"), endEl = el.querySelector(".end");
  startEl.value = start; endEl.value = start;
  startEl.onchange = () => entry.start = Number(startEl.value);
  endEl.onchange = () => entry.end = Number(endEl.value);
  el.querySelector(".hint").oninput = (e) => entry.hint = e.target.value;
  el.querySelector(".remove").onclick = () => {
    entries = entries.filter((x) => x !== entry);
    el.remove();
  };
  const img = document.createElement("img");
  img.src = URL.createObjectURL(file);
  el.appendChild(img);
  entry.el = el;
  entries.push(entry);
  $("entries").appendChild(el);
}

async function runMatch() {
  if (!DB) { status("DB를 아직 받지 못했습니다."); return; }
  if (!entries.length) { status("이미지를 먼저 추가하세요."); return; }
  $("run").disabled = true;
  try {
    const matched = [];
    for (let i = 0; i < entries.length; i++) {
      const e = entries[i];
      if (e.end < e.start) throw new Error(`${e.file.name}: 범위가 거꾸로입니다`);
      status(`매칭 중 (${i + 1}/${entries.length}): ${e.file.name} ` +
             `(스테이지 ${e.start}~${e.end})`);
      await new Promise((r) => setTimeout(r, 30));
      const allowed = allowedGroups($("tab").value, e.start, e.end);
      const { dets, w, h } = await matchImage(e.file, e.hint, allowed);
      const stages = groupStages(dets, e.end - e.start + 1, w, h);
      stages.forEach((st, j) => matched.push([e.start + j, st]));
    }
    showStages(matched);
    status("완료. 후보를 확인하고 [덱 페이지에 적용]을 누르세요. " +
           "기존 JSON의 차 있는 칸은 잠겨서 바뀌지 않습니다.");
  } catch (err) {
    status("매칭 실패: " + err.message);
  } finally {
    $("run").disabled = false;
  }
}

function setBase(data, label) {
  base = data;
  if (data && data.tab) $("tab").value = data.tab;
  const locked = data ? data.stages.reduce((s, st) =>
    s + [...st.units, ...st.pilots, st.supporter].filter(Boolean).length, 0) : 0;
  const empty = data ? data.stages.length * 11 - locked : 0;
  $("baseInfo").textContent = data
    ? `기존: ${data.title || label} (잠금 ${locked}칸, 빈 칸 ${empty}칸)` : "";
  showStages([]);
}

/* ---------- 이벤트 / 연계 ---------- */
$("addImage").onclick = () => $("imageFiles").click();
$("imageFiles").onchange = (e) => {
  for (const f of e.target.files) addEntry(f);
  e.target.value = "";
};
$("loadBase").onclick = () => $("baseFile").click();
$("baseFile").onchange = async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  try { setBase(JSON.parse(await f.text()), f.name); }
  catch (err) { status("JSON을 읽을 수 없습니다: " + err.message); }
  e.target.value = "";
};
$("run").onclick = runMatch;
$("download").onclick = () => {
  const blob = new Blob([JSON.stringify(payload(), null, 2)],
                        { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "deck-match.json";
  a.click();
};
$("apply").onclick = () => {
  const msg = { type: "deck-match-result", payload: payload() };
  const target = parentOrigin || "*";
  if (window.opener) window.opener.postMessage(msg, target);
  if (window.parent !== window) window.parent.postMessage(msg, target);
  status("덱 페이지로 보냈습니다. 덱 페이지에서 적용됐는지 확인하세요.");
};

window.addEventListener("message", (e) => {
  const allowed = window.ALLOWED_ORIGINS || [];
  if (allowed.length && !allowed.includes(e.origin)) return;
  if (e.data && e.data.type === "deck-match-open") {
    parentOrigin = e.origin;
    if (e.data.tab) $("tab").value = e.data.tab;
    if (e.data.base) setBase(e.data.base, "");
    status("덱 페이지와 연결됐습니다. 이미지를 추가해 매칭하세요.");
  }
});

(async () => {
  try {
    await cvReady();
    await loadDB();
    if (window.parent !== window || window.opener) {
      const msg = { type: "deck-match-ready" };
      if (window.opener) window.opener.postMessage(msg, "*");
      if (window.parent !== window) window.parent.postMessage(msg, "*");
    }
    if (base) showStages([]);
  } catch (err) {
    status("초기화 실패: " + err.message +
           " (db.bin/groups.json이 같은 폴더에 있는지 확인하세요)");
  }
})();
