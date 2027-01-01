from html.parser import HTMLParser
from pathlib import Path
import json, re, sys, time, urllib.parse, urllib.request

OUT_FILE = Path("diecast-brands-db.json")
BRAND_KEYS = ("minigt", "poprace", "tarmac", "majorette", "tomica", "kyosho")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "application/json, text/html;q=0.9,*/*;q=0.8",
}

class WikiTableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self._cur_table, self._cur_row, self._cell_buf = [], [], [], []
        self._table_depth = self._skip_depth = 0
        self._in_tr = self._in_cell = self._cell_is_header = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "sup"):
            self._skip_depth += 1; return
        if tag == "table":
            self._table_depth += 1
            if self._table_depth == 1: self._cur_table = []
            return
        if self._table_depth != 1: return
        if tag == "tr":
            self._in_tr, self._cur_row = True, []
        elif tag in ("td", "th") and self._in_tr:
            self._in_cell, self._cell_is_header, self._cell_buf = True, (tag == "th"), []
        elif tag == "br" and self._in_cell:
            self._cell_buf.append(" ")

    def handle_data(self, data):
        if self._skip_depth == 0 and self._table_depth == 1 and self._in_cell:
            self._cell_buf.append(data)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "sup") and self._skip_depth > 0:
            self._skip_depth -= 1; return
        if tag == "table":
            if self._table_depth == 1 and self._cur_table:
                self.tables.append(self._cur_table); self._cur_table = []
            self._table_depth = max(0, self._table_depth - 1); return
        if self._table_depth != 1: return
        if tag in ("td", "th") and self._in_cell:
            self._cur_row.append((self._cell_is_header, re.sub(r"\s+", " ", "".join(self._cell_buf)).strip()))
            self._in_cell, self._cell_buf = False, []
        elif tag == "tr" and self._in_tr:
            if any(t for _, t in self._cur_row): self._cur_table.append(self._cur_row)
            self._in_tr, self._cur_row = False, []

def clean_text(s):
    if not s: return ""
    s = re.sub(r"\[\s*edit\s*\]", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\bFile:[^\s]+", "", s, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", s).strip()

def extract_year(text, fallback=0):
    if text:
        m = re.search(r"\b(19[6-9]\d|20[0-2]\d)\b", str(text))
        if m: return int(m.group(1))
    return fallback

def api_get_json(base_api, params, timeout=25):
    url = f"{base_api}?{urllib.parse.urlencode(params)}"
    last_err = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", errors="ignore"))
        except Exception as e:
            last_err = e; time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"API 실패 ({url}): {last_err}")

def fetch_wiki_tables(base_api, page_title):
    data = api_get_json(base_api, {"action": "parse", "page": page_title, "prop": "text", "format": "json", "redirects": "1"})
    html = (data.get("parse") or {}).get("text", {}).get("*", "")
    if not html: return []
    p = WikiTableParser(); p.feed(html)
    return p.tables

def list_wiki_pages(base_api, prefix="", limit=400):
    titles, cont = [], None
    while len(titles) < limit:
        params = {"action": "query", "list": "allpages", "aplimit": str(min(500, limit - len(titles))), "format": "json"}
        if prefix: params["apprefix"] = prefix
        if cont: params["apcontinue"] = cont
        data = api_get_json(base_api, params)
        for p in (data.get("query") or {}).get("allpages") or []:
            if p.get("title"): titles.append(p["title"])
        cont = (data.get("continue") or {}).get("apcontinue")
        if not cont: break
        time.sleep(0.15)
    return titles

def find_col(headers, keywords):
    for kw in keywords:
        for idx, h in enumerate(headers):
            if kw in h: return idx
    return -1

def cell_val(row, idx):
    return clean_text(row[idx][1]) if 0 <= idx < len(row) else ""

def make_rec(brand, code, model, year=0, series="", extra="", num=""):
    rec = {"b": brand, "t": clean_text(code).upper(), "m": clean_text(model), "y": int(year) if year else 0}
    if num: rec["n"] = str(num).strip()
    if series: rec["s"] = clean_text(series)
    if extra: rec["c"] = clean_text(extra)
    return rec

