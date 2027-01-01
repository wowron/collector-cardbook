from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
import json, re, sys, time, urllib.parse, urllib.request

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/html;q=0.9,*/*;q=0.8",
}

class WikiTableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self._tdepth = 0
        self._rows = None
        self._row = None
        self._in_cell = False
        self._cell_buf = []
        self._cell_rs = 1
        self._cell_cs = 1

    def handle_starttag(self, tag, attrs):
        attrs_d = dict(attrs)
        if tag == "table":
            self._tdepth += 1
            if self._tdepth == 1:
                self._rows = []
        elif self._tdepth == 1 and tag == "tr":
            self._row = []
        elif self._tdepth == 1 and tag in ("td", "th") and self._row is not None:
            self._in_cell = True
            self._cell_buf = []
            try:
                self._cell_rs = max(1, int(re.sub(r"\D", "", attrs_d.get("rowspan", "1")) or "1"))
            except ValueError:
                self._cell_rs = 1
            try:
                self._cell_cs = max(1, int(re.sub(r"\D", "", attrs_d.get("colspan", "1")) or "1"))
            except ValueError:
                self._cell_cs = 1
        elif self._in_cell and tag == "br":
            self._cell_buf.append(" ")

    def handle_data(self, data):
        if self._in_cell:
            self._cell_buf.append(data)

    def handle_endtag(self, tag):
        if self._tdepth == 1 and tag in ("td", "th") and self._in_cell:
            text = re.sub(r"\s+", " ", "".join(self._cell_buf)).strip()
            self._row.append((text, self._cell_rs, self._cell_cs))
            self._in_cell = False
            self._cell_buf = []
        elif self._tdepth == 1 and tag == "tr" and self._row is not None:
            if self._row:
                self._rows.append(self._row)
            self._row = None
        elif tag == "table":
            if self._tdepth == 1 and self._rows:
                self.tables.append(self._expand_spans(self._rows))
                self._rows = None
            self._tdepth = max(0, self._tdepth - 1)

    @staticmethod
    def _expand_spans(raw_rows):
        grid = []
        pending = {}
        for r_idx, raw_row in enumerate(raw_rows):
            row = []
            c_idx = 0
            for text, rs, cs in raw_row:
                while (r_idx, c_idx) in pending:
                    row.append(pending.pop((r_idx, c_idx)))
                    c_idx += 1
                for dc in range(cs):
                    row.append(text)
                    for dr in range(1, rs):
                        pending[(r_idx + dr, c_idx + dc)] = text
                c_idx += cs
            while (r_idx, c_idx) in pending:
                row.append(pending.pop((r_idx, c_idx)))
                c_idx += 1
            grid.append(row)
        return grid

def clean_wiki_text(text):
    # 위키 각주([1], [a] 등) 및 중복 공백 제거
    text = re.sub(r"\[\s*[0-9a-zA-Z]+\s*\]", "", text or "")
    return re.sub(r"\s+", " ", text).strip()

def fetch_wiki_html(page_title):
    api_url = (
        "https://hotwheels.fandom.com/api.php?action=parse&format=json&prop=text&redirects=1&page="
        + urllib.parse.quote(page_title)
    )
    req = urllib.request.Request(api_url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    if "parse" in data and "text" in data["parse"]:
        return data["parse"]["text"].get("*", "")
    return ""

def parse_year_entries(html_text, year, region=""):
    parser = WikiTableParser()
    parser.feed(html_text)
    entries = []

    for table in parser.tables:
        if len(table) < 2:
            continue
        header_idx = None
        col_map = {}
        for idx, row in enumerate(table[:3]):
            low = [c.lower() for c in row]
            toy_i = next((i for i, h in enumerate(low) if "toy" in h), None)
            col_i = next((i for i, h in enumerate(low) if "col" in h), None)
            name_i = next((i for i, h in enumerate(low) if any(k in h for k in ("model", "casting", "name"))), None)
            ser_no_i = next((i for i, h in enumerate(low) if "series" in h and ("#" in h or "no" in h)), None)
            ser_i = next((i for i, h in enumerate(low) if "series" in h and i != ser_no_i), None)
            if name_i is not None and (toy_i is not None or col_i is not None):
                header_idx = idx
                col_map = {"toy": toy_i, "col": col_i, "name": name_i, "series": ser_i, "series_no": ser_no_i}
                break
        if header_idx is None:
            continue

        for row in table[header_idx + 1:]:
            def get_col(key):
                i = col_map.get(key)
                return clean_wiki_text(row[i]) if (i is not None and i < len(row)) else ""

            model = get_col("name")
            toy = get_col("toy")
            col_no = get_col("col")
            raw_series = get_col("series")
            series_no = get_col("series_no")

            if not model or model.lower() in ("model name", "casting", "name"):
                continue

            combined = f"{model} {raw_series}".lower()
            th = ""
            if "super treasure hunt" in combined or "$uper" in combined:
                th = "STH"
            elif "treasure hunt" in combined:
                th = "TH"

            # 시리즈명 뒤의 'New for 20XX!' 배지 문구 깔끔히 정리
            series = re.sub(r"\s*New\s+for\s+\d{4}!?\s*", " ", raw_series, flags=re.IGNORECASE)
            series = re.sub(r"\s+", " ", series).strip()

            item = {"y": year, "t": toy, "c": col_no, "m": model, "s": series, "sn": series_no}
            if th:
                item["th"] = th
            if region:
                item["r"] = region
            entries.append(item)

    return entries


# === RW_PREMIUM_COLLECTOR_START ===
def _expand_grid(raw_rows):
    if not raw_rows:
        return []
    # WikiTableParser가 이미 문자열 행으로 반환한 경우 그대로 사용
    first_cell = raw_rows[0][0] if raw_rows[0] else None
    if isinstance(first_cell, str):
        return raw_rows
    grid = []
    spans = {}
    for r_idx, row in enumerate(raw_rows):
        out = []
        c_idx = 0
        for cell in row:
            if isinstance(cell, (tuple, list)) and len(cell) >= 3:
                text, rs, cs = cell[0], int(cell[1] or 1), int(cell[2] or 1)
            else:
                text, rs, cs = str(cell), 1, 1
            while (r_idx, c_idx) in spans:
                out.append(spans.pop((r_idx, c_idx)))
                c_idx += 1
            for dr in range(rs):
                for dc in range(cs):
                    if dr == 0:
                        out.append(text)
                    else:
                        spans[(r_idx + dr, c_idx + dc)] = text
            c_idx += cs
        while (r_idx, c_idx) in spans:
            out.append(spans.pop((r_idx, c_idx)))
            c_idx += 1
        grid.append(out)
    return grid


def _fetch_wiki_grids(page_title):
    q = urllib.parse.quote(page_title, safe="/:_()")
    api_url = f"https://hotwheels.fandom.com/api.php?action=parse&page={q}&prop=text&format=json"
    req = urllib.request.Request(api_url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    html_txt = data.get("parse", {}).get("text", {}).get("*", "")
    if not html_txt:
        return []
    parser = WikiTableParser()
    parser.feed(html_txt)
    return [_expand_grid(t) for t in parser.tables]


def _extract_toy_code(text):
    for tok in re.findall(r"\b[A-Z0-9]{5}\b", str(text or "").upper()):
        if any(ch.isalpha() for ch in tok) and any(ch.isdigit() for ch in tok):
            return tok
    return ""


def _parse_premium_page(page_title, series_label, default_year=0, merge_by_toy=False):
    grids = _fetch_wiki_grids(page_title)
    results = []
    merged_map = {}

    for grid in grids:
        if len(grid) < 2:
            continue
        header_idx = -1
        for i, r in enumerate(grid[:3]):
            low = [str(c).lower().strip() for c in r]
            joined = " ".join(low)
            if any("toy" in c for c in low) and any(
                k in joined for k in ("model", "casting", "name", "vehicle", "car", "transporter", "description")
            ):
                header_idx = i
                break
        if header_idx == -1:
            continue

        hdr = [str(c).lower().strip() for c in grid[header_idx]]
        toy_i = next((i for i, h in enumerate(hdr) if "toy" in h), -1)
        model_i = next(
            (i for i, h in enumerate(hdr) if any(k in h for k in ("model", "casting", "name", "vehicle", "car", "description")) and "transporter" not in h),
            -1,
        )
        trans_i = next((i for i, h in enumerate(hdr) if "transporter" in h or "hauler" in h), -1)
        if model_i == -1:
            model_i = trans_i
        num_i = next(
            (
                i for i, h in enumerate(hdr)
                if i != toy_i and (
                    h in ("#", "no.", "no", "number", "col#", "col #", "col.", "release #", "release", "series #", "set #", "mix #")
                    or ("#" in h and "toy" not in h)
                )
            ),
            -1,
        )
        ser_i = next((i for i, h in enumerate(hdr) if i != num_i and any(k in h for k in ("series", "mix", "line", "subset"))), -1)
        yr_i = next((i for i, h in enumerate(hdr) if "year" in h), -1)
        if toy_i == -1 or model_i == -1:
            continue

        for row in grid[header_idx + 1:]:
            if len(row) <= max(toy_i, model_i):
                continue
            toy = _extract_toy_code(row[toy_i])
            model = re.sub(r"\s+", " ", str(row[model_i])).strip()
            if trans_i != -1 and trans_i != model_i and trans_i < len(row):
                tr_txt = re.sub(r"\s+", " ", str(row[trans_i])).strip()
                if tr_txt and tr_txt.lower() not in ("tbd", "n/a", "-") and tr_txt.lower() not in model.lower():
                    model = f"{model} / {tr_txt}" if model else tr_txt
            if not toy or not model or model.lower() in ("model name", "casting", "tbd", "n/a", "-"):
                continue

            num_raw = str(row[num_i]).strip() if (num_i != -1 and num_i < len(row)) else ""
            num_clean = re.sub(r"^#\s*", "", num_raw).strip()
            yr = default_year
            if yr_i != -1 and yr_i < len(row):
                m_yr = re.search(r"\b(19\d{2}|20\d{2})\b", str(row[yr_i]))
                if m_yr:
                    yr = int(m_yr.group(1))
            if not yr:
                m_yr2 = re.search(r"\b(19\d{2}|20\d{2})\b", page_title)
                if m_yr2:
                    yr = int(m_yr2.group(1))

            sub_s = str(row[ser_i]).strip() if (ser_i != -1 and ser_i < len(row)) else ""
            ser_name = series_label
            if sub_s and sub_s.lower() not in (series_label.lower(), "tbd", "-"):
                if series_label.lower() not in sub_s.lower():
                    ser_name = f"{series_label} - {sub_s}"
                else:
                    ser_name = sub_s

            if merge_by_toy:
                key = (yr, toy)
                if key not in merged_map:
                    merged_map[key] = {
                        "y": yr,
                        "t": toy,
                        "c": num_clean,
                        "m": model,
                        "s": series_label,
                        "sn": f"#{num_clean}" if num_clean and num_clean[0].isdigit() else num_raw,
                        "_models": [model],
                    }
                else:
                    if model not in merged_map[key]["_models"]:
                        merged_map[key]["_models"].append(model)
                        merged_map[key]["m"] = " / ".join(merged_map[key]["_models"])
                    if not merged_map[key]["c"] and num_clean:
                        merged_map[key]["c"] = num_clean
                        merged_map[key]["sn"] = f"#{num_clean}" if num_clean[0].isdigit() else num_raw
            else:
                results.append({
                    "y": yr,
                    "t": toy,
                    "c": num_clean if "/" not in num_clean else "",
                    "m": model,
                    "s": ser_name,
                    "sn": num_raw,
                })

    if merge_by_toy:
        for obj in merged_map.values():
            obj.pop("_models", None)
            results.append(obj)
    return results


def collect_premium_lines(all_items, seen):
    cur_year = datetime.now().year
    targets = [
        # 통합 페이지 우선
        ("Car_Culture:_Team_Transport", "Team Transport", 0, True),
        ("Hot_Wheels_Boulevard", "Hot Wheels Boulevard", 0, False),
        ("Elite_64", "Elite 64", 0, False),
    ]
    # 연도별 페이지 보완
    for y in range(2018, cur_year + 1):
        targets.append((f"{y}_Car_Culture:_Team_Transport", "Team Transport", y, True))
    for y in range(2016, cur_year + 1):
        targets.append((f"{y}_Car_Culture", "Car Culture", y, False))
    for y in [2012, 2013] + list(range(2020, cur_year + 1)):
        targets.append((f"{y}_Hot_Wheels_Boulevard", "Hot Wheels Boulevard", y, False))
    for y in range(2016, cur_year + 1):
        targets.append((f"{y}_HWC/RLC_Releases", "RLC", y, False))

    print("\n--- 프리미엄 / 컬렉터 라인 수집 시작 ---")
    totals = {}
    for page, label, yr, merge_toy in targets:
        try:
            rows = _parse_premium_page(page, label, default_year=yr, merge_by_toy=merge_toy)
            added = 0
            for it in rows:
                dedup_key = (it["t"].upper(), it["m"].lower(), it["c"]) if it["t"] else (it["y"], "", it["m"].lower(), it["c"])
                if dedup_key in seen:
                    continue
                seen.add(dedup_key)
                all_items.append(it)
                added += 1
            if added:
                totals[label] = totals.get(label, 0) + added
                print(f"  ✅ {page}: +{added}건")
        except Exception as e:
            print(f"  ℹ️ {page} 건너뜀: {type(e).__name__}")
        time.sleep(0.2)

    print("📦 프리미엄 라인 합계:", " / ".join(f"{k} {v}건" for k, v in totals.items()))
# === RW_PREMIUM_COLLECTOR_END ===

def main():
    end_year = datetime.now().year + 1
    targets = [
        (2010, "List_of_2010_Hot_Wheels", "USA"),
        (2010, "List_of_2010_Hot_Wheels_(International)", "INTL"),
    ]
    for yr in range(2011, end_year + 1):
        targets.append((yr, f"List_of_{yr}_Hot_Wheels", ""))

    all_items = []
    seen = set()

    for yr, page, reg in targets:
        label = f"{yr} ({reg})" if reg else str(yr)
        try:
            html_text = fetch_wiki_html(page)
            if not html_text:
                print(f"ℹ️ {label}: 페이지 없음 (건너뜀)")
                continue
            rows = parse_year_entries(html_text, yr, reg)
            added = 0
            for it in rows:
                dedup_key = (it["y"], it["t"].upper(), it["m"].lower(), it["c"])
                if dedup_key in seen:
                    continue
                seen.add(dedup_key)
                all_items.append(it)
                added += 1
            print(f"✅ {label}: {added}건 수집")
        except Exception as e:
            print(f"⚠️ {label} 수집 실패: {e}")
        time.sleep(0.35)

    collect_premium_lines(all_items, seen)

    # 안전장치: 위키 장애 등으로 수집량이 비정상이면 기존 DB 보호
    if len(all_items) < 3000:
        print(f"❌ 수집 건수가 너무 적음({len(all_items)}건) — 기존 DB를 보호하기 위해 저장을 취소합니다.")
        sys.exit(1)

    out_path = Path("hotwheels-db.json")
    out_path.write_text(json.dumps(all_items, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"\n🎉 완료! 총 {len(all_items):,}건 저장 -> {out_path.name} ({out_path.stat().st_size / 1024:.1f} KB)")
    print("🔎 정리된 샘플:", all_items[-1])

if __name__ == "__main__":
    main()
