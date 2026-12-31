from html.parser import HTMLParser
from pathlib import Path
import json, re, sys, time, urllib.parse, urllib.request

START_URLS = [
    "http://animobil.info/figures/",
    "http://animobil.info/figures/text/5d0863aa(shields)-1092.html",
]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
}
KNOWN_SET_NUMS = {
    1: ("5203", "5204"), 2: ("5157", "5158"), 3: ("5243", "5244"), 4: ("5284", "5285"),
    5: ("5460", "5461"), 6: ("5458", "5459"), 7: ("5537", "5538"), 8: ("5596", "5597"),
    9: ("5598", "5599"), 10: ("6840", "6841"), 11: ("9146", "9147"), 12: ("9241", "9242"),
    13: ("9332", "9333"), 14: ("9443", "9444"), 15: ("70025", "70026"), 16: ("70159", "70160"),
    17: ("70242", "70243"), 18: ("70369", "70370"), 19: ("70565", "70566"), 20: ("70148", "70149"),
    21: ("70732", "70733"), 22: ("70734", "70735"), 23: ("70638", "70639"), 24: ("70939", "70940"),
    25: ("71455", "71456"), 26: ("71605", "71606"), 27: ("71760", "71761"), 28: ("71889", "71890"),
    29: ("72027", "72028"), 30: ("72139", "72140"),
}
WORD_TO_NUM = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}
SERIES_WORD_RE = (
    r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
    r"twenty(?:\s*-?\s*(?:one|two|three|four|five|six|seven|eight|nine))?|"
    r"thirty(?:\s*-?\s*(?:one|two|three|four|five|six|seven|eight|nine))?)"
)
SLOT_RE = r"(?:#?\s*(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve))"

class LinkAndTextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.text_parts = [], []
        self._in_a, self._href, self._a_buf, self._skip = False, "", [], 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1; return
        if tag == "a":
            self._in_a, self._href, self._a_buf = True, dict(attrs).get("href", ""), []
    def handle_data(self, data):
        if self._skip: return
        self.text_parts.append(data)
        if self._in_a: self._a_buf.append(data)
    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip > 0:
            self._skip -= 1; return
        if tag == "a" and self._in_a:
            txt = re.sub(r"\s+", " ", "".join(self._a_buf)).strip()
            if self._href and txt: self.links.append((self._href, txt))
            self._in_a, self._href, self._a_buf = False, "", []

def fetch_html(url, max_hops=3):
    cur_url = url
    for _ in range(max_hops):
        req = urllib.request.Request(cur_url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=25) as resp:
            final_url, raw = resp.geturl(), resp.read()
        try: html = raw.decode("utf-8")
        except UnicodeDecodeError: html = raw.decode("latin-1", errors="ignore")
        m_meta = re.search(r'<meta[^>]+http-equiv=["\']?refresh["\']?[^>]+content=["\'][^"\']*url=([^"\';\s>]+)', html, re.I)
        if m_meta:
            nxt = urllib.parse.urljoin(final_url, m_meta.group(1).strip())
            if nxt != final_url: cur_url = nxt; continue
        m_js = re.search(r'(?:window\.)?location(?:\.href)?\s*=\s*["\']([^"\']+\.html?)["\']', html, re.I)
        if m_js and len(html) < 4000:
            nxt = urllib.parse.urljoin(final_url, m_js.group(1).strip())
            if nxt != final_url: cur_url = nxt; continue
        return final_url, html
    return cur_url, ""

def parse_slot(tok):
    t = (tok or "").strip().lower()
    return int(t) if t.isdigit() else WORD_TO_NUM.get(t, 0)

def extract_year(plain_text):
    cleaned = re.sub(r"\b20\d{2}-\d{2}-\d{2}\b", " ", plain_text)
    m_yr = re.search(r"(?:released|from|in|year)[^0-9]{0,20}\b(20[1-3]\d)\b", cleaned, re.I) or re.search(r"\b(20[1-3]\d)\b", cleaned)
    return int(m_yr.group(1)) if m_yr else 0