def scrape_minigt():
    api, records = "https://minigt.fandom.com/api.php", {}
    pages = ["Full_Collection", "MINI_GT_Sets"]
    try:
        for t in list_wiki_pages(api, limit=300):
            if (re.match(r"^20[1-2]\d\s+Models$", t, re.I) or "kaido" in t.lower()) and t not in pages:
                pages.append(t)
    except Exception as e:
        print(f"  ⚠️ Mini GT 목록 경고: {e}")
    for page in pages:
        try: tables = fetch_wiki_tables(api, page)
        except Exception: continue
        py = extract_year(page, 0)
        for tbl in tables:
            if len(tbl) < 2: continue
            h = [clean_text(x).lower() for _, x in tbl[0]]
            cc, cn, cy = find_col(h, ["code", "sku", "no.", "number", "#"]), find_col(h, ["name", "model"]), find_col(h, ["year", "release"])
            cl, cnote = find_col(h, ["lhd", "rhd", "drive"]), find_col(h, ["photo", "note", "exclusive", "remark", "models"])
            if cn < 0: continue
            for row in tbl[1:]:
                code, name = (cell_val(row, cc) if cc >= 0 else ""), cell_val(row, cn)
                if not name or name.lower() in ("name", "model", "tba", "tbd"): continue
                yr, lhd, note = extract_year(cell_val(row, cy), py), cell_val(row, cl), cell_val(row, cnote)
                if note.lower().startswith("credit:"): note = ""
                cu = code.upper()
                m_num = re.match(r"^MGT0*(\d+)$", cu)
                num = m_num.group(1) if m_num else ""
                series = "Kaido House" if (cu.startswith("KHMG") or "kaido" in page.lower() or "kaido" in note.lower()) else ("MINI GT Set" if (cu.startswith("MGTS") or "sets" in page.lower()) else (note if len(note) <= 60 else ""))
                key = cu if cu else f"NAME:{name.lower()}"
                rec = make_rec("minigt", cu, name, yr, series, lhd, num)
                prev = records.get(key)
                if not prev or (not prev.get("y") and rec.get("y")) or (len(rec["m"]) > len(prev["m"])):
                    records[key] = rec
        time.sleep(0.15)
    out = list(records.values())
    print(f"✅ Mini GT (+ Kaido House): {len(out):,}종")
    return out

def scrape_poprace():
    api, records = "https://pop-race.fandom.com/api.php", {}
    pages = ["Regular_Collection"]
    try:
        for t in list_wiki_pages(api, limit=300):
            if any(k in t.lower() for k in ("collection", "series", "eva racing", "dark chrome", "exclusive", "event", "list")) and t not in pages:
                pages.append(t)
    except Exception as e:
        print(f"  ⚠️ Pop Race 목록 경고: {e}")
    for page in pages:
        try: tables = fetch_wiki_tables(api, page)
        except Exception: continue
        for tbl in tables:
            if len(tbl) < 2: continue
            h = [clean_text(x).lower() for _, x in tbl[0]]
            cc, cn = find_col(h, ["model #", "sku", "code", "part", "item"]), find_col(h, ["model", "name", "car"])
            if cc == cn:
                for idx, x in enumerate(h):
                    if idx != cc and ("model" in x or "name" in x): cn = idx; break
            cd, cy, cm = find_col(h, ["description", "color", "livery"]), find_col(h, ["release", "year", "date"]), find_col(h, ["manufacturer", "series", "note"])
            if cn < 0: continue
            for row in tbl[1:]:
                code, name = (cell_val(row, cc) if cc >= 0 else ""), cell_val(row, cn)
                if not name or name.lower() in ("model", "name", "tba"): continue
                yr, desc, mfr = extract_year(cell_val(row, cy), 0), cell_val(row, cd), cell_val(row, cm)
                series = page.replace("_", " ") if page != "Regular_Collection" else mfr
                cu = code.upper()
                key = cu if cu else f"NAME:{name.lower()}"
                rec = make_rec("poprace", cu, name, yr, series, desc)
                prev = records.get(key)
                if not prev or (not prev.get("y") and rec.get("y")): records[key] = rec
        time.sleep(0.15)
    out = list(records.values())
    print(f"✅ Pop Race: {len(out):,}종")
    return out

