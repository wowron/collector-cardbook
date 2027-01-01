from pathlib import Path
import csv
import gzip
import io
import json
import re
import sys
import urllib.request

THEMES_URL = "https://cdn.rebrickable.com/media/downloads/themes.csv.gz"
SETS_URL = "https://cdn.rebrickable.com/media/downloads/sets.csv.gz"
MEDIA_PREFIX = "https://cdn.rebrickable.com/media/"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}


def fetch_csv_gz(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=40) as resp:
        raw = gzip.decompress(resp.read()).decode("utf-8", errors="ignore")
    return list(csv.DictReader(io.StringIO(raw)))


def main():
    print("🔎 Rebrickable 공식 테마/세트 CSV 다운로드 중...")
    themes_rows = fetch_csv_gz(THEMES_URL)
    sets_rows = fetch_csv_gz(SETS_URL)

    theme_map = {r["id"]: (r["name"].strip(), r.get("parent_id", "").strip()) for r in themes_rows}

    def resolve_theme(tid):
        if tid not in theme_map:
            return ""
        name, pid = theme_map[tid]
        if pid and pid in theme_map:
            pname = theme_map[pid][0]
            if pname and pname.lower() not in name.lower():
                return f"{pname} - {name}"
        return name

    items = []
    for r in sets_rows:
        raw_num = (r.get("set_num") or "").strip()
        name = re.sub(r"\s+", " ", (r.get("name") or "")).strip()
        if not raw_num or not name:
            continue

        # 표준 세트 번호 (예: 76917-1 -> 76917, -2 등은 유지)
        clean_num = raw_num[:-2] if raw_num.endswith("-1") else raw_num
        try:
            year = int(r.get("year") or 0)
        except ValueError:
            year = 0
        try:
            parts = int(r.get("num_parts") or 0)
        except ValueError:
            parts = 0

        theme = resolve_theme((r.get("theme_id") or "").strip())
        img = (r.get("img_url") or "").strip()
        if img.startswith(MEDIA_PREFIX):
            img = img[len(MEDIA_PREFIX):]

        obj = {
            "n": clean_num,
            "m": name,
            "y": year,
            "t": theme,
            "p": parts,
        }
        if img:
            obj["img"] = img
        items.append(obj)

    if len(items) < 10000:
        print(f"❌ 수집 건수가 너무 적음({len(items)}건) — 기존 DB 보호를 위해 저장을 취소합니다.")
        sys.exit(1)

    items.sort(key=lambda x: (-x["y"], x["n"]))
    out_path = Path("lego-db.json")
    out_path.write_text(json.dumps(items, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"🎉 완료! 총 {len(items):,}종 저장 -> {out_path.name} ({out_path.stat().st_size / 1024:.1f} KB)")
    sample = next((x for x in items if x["n"] == "76917"), items[0])
    print("🔎 샘플:", sample)


if __name__ == "__main__":
    main()
