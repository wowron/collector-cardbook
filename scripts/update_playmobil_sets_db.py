from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import html as html_lib
import json
import re
import sys
import urllib.parse
import urllib.request

BASE_URL = "https://playmodb.org/cgi-bin/sets.pl"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}


def fetch_text(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=25) as resp:
        raw = resp.read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="ignore")


def fetch_theme_sets(theme):
    qs = urllib.parse.urlencode({"theme": theme, "sortby": "released", "focus": "all"})
    url = f"{BASE_URL}?{qs}"
    out = []
    try:
        page = fetch_text(url)
        pat = re.compile(
            r'<a\s+href=["\']?showinv\.pl\?set=([^"\'>\s]+)["\']?[^>]*>[^<]*</a>\s*([^<\r\n]+)',
            re.I,
        )
        for m in pat.finditer(page):
            set_num = html_lib.unescape(m.group(1)).strip()
            raw_desc = html_lib.unescape(m.group(2)).strip()
            if not set_num or not raw_desc:
                continue

            year = 0
            my = re.search(r"(?:Released|Year)\s*=\s*['\"]?((?:19|20)\d{2})", raw_desc, re.I)
            if my:
                year = int(my.group(1))
            else:
                my2 = re.search(r"\(((?:19|20)\d{2})\)", raw_desc)
                if my2:
                    year = int(my2.group(1))

            clean_name = re.sub(r"\s*\((?:Focus|Released|Year)=[^)]*\)", "", raw_desc, flags=re.I)
            clean_name = re.sub(r"\s+", " ", clean_name).strip(" -")
            if not clean_name:
                continue

            out.append({
                "n": set_num,
                "m": clean_name,
                "t": "" if theme in ("(new)", "(Unknown)") else theme,
                "y": year,
            })
    except Exception:
        pass
    return theme, out


def main():
    print("🔎 PlaymoDB 전체 테마 목록 조회 중...")
    index_html = fetch_text(BASE_URL)
    themes = sorted(set(re.findall(r'name="theme"\s+value=[\'"]([^\'"]+)[\'"]', index_html, re.I)))
    if not themes:
        print("❌ PlaymoDB 테마 목록을 찾지 못했습니다.")
        sys.exit(1)

    print(f"📦 총 {len(themes)}개 테마 병렬 수집 시작...")
    by_num = {}
    done = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(fetch_theme_sets, th) for th in themes]
        for fut in as_completed(futs):
            _, rows = fut.result()
            for r in rows:
                k = r["n"].lower()
                prev = by_num.get(k)
                if not prev:
                    by_num[k] = r
                else:
                    if not prev.get("t") and r.get("t"):
                        prev["t"] = r["t"]
                    if not prev.get("y") and r.get("y"):
                        prev["y"] = r["y"]
            done += 1
            if done % 20 == 0 or done == len(themes):
                print(f"   진행: {done}/{len(themes)} 테마 (누적 {len(by_num):,}종)")

    items = list(by_num.values())
    if len(items) < 2500:
        print(f"❌ 수집 건수가 너무 적음({len(items)}종) — 기존 DB 보호를 위해 저장을 취소합니다.")
        sys.exit(1)

    items.sort(key=lambda x: (-x["y"], x["n"]))
    out_path = Path("playmobil-sets-db.json")
    out_path.write_text(json.dumps(items, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"🎉 완료! 총 {len(items):,}종 저장 -> {out_path.name} ({out_path.stat().st_size / 1024:.1f} KB)")
    sample = next((x for x in items if x["n"] == "70069"), items[0])
    print("🔎 샘플:", sample)


if __name__ == "__main__":
    main()