def scrape_tarmac():
    api, records = "https://tarmacworks.fandom.com/api.php", {}
    seed = ["HOBBY64", "HOBBY64+", "GLOBAL64", "ROAD64", "COLLAB64", "TRUCKS64", "2016", "2017", "2018", "2019", "2020", "2021", "2022", "2023", "2024", "2025", "2026"]
    pages = []
    try:
        all_t = list_wiki_pages(api, limit=400)
        ts = set(all_t)
        pages = [s for s in seed if s in ts]
        for t in all_t:
            if len(pages) >= 85: break
            if t in pages or ":" in t or re.match(r"^T\d{2}", t): continue
            if any(k in t.lower() for k in ("mijo", "twoc", "event", "porsche", "ferrari", "nissan", "honda", "toyota", "audi", "bmw", "mercedes", "lamborghini", "mitsubishi", "subaru", "ford", "mazda", "rwb", "lb-works")):
                pages.append(t)
    except Exception:
        pages = seed
    sku_re = re.compile(r"\b(T64[A-Z0-9\-]+|T43[A-Z0-9\-]+|T18[A-Z0-9\-]+)\b", re.I)
    for page in pages:
        try: tables = fetch_wiki_tables(api, page)
        except Exception: continue
        py = extract_year(page, 0)
        ps = page if page in ("HOBBY64", "HOBBY64+", "GLOBAL64", "ROAD64", "COLLAB64", "TRUCKS64") else ""
        for tbl in tables:
            if len(tbl) < 2: continue
            h = [clean_text(x).lower() for _, x in tbl[0]]
            cc, cn = find_col(h, ["sku", "code", "item", "ref", "number"]), find_col(h, ["name", "model", "car", "description", "livery"])
            cs, cy, ccol = find_col(h, ["series", "line", "collection"]), find_col(h, ["year", "release", "date"]), find_col(h, ["color", "colour", "notes", "exclusive"])
            if cc < 0 and cn < 0: continue
            for row in tbl[1:]:
                code, name = (cell_val(row, cc) if cc >= 0 else ""), (cell_val(row, cn) if cn >= 0 else "")
                if not code:
                    m = sku_re.search(" ".join(clean_text(x) for _, x in row))
                    if m: code = m.group(1)
                if not code or not sku_re.search(code): continue
                if not name or name.lower() in ("name", "model", "tba"): name = page.replace("_", " ")
                cu = code.upper()
                yr = extract_year(cell_val(row, cy), py)
                series = cell_val(row, cs) or ps or ("GLOBAL64" if cu.startswith("T64G-") else "ROAD64" if cu.startswith("T64R-") else "HOBBY64+" if cu.startswith("T64P-") else "HOBBY64" if cu.startswith("T64-") else "")
                rec = make_rec("tarmac", cu, name, yr, series, cell_val(row, ccol))
                prev = records.get(cu)
                if not prev or (not prev.get("y") and rec.get("y")) or (len(rec["m"]) > len(prev["m"])):
                    records[cu] = rec
        time.sleep(0.12)
    out = list(records.values())
    print(f"✅ Tarmac Works: {len(out):,}종")
    return out

def scrape_majorette():
    api, records = "https://majorette-model-cars.fandom.com/api.php", {}
    pages = []
    try:
        for t in list_wiki_pages(api, prefix="List of ", limit=200):
            if re.search(r"List of 20[0-2]\d Majorette", t, re.I): pages.append(t)
    except Exception: pass
    if not pages: pages = [f"List_of_{y}_Majorette" for y in range(2016, 2027)]
    for page in sorted(pages):
        try: tables = fetch_wiki_tables(api, page)
        except Exception: continue
        ly = extract_year(page, 0)
        for tbl in tables:
            if len(tbl) < 2: continue
            h = [clean_text(x).lower() for _, x in tbl[0]]
            cc, cn = find_col(h, ["serie nr", "ref", "no.", "nr", "code", "number"]), find_col(h, ["model", "name", "vehicle"])
            cy, cs, ccol = find_col(h, ["first year", "year", "release"]), find_col(h, ["serie", "series", "pack", "line"]), find_col(h, ["color", "colour"])
            if cs == cc:
                cs = -1
                for idx, x in enumerate(h):
                    if idx != cc and ("serie" in x or "series" in x): cs = idx; break
            if cn < 0: continue
            for row in tbl[1:]:
                code, name = (cell_val(row, cc) if cc >= 0 else ""), cell_val(row, cn)
                if not name or name.lower() in ("model", "name"): continue
                yr, series, color = ly or extract_year(cell_val(row, cy), 0), cell_val(row, cs), cell_val(row, ccol)
                cu = code.upper()
                records[f"{cu}|{name.lower()}|{yr}|{series.lower()}|{color.lower()}"] = make_rec("majorette", cu, name, yr, series, color)
        time.sleep(0.15)
    out = list(records.values())
    print(f"✅ Majorette: {len(out):,}종")
    return out