def extract_year_and_sets(plain_text, series_num):
    year = extract_year(plain_text)
    if series_num in KNOWN_SET_NUMS:
        return year, KNOWN_SET_NUMS[series_num][0], KNOWN_SET_NUMS[series_num][1]
    cleaned = re.sub(r"\b20\d{2}-\d{2}-\d{2}\b", " ", plain_text)
    nums = [n for n in re.findall(r"\b(\d{4,5})\b", cleaned) if not (2010 <= int(n) <= 2039)]
    return year, (nums[0] if len(nums) >= 1 else ""), (nums[1] if len(nums) >= 2 else "")

def parse_figure_link(text, boys_set, girls_set):
    t = re.sub(r"\s+", " ", text).strip()
    m = re.match(rf"^(Boys?|Girls?)\s+Series\s+{SERIES_WORD_RE}[\s:\-,]+{SLOT_RE}?[\s:\-,]*(.+)$", t, re.I)
    if m:
        return ("Boys" if m.group(1).lower().startswith("boy") else "Girls"), parse_slot(m.group(2)), m.group(3).strip()
    m = re.match(rf"^Series\s+{SERIES_WORD_RE}[\s:\-,]+(Boys?|Girls?)[\s:\-,]+{SLOT_RE}?[\s:\-,]*(.+)$", t, re.I)
    if m:
        return ("Boys" if m.group(1).lower().startswith("boy") else "Girls"), parse_slot(m.group(2)), m.group(3).strip()
    m = re.match(rf"^(Boys?|Girls?)[\s:\-,]+{SLOT_RE}[\s:\-,]+(.+)$", t, re.I)
    if m:
        return ("Boys" if m.group(1).lower().startswith("boy") else "Girls"), parse_slot(m.group(2)), m.group(3).strip()
    for g, s_no in (("Boys", boys_set), ("Girls", girls_set)):
        if s_no and re.match(rf"^{re.escape(s_no)}\b", t):
            rest = re.sub(rf"^{re.escape(s_no)}[\s:\-,]+", "", t)
            m_s = re.match(rf"^{SLOT_RE}[\s:\-,]+(.+)$", rest, re.I)
            if m_s: return g, parse_slot(m_s.group(1)), m_s.group(2).strip()
            if rest: return g, 0, rest.strip()
    return None

def parse_special_figure_link(text, fallback_slot):
    t = re.sub(r"\s+", " ", text).strip()
    m = re.match(r"^(?:.+?\s+)?#?(\d{1,2})\s+(.+)$", t)
    if m:
        return int(m.group(1)), m.group(2).strip(" -:")
    return fallback_slot, t

def discover_pages():
    series_pages, special_pages, nav_urls, last_debug = {}, [], set(), ""
    seen_sp = set()
    for start_url in START_URLS:
        try:
            final_url, html = fetch_html(start_url)
            p = LinkAndTextParser(); p.feed(html)
            for href, text in p.links:
                abs_url = urllib.parse.urljoin(final_url, href)
                nav_urls.add(abs_url)
                if "special" in text.lower():
                    continue
                m_reg = re.search(r"Fi.?ures?\s+Series\s+(\d+)\b", text, re.I)
                if m_reg:
                    s_num = int(m_reg.group(1))
                    if s_num not in series_pages:
                        series_pages[s_num] = abs_url
                    continue
                m_sp = re.match(r"^(\d{4,5})\s+(.+)$", text)
                if m_sp and "multiplay" not in m_sp.group(2).lower():
                    set_no, title = m_sp.group(1), m_sp.group(2).strip()
                    if set_no not in seen_sp:
                        seen_sp.add(set_no)
                        special_pages.append((set_no, title, abs_url))
            if series_pages:
                return series_pages, special_pages, nav_urls, ""
            last_debug = f"URL={final_url} | links={len(p.links)}"
        except Exception as e:
            last_debug = f"URL={start_url} | err={e}"
    return series_pages, special_pages, nav_urls, last_debug

