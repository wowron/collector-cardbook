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

def extract_year_and_sets(plain_text, series_num):
    cleaned = re.sub(r"\b20\d{2}-\d{2}-\d{2}\b", " ", plain_text)
    m_yr = re.search(r"(?:released|in|year)[^0-9]{0,20}\b(20[1-3]\d)\b", cleaned, re.I) or re.search(r"\b(20[1-3]\d)\b", cleaned)
    year = int(m_yr.group(1)) if m_yr else 0

    # 알려진 시리즈(1~30)는 공식 품번표 우선 사용
    if series_num in KNOWN_SET_NUMS:
        return year, KNOWN_SET_NUMS[series_num][0], KNOWN_SET_NUMS[series_num][1]

    # 향후 신작(31+)만 본문에서 4~5자리 품번 추출 (연도 2010~2039 제외)
    nums = [n for n in re.findall(r"\b(\d{4,5})\b", cleaned) if not (2010 <= int(n) <= 2039)]
    boys_set = nums[0] if len(nums) >= 1 else ""
    girls_set = nums[1] if len(nums) >= 2 else ""
    return year, boys_set, girls_set

def parse_figure_link(text, boys_set, girls_set):
    t = re.sub(r"\s+", " ", text).strip()
    # 패턴 1: Boys/Girls Series X [slot] Name
    m = re.match(rf"^(Boys?|Girls?)\s+Series\s+{SERIES_WORD_RE}[\s:\-,]+{SLOT_RE}?[\s:\-,]*(.+)$", t, re.I)
    if m:
        g = "Boys" if m.group(1).lower().startswith("boy") else "Girls"
        return g, parse_slot(m.group(2)), m.group(3).strip()
    # 패턴 2: Series X Boys/Girls [slot] Name
    m = re.match(rf"^Series\s+{SERIES_WORD_RE}[\s:\-,]+(Boys?|Girls?)[\s:\-,]+{SLOT_RE}?[\s:\-,]*(.+)$", t, re.I)
    if m:
        g = "Boys" if m.group(1).lower().startswith("boy") else "Girls"
        return g, parse_slot(m.group(2)), m.group(3).strip()
    # 패턴 3: Boys/Girls [slot] Name (초기 시즌 단축 표기)
    m = re.match(rf"^(Boys?|Girls?)[\s:\-,]+{SLOT_RE}[\s:\-,]+(.+)$", t, re.I)
    if m:
        g = "Boys" if m.group(1).lower().startswith("boy") else "Girls"
        return g, parse_slot(m.group(2)), m.group(3).strip()
    # 패턴 4: 세트 품번(5203/5204 등)으로 시작하는 표기
    for g, s_no in (("Boys", boys_set), ("Girls", girls_set)):
        if s_no and re.match(rf"^{re.escape(s_no)}\b", t):
            rest = re.sub(rf"^{re.escape(s_no)}[\s:\-,]+", "", t)
            m_s = re.match(rf"^{SLOT_RE}[\s:\-,]+(.+)$", rest, re.I)
            if m_s:
                return g, parse_slot(m_s.group(1)), m_s.group(2).strip()
            if rest:
                return g, 0, rest.strip()
    return None

def discover_series_pages():
    series_pages, last_debug = {}, ""
    for start_url in START_URLS:
        try:
            final_url, html = fetch_html(start_url)
            p = LinkAndTextParser(); p.feed(html)
            for href, text in p.links:
                if "special" in text.lower(): continue
                m = re.search(r"Fi.?ures?\s+Series\s+(\d+)\b", text, re.I)
                if m:
                    s_num = int(m.group(1))
                    if s_num not in series_pages:
                        series_pages[s_num] = urllib.parse.urljoin(final_url, href)
            if series_pages: return series_pages, ""
            last_debug = f"URL={final_url} | links={len(p.links)}"
        except Exception as e:
            last_debug = f"URL={start_url} | err={e}"
    return series_pages, last_debug

def main():
    series_pages, debug_info = discover_series_pages()
    if not series_pages:
        print(f"ERROR: 시리즈 목록을 찾지 못했습니다. ({debug_info})")
        sys.exit(1)

    all_items = []
    for s_num in sorted(series_pages.keys()):
        s_url = series_pages[s_num]
        try:
            final_url, page_html = fetch_html(s_url)
            p = LinkAndTextParser(); p.feed(page_html)
            year, boys_set, girls_set = extract_year_and_sets(" ".join(p.text_parts), s_num)
            seen_urls, added, unmatched = set(), 0, []
            for href, text in p.links:
                if re.search(r"Fi.?ures?\s+Series|Special Figures|Multiplay|Everdreamerz|Animoblog|Table of contents|By Year|Images|^Links$", text, re.I):
                    continue
                parsed = parse_figure_link(text, boys_set, girls_set)
                if not parsed:
                    if ".html" in href and len(text) >= 4:
                        unmatched.append(text)
                    continue
                gender, slot, name = parsed
                name = re.sub(r"\s+", " ", name).strip(" -:")
                if not name: continue
                abs_url = urllib.parse.urljoin(final_url, href)
                if abs_url in seen_urls: continue
                seen_urls.add(abs_url)
                all_items.append({"s": s_num, "g": gender, "set": boys_set if gender == "Boys" else girls_set, "n": slot, "m": name, "y": year, "u": abs_url})
                added += 1
            extra = f" | 미매칭샘플={unmatched[:3]}" if added < 20 and unmatched else ""
            print(f"OK Series {s_num:02d} ({year or '-'} / B#{boys_set or '-'}, G#{girls_set or '-'}): {added}{extra}")
        except Exception as e:
            print(f"WARN Series {s_num:02d}: {e}")
        time.sleep(0.25)

    if len(all_items) < 200:
        print(f"ERROR: 수집 건수 부족({len(all_items)}종) — 저장 취소")
        sys.exit(1)

    all_items.sort(key=lambda x: (x["s"], 0 if x["g"] == "Boys" else 1, x["n"]))
    out = Path("playmobil-figures-db.json")
    out.write_text(json.dumps(all_items, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"\nDONE! {len(all_items):,}종 저장 -> {out.name} ({out.stat().st_size / 1024:.1f} KB)")
    print("SAMPLE:", all_items[0], "\n       ", all_items[-1])

if __name__ == "__main__":
    main()