def _classify_tomica_series(page, code_up, hint=""):
    blob = f"{page} {code_up} {hint}".lower()
    if "vintage neo" in blob or re.search(r"\btlvn\b|\blv-n\d|\blvn\d", blob):
        return "Tomica Limited Vintage Neo"
    if "limited vintage" in blob or re.search(r"\btlv\b|\blv-\d", blob):
        return "Tomica Limited Vintage"
    if "premium" in blob or code_up.startswith(("TLP", "TP")):
        return "Tomica Premium"
    if "event" in blob or "factory" in blob:
        return "Tomica Event Model"
    if "shop" in blob or "assembly" in blob:
        return "Tomica Shop"
    if "dream" in blob:
        return "Dream Tomica"
    if "disney" in blob or "motors" in blob:
        return "Disney Motors"
    if "gift" in blob or "set" in blob:
        return "Tomica Gift Set"
    if "hyper" in blob:
        return "Hyperseries"
    if "no." in blob or "regular" in blob or "standard" in blob:
        return "Tomica Regular"
    return clean_text(page.replace("_", " "))[:60]

def scrape_tomica():
    api, records = "https://tomica.fandom.com/api.php", {}
    seed = [
        "List of Main Lineup Products",
        "Tomica Premium (toyline)",
        "Tomica Limited Vintage (toyline)",
        "Tomica Limited Vintage Neo (toyline)",
        "Tomica Limited (toyline)",
        "Dream Tomica (toyline)",
        "Disney Motors (toyline)",
        "Tomica Event Model (toyline)",
        "Tomica Shop (toyline)",
        "Tomica Gift Set (toyline)",
        "Tomica Premium Unlimited (toyline)",
    ]
    pages = []
    try:
        all_t = list_wiki_pages(api, limit=500)
        ts = set(all_t)
        pages = [s for s in seed if s in ts]
        for t in all_t:
            if len(pages) >= 120: break
            if t in pages or ":" in t: continue
            tl = t.lower()
            if "(toyline)" in tl or re.search(r"list of (main lineup|tomica|dream|disney)", tl):
                pages.append(t)
    except Exception as e:
        print(f"  ⚠️ Tomica 목록 경고: {e}")
        pages = seed
    for page in pages:
        try: tables = fetch_wiki_tables(api, page)
        except Exception: continue
        py = extract_year(page, 0)
        for tbl in tables:
            if len(tbl) < 2: continue
            h = [clean_text(x).lower() for _, x in tbl[0]]
            cc = find_col(h, ["no.", "no", "number", "code", "sku", "item", "ref", "#"])
            cn = find_col(h, ["name", "model", "car", "vehicle", "title", "release"])
            cy = find_col(h, ["release", "year", "date", "debut"])
            cs = find_col(h, ["series", "line", "category", "type", "scale"])
            ccol = find_col(h, ["color", "colour", "livery", "note", "remarks"])
            if cn < 0: continue
            for row in tbl[1:]:
                code, name = (cell_val(row, cc) if cc >= 0 else ""), cell_val(row, cn)
                if not name or name.lower() in ("name", "model", "no.", "tba", "tbd"): continue
                yr = extract_year(cell_val(row, cy), py)
                cu = code.upper()
                m_num = re.search(r"\b(?:LV-?N?|TLVN?|TLP|TP)?0*(\d{1,4}[A-Z]?)\b", cu)
                num = m_num.group(1) if m_num else ""
                series = cell_val(row, cs) or _classify_tomica_series(page, cu, cell_val(row, ccol))
                key = f"{cu}|{series.lower()}|{name.lower()}|{yr}"
                rec = make_rec("tomica", cu, name, yr, series, cell_val(row, ccol), num)
                prev = records.get(key)
                if not prev or (not prev.get("y") and rec.get("y")) or (len(rec["m"]) > len(prev["m"])):
                    records[key] = rec
        time.sleep(0.12)
    out = list(records.values())
    print(f"✅ Tomica (Regular/Premium/TLV/TLVN/기타): {len(out):,}종")
    return out

