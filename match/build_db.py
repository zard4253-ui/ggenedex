"""웹 매칭용 AKAZE 특징점 DB(db.bin/groups.json/manifest.json) 생성.

관리자용. 평소에는 admin.html에서 브라우저로 만들면 되고,
이 스크립트는 로컬에서 같은 형식으로 만들 때 쓴다.

사용법: python build_db.py [출력폴더]
필요: opencv-python-headless==4.10.0.84 (AKAZE 포함), numpy, requests
"""
import json
import struct
import sys
from datetime import date
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "deck-match-exe"))
import core  # noqa: E402


def build(out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    items = core.fetch_items(print)
    groups = {}
    for it in items:
        groups.setdefault((it["kind"], it["src"]), []).append(it)
    group_list = list(groups.values())

    cache_icons = core.cache_dir() / "icons"
    cache_icons.mkdir(parents=True, exist_ok=True)
    from concurrent.futures import ThreadPoolExecutor

    def icon_path(src):
        return cache_icons / src.rsplit("/", 1)[-1]

    with ThreadPoolExecutor(24) as ex:
        list(ex.map(lambda g: core._download(g[0]["src"],
                                             icon_path(g[0]["src"])),
                    group_list))

    akaze = cv2.AKAZE_create()
    descs, owners, kp_xys, group_meta = [], [], [], []
    for g in group_list:
        img = core._decode_icon(icon_path(g[0]["src"]))
        if img is None:
            continue
        if max(img.shape[:2]) < 256:
            img = cv2.resize(img, None, fx=2, fy=2,
                             interpolation=cv2.INTER_CUBIC)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        kps, des = akaze.detectAndCompute(gray, None)
        if des is not None and len(des) > 100:
            idx = np.argsort([-k.response for k in kps])[:100]
            des = des[idx]
            kps = [kps[i] for i in idx]
        if des is None or len(des) < 4:
            continue
        descs.append(des)
        kp_xys.append(np.array([kp.pt for kp in kps], dtype=np.float32))
        owners.extend([len(group_meta)] * len(des))
        group_meta.append({
            "kind": g[0]["kind"],
            "icon_w": int(img.shape[1]), "icon_h": int(img.shape[0]),
            "items": sorted(
                ({"id": x["id"], "name": x["name"], "rarity": x["rarity"],
                  "role": x["role"], "tags": x.get("tags", [])} for x in g),
                key=lambda x: -core.RARITY_ORDER.get(x["rarity"], 0)),
        })
    descriptors = np.vstack(descs).astype(np.uint8)
    owners = np.array(owners, dtype=np.uint16)
    kp_xy = np.clip(np.vstack(kp_xys), 0, 65535).astype(np.uint16)

    with open(out / "db.bin", "wb") as f:
        f.write(b"DMDB")
        f.write(struct.pack("<IIII", 1, len(descriptors), len(group_meta), descriptors.shape[1]))
        f.write(descriptors.tobytes())
        f.write(owners.tobytes())
        f.write(kp_xy.tobytes())
    (out / "groups.json").write_text(
        json.dumps(group_meta, ensure_ascii=False), encoding="utf-8")
    manifest = {"version": date.today().isoformat(),
                "groups": len(group_meta),
                "descriptors": int(len(descriptors))}
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8")
    print(f"완료: 그룹 {len(group_meta)}개, 특징점 {len(descriptors)}개, "
          f"db.bin {(out / 'db.bin').stat().st_size / 1e6:.1f}MB")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else ".")
