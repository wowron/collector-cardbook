from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import html as html_lib
import json, re, sys, time, urllib.parse, urllib.request

BASE_URL = "https://playmodb.org/cgi-bin/sets.pl"
OUT_FILE = Path("playmobil-sets-db.json")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
}
SET_ROW_RE = re.compile(r'<a\s+href=["\']?showinv\.pl\?set=([^"\'>\s]+)["\']?[^>]*>[^<]*</a>\s*([^<\r\n]+)', re.I)
NEXT_LINK_RE = re.compile(r'<a[^>]+href=["\']([^"\']*sets\.pl[^"\']*)["\'][^>]*>\s*Next(?:\s|&gt;|>)*</a>', re.I)

def fetch_text(url, retries=3, timeout=25):
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            try:
                return raw.decode("utf-8")
            except UnicodeDecodeError:
                return raw.decode("latin-1", errors="ignore")
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(0.8 * attempt)
    raise RuntimeError(f"URL 요청 실패 ({url}): {last_err}")

def parse_sets(page_html, theme):
    items = []
    clean_theme = "" if theme in ("(new)", "(Unknown)") else theme
    for m in SET_ROW_RE.finditer(page_html):
        set_num = html_lib.unescape(m.group(1)).strip()
        raw_desc = html_lib.unescape(m.group(2)).strip()
        if not set_num or not raw_desc:
            continue
        year = 0
        my = re.search(r"(?:Released|Year)\s*=\s*['\"]?((?:19|20)\d{2})", raw_desc, re.I) or re.search(r"\(((?:19|20)\d{2})\)", raw_desc)
        if my:
            year = int(my.group(1))
        clean_name = re.sub(r"\s*\((?:Focus|Released|Year)=[^)]*\)", "", raw_desc, flags=re.I)
        clean_name = re.sub(r"\s+", " ", clean_name).strip(" -")
        if clean_name:
            items.append({"n": set_num, "m": clean_name, "t": clean_theme, "y": year})
    return items

def fetch_theme_sets(theme, max_pages=80):
    cur_url = f"{BASE_URL}?{urllib.parse.urlencode({'theme': theme, 'sortby': 'released', 'focus': 'all'})}"
    visited, out, pages = set(), [], 0
    try:
        while cur_url and cur_url not in visited and pages < max_pages:
            visited.add(cur_url)
            page_html = fetch_text(cur_url)
            pages += 1
            out.extend(parse_sets(page_html, theme))
            m_next = NEXT_LINK_RE.search(page_html)
            if not m_next:
                break
            next_url = urllib.parse.urljoin(BASE_URL, html_lib.unescape(m_next.group(1)).strip())
            if next_url in visited:
                break
            cur_url = next_url
            time.sleep(0.12)
    except Exception as exc:
        print(f"  ⚠️ 테마 '{theme}' 오류 ({pages}p): {exc}")
    return theme, pages, out

def set_sort_key(rec):
    s = str(rec.get("n", ""))
    m = re.match(r"^(\d+)(.*)$", s)
    return (0, int(m.group(1)), m.group(2).lower()) if m else (1, 0, s.lower())

def main():
    print("🔎 PlaymoDB 전체 테마 조회 중...")
    themes = sorted(set(re.findall(r'name="theme"\s+value=[\'"]([^\'"]+)[\'"]', fetch_text(BASE_URL), re.I)))
    by_num = {}
    if OUT_FILE.exists():
        try:
            for rec in json.loads(OUT_FILE.read_text(encoding="utf-8")):
                if rec.get("n"):
                    by_num[str(rec["n"]).strip()] = rec
        except Exception:
            pass

    print(f"📦 총 {len(themes)}개 테마 전체 페이지 수집 시작...")
    done, total_pages = 0, 0
    with ThreadPoolExecutor(max_workers=4) as ex:
        for fut in as_completed([ex.submit(fetch_theme_sets, th) for th in themes]):
            _, p_cnt, rows = fut.result()
            done += 1
            total_pages += p_cnt
            for rec in rows:
                n = rec["n"]
                prev = by_num.get(n)
                if not prev:
                    by_num[n] = rec
                else:
                    if not prev.get("y") and rec.get("y"): prev["y"] = rec["y"]
                    if not prev.get("t") and rec.get("t"): prev["t"] = rec["t"]
                    if len(rec.get("m", "")) > len(prev.get("m", "")): prev["m"] = rec["m"]
            if done % 10 == 0 or done == len(themes):
                print(f"  진행률: {done}/{len(themes)} 테마 ({total_pages}p) | 누적 {len(by_num):,}건")

    final_list = sorted(by_num.values(), key=set_sort_key)
    OUT_FILE.write_text(json.dumps(final_list, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    s45 = sum(1 for x in final_list if str(x.get("n", "")).startswith("45"))
    print(f"\n🎉 완료! 총 {len(final_list):,}건 저장 (45xx대: {s45:,}건 | 4577: {by_num.get('4577')})")

if __name__ == "__main__":
    main()