def scrape_kyosho():
    records = {}
    seed_urls = [
        "https://dc.kyosho.com/en/banner/diecast-model.html",
        "https://dc.kyosho.com/en/samurai-series-pickup-model.html",
        "https://dc.kyosho.com/en/search_scale",
        "https://dc.kyosho.com/en/newitem.html",
    ]
    list_urls = list(seed_urls)
    seen_list = set(seed_urls)

    # 1) 시드 페이지에서 스케일/시리즈 카테고리 링크 자동 발견
    cat_re = re.compile(r'href="(https://dc\.kyosho\.com/en/(?!wishlist|video-catalog|cart|customer|checkout)[^"#?]+)"', re.I)
    prod_re = re.compile(
        r'href="(https://dc\.kyosho\.com/en/(k[sa]?[a-z0-9]{4,12})\.html)"[^>]*>(.*?)</a>',
        re.I | re.S,
    )
    def fetch_html(url):
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read().decode("utf-8", errors="ignore")

    for s_url in seed_urls:
        try:
            html = fetch_html(s_url)
        except Exception:
            continue
        for href in cat_re.findall(html):
            hl = href.lower()
            if any(k in hl for k in ("scale", "1-64", "164", "1-43", "1-18", "1-12", "kyosho-original", "samurai", "cvs", "beads", "catalogsearch", "model")):
                if href not in seen_list and not re.search(r"/k[sa]?\d{4}", hl):
                    seen_list.add(href)
                    list_urls.append(href)
        time.sleep(0.15)

    # 2) 발견한 목록 페이지들을 페이지네이션(?p=1..20)으로 순회
    for base_url in list_urls[:25]:
        sep = "&" if "?" in base_url else "?"
        empty_streak = 0
        for page_num in range(1, 21):
            url = base_url if page_num == 1 else f"{base_url}{sep}p={page_num}"
            try:
                html = fetch_html(url)
            except Exception:
                break
            added_here = 0
            for _, slug, inner in prod_re.findall(html):
                code = slug.upper()
                label = clean_text(re.sub(r"<[^>]+>", " ", inner))
                if not label or len(label) < 4 or label.lower() in ("view", "more", "details", "new"):
                    continue
                # HTML 엔티티(&amp; 등) 정리
                label = label.replace("&amp;", "&").replace("&quot;", '"').replace("&#39;", "'")
                scale = ""
                m_sc = re.search(r"(1\s*/\s*(?:12|18|43|64))", label)
                if m_sc:
                    scale = m_sc.group(1).replace(" ", "")
                series = f"Kyosho {scale}" if scale else ("Samurai Series" if "samurai" in base_url.lower() else "Kyosho Diecast")
                rec = make_rec("kyosho", code, label, 0, series, "")
                prev = records.get(code)
                if not prev:
                    records[code] = rec
                    added_here += 1
                elif len(rec["m"]) > len(prev["m"]):
                    records[code] = rec
            if added_here == 0:
                empty_streak += 1
                if empty_streak >= 1:
                    break
            else:
                empty_streak = 0
            time.sleep(0.12)

    out = list(records.values())
    print(f"✅ Kyosho (dc.kyosho.com/en 전체): {len(out):,}종")
    return out

def main():
    prev = {b: [] for b in BRAND_KEYS}
    if OUT_FILE.exists():
        try:
            for x in json.loads(OUT_FILE.read_text(encoding="utf-8")):
                if x.get("b") in prev: prev[x["b"]].append(x)
        except Exception: pass
    final_items = []
    for key, fn in [
        ("minigt", scrape_minigt),
        ("poprace", scrape_poprace),
        ("tarmac", scrape_tarmac),
        ("majorette", scrape_majorette),
        ("tomica", scrape_tomica),
        ("kyosho", scrape_kyosho),
    ]:
        print(f"\n▶ [{key.upper()}] 수집 중...")
        try: items = fn()
        except Exception as e:
            print(f"❌ [{key.upper()}] 오류: {e}"); items = []
        if len(items) < 20 and prev[key]:
            items = prev[key]
        final_items.extend(items)
    if len(final_items) < 100:
        print(f"❌ 수집 건수 부족({len(final_items)}종)"); sys.exit(1)
    final_items.sort(key=lambda x: (x["b"], x.get("t", ""), x.get("y", 0), x.get("m", "")))
    OUT_FILE.write_text(json.dumps(final_items, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"\n🎉 완료! 총 {len(final_items):,}종 -> {OUT_FILE.name} ({OUT_FILE.stat().st_size/1024:.1f} KB)")
    for b in BRAND_KEYS:
        cnt = sum(1 for x in final_items if x["b"] == b)
        smp = next((x for x in final_items if x["b"] == b), None)
        print(f"  - {b:10s}: {cnt:5,d}종 | 샘플: {smp}")

if __name__ == "__main__":
    main()
