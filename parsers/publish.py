"""Validate parser outputs and publish dated files to the repo root.

Run from the repository root after the three parsers:
  python parsers/publish.py [--date MMDD] [--dry-run]

Writes units_krMMDD.js / weapons_krMMDD.js / pilotMMDD.js and
Rawsupport.js at the repo root, but only for files whose content
actually changed versus the latest existing dated file (so pressing
the button when nothing updated creates no commit).
Exits non-zero and writes nothing if validation fails.
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(".")
ASSETS = ROOT / "parsers" / "05_web" / "assets"
MAX_BYTES = 20 * 1024 * 1024  # jsDelivr per-file limit

DATED = [("units_kr", "units_kr.js"), ("weapons_kr", "weapons_kr.js"),
         ("pilot", "pilot.js")]
FIXED = [("Rawsupport.js", "Rawsupport.js")]


def parse_js_array(path):
    text = path.read_text(encoding="utf-8")
    m = re.search(r"=\s*\[", text)
    if not m:
        raise ValueError(f"{path}: no array found")
    return json.JSONDecoder().raw_decode(text[m.end() - 1:])[0]


def normalized(path):
    """Content hash ignoring leading // comment lines (generated_at etc)."""
    lines = path.read_text(encoding="utf-8").splitlines()
    body = "\n".join(l for l in lines if not l.startswith("//")).strip()
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def date_key(mmdd, today_mmdd):
    """Order MMDD strings across the year boundary (1231 before 0105)."""
    v = int(mmdd)
    if today_mmdd < 200 and v > 1100:  # Jan/Feb: Dec files are last year
        v -= 10000
    return v


def latest_dated(base, today_mmdd):
    best, best_key = None, None
    for p in ROOT.glob(f"{base}[0-9][0-9][0-9][0-9].js"):
        mmdd = p.stem[len(base):]
        k = date_key(mmdd, today_mmdd)
        if best_key is None or k > best_key:
            best, best_key = p, k
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="", help="MMDD override (default: today KST)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    kst = timezone(timedelta(hours=9))
    today = datetime.now(kst).strftime("%m%d")
    date = args.date or today
    if not re.fullmatch(r"\d{4}", date):
        raise SystemExit(f"--date must be MMDD, got {date!r}")

    errors = []
    data = {}
    for base, src in DATED + [(None, f) for _, f in FIXED]:
        p = ASSETS / src
        if not p.exists():
            errors.append(f"missing parser output: {p}")
            continue
        if p.stat().st_size > MAX_BYTES:
            errors.append(f"{src}: {p.stat().st_size/1024/1024:.1f}MB exceeds jsDelivr 20MB")
        try:
            data[src] = parse_js_array(p)
        except Exception as e:
            errors.append(f"{src}: parse failed: {e}")
    if errors:
        print("\n".join("ERROR " + e for e in errors))
        return 1

    units, weapons, pilots, supporters = (data["units_kr.js"], data["weapons_kr.js"],
                                          data["pilot.js"], data["Rawsupport.js"])
    for name, arr, floor in [("units", units, 500), ("weapons", weapons, 500),
                             ("pilots", pilots, 200), ("supporters", supporters, 50)]:
        ids = [str(x.get("id")) for x in arr]
        if len(arr) < floor:
            errors.append(f"{name}: only {len(arr)} entries (floor {floor})")
        if len(set(ids)) != len(ids):
            errors.append(f"{name}: duplicate ids")
        if any(not x.get("name") for x in arr):
            errors.append(f"{name}: entries without name")
    weapon_ids = {str(w["id"]) for w in weapons}
    missing_refs = 0
    for u in units:
        for mode in ("before", "after"):
            for wid in (u.get("weapon_sets") or {}).get(mode) or []:
                if str(wid) not in weapon_ids:
                    missing_refs += 1
    if missing_refs:
        errors.append(f"units reference {missing_refs} weapons missing from weapons_kr.js")

    # Compare against previous dated files: a big count drop means a bad parse.
    prev_counts = {}
    for base, src in DATED:
        prev = latest_dated(base, int(today))
        if prev and prev.name != f"{base}{date}.js":
            try:
                prev_counts[src] = (prev.name, len(parse_js_array(prev)))
            except Exception:
                pass
    for src, (prev_name, prev_n) in prev_counts.items():
        n = len(data[src])
        if prev_n and n < prev_n * 0.98:
            errors.append(f"{src}: count dropped {prev_n} ({prev_name}) -> {n}")
    if errors:
        print("\n".join("ERROR " + e for e in errors))
        print("Validation failed - nothing published.")
        return 1

    print(f"units {len(units)} / weapons {len(weapons)} / pilots {len(pilots)} "
          f"/ supporters {len(supporters)}")
    for src, (prev_name, prev_n) in prev_counts.items():
        print(f"  {src}: {prev_n} ({prev_name}) -> {len(data[src])}")

    # The deck loader requires a same-date units+pilot pair, so the dated
    # trio is published as a set: if any one changed, all three get the
    # new date (unchanged ones are byte copies under the new name).
    trio_changed = False
    for base, src in DATED:
        prev = latest_dated(base, int(today))
        if not prev or normalized(prev) != normalized(ASSETS / src):
            trio_changed = True
    changed = []
    if trio_changed:
        for base, src in DATED:
            dst = ROOT / f"{base}{date}.js"
            changed.append(dst.name)
            if not args.dry_run:
                dst.write_bytes((ASSETS / src).read_bytes())
            print(f"  {src} -> {dst.name}")
    else:
        print("  dated trio: unchanged - skip")
    for dst_name, src in FIXED:
        dst = ROOT / dst_name
        if dst.exists() and normalized(dst) == normalized(ASSETS / src):
            print(f"  {src}: unchanged - skip")
            continue
        changed.append(dst_name)
        if not args.dry_run:
            dst.write_bytes((ASSETS / src).read_bytes())
        print(f"  {src} -> {dst_name}")

    if changed:
        print("CHANGED: " + " ".join(changed))
    else:
        print("CHANGED: (none)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