def main():
    series_pages, special_pages, nav_urls, debug_info = discover_pages()
    if not series_pages:
        print(f"ERROR: 시리즈 목록을 찾지 못했습니다. ({debug_info})")
        sys.exit(1)

    all_items = []
    # 1. 일반 미피 (Series 1~N)
    for s_num in sorted(series_pages.keys()):
        s_url = series_pages[s_num]
        try:
            final_url, page_html = fetch_html(s_url)
            p = LinkAndTextParser(); p.feed(page_html)
            year, boys_set, girls_set = extract_year_and_sets(" ".join(p.text_parts), s_num)
            seen_urls, added = set(), 0
            for href, text in p.links:
                if re.search(r"Fi.?ures?\s+Series|Special Figures|Multiplay|Everdreamerz|Animoblog|Table of contents|By Year|Images|^Links$", text, re.I):
                    continue
                parsed = parse_figure_link(text, boys_set, girls_set)
                if not parsed: continue
                gender, slot, name = parsed
                name = re.sub(r"\s+", " ", name).strip(" -:")
                if not name: continue
                abs_url = urllib.parse.urljoin(final_url, href)
                if abs_url in seen_urls: continue
                seen_urls.add(abs_url)
                all_items.append({"s": s_num, "g": gender, "set": boys_set if gender == "Boys" else girls_set, "n": slot, "m": name, "y": year, "u": abs_url})
                added += 1
            print(f"OK Series {s_num:02d} ({year or '-'}): {added}")
        except Exception as e:
            print(f"WARN Series {s_num:02d}: {e}")
        time.sleep(0.2)

    # 2. 특별판 미피 (Playmobil Movie, Scooby-Doo, Novelmore, WWE 등)
    for set_no, sp_title, sp_url in special_pages:
        try:
            final_url, page_html = fetch_html(sp_url)
            p = LinkAndTextParser(); p.feed(page_html)
            year = extract_year(" ".join(p.text_parts))
            seen_urls, added = set(), 0
            for href, text in p.links:
                if ".html" not in href.lower(): continue
                abs_url = urllib.parse.urljoin(final_url, href)
                if abs_url in nav_urls or abs_url == final_url or abs_url in seen_urls: continue
                if re.search(r"Table of contents|By Year|Images|^Links$|Fi.?ures?\s+Series|Special Figures|Multiplay|Everdreamerz|Animoblog", text, re.I):
                    continue
                slot, name = parse_special_figure_link(text, added + 1)
                if not name: continue
                seen_urls.add(abs_url)
                all_items.append({"s": 0, "g": "Special", "sp": sp_title, "set": set_no, "n": slot, "m": name, "y": year, "u": abs_url})
                added += 1
            print(f"OK Special #{set_no} {sp_title} ({year or '-'}): {added}")
        except Exception as e:
            print(f"WARN Special #{set_no}: {e}")
        time.sleep(0.2)

    if len(all_items) < 200:
        print(f"ERROR: 수집 건수 부족({len(all_items)}종) — 저장 취소")
        sys.exit(1)

    all_items.sort(key=lambda x: (1 if x["g"] == "Special" else 0, x["s"], x.get("set", ""), 0 if x["g"] == "Boys" else 1, x["n"]))
    out = Path("playmobil-figures-db.json")
    out.write_text(json.dumps(all_items, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"\nDONE! 총 {len(all_items):,}종 저장 -> {out.name} ({out.stat().st_size / 1024:.1f} KB)")
    sp_samples = [x for x in all_items if x["g"] == "Special"]
    if sp_samples:
        print("SPECIAL SAMPLE:", sp_samples[0], "\n               ", sp_samples[-1])

if __name__ == "__main__":
    main()
