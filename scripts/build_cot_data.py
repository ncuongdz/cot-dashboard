#!/usr/bin/env python3
"""Build a small static JSON feed from official CFTC TFF Futures-Only archives.

The browser never calls the CFTC API. GitHub Actions downloads the annual ZIP
archives for the current and previous year, keeps about one year of ES/NQ/VIX
reports, then commits the JSON for GitHub Pages.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
import urllib.request
import zipfile
from html.parser import HTMLParser
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BASES = (
    "https://www.cftc.gov/sites/default/files/files/dea/history/",
    "https://www.cftc.gov/files/dea/history/",
)
# 52 weeks shown on the page, plus 12 more so every chart point has a full 12-week average.
KEEP_DAYS = 470
OUT = Path("data/cot-tff.json")
SYMBOLS = {
    "ES": {"code": "13874A", "name": "E-mini S&P 500"},
    "NQ": {"code": "209742", "name": "E-mini Nasdaq-100"},
    "VIX": {"code": "1170E1", "name": "Cboe VIX Futures"},
}
GROUP_FIELDS = {
    "asset_mgr": ("Asset_Mgr_Positions_Long_All", "Asset_Mgr_Positions_Short_All"),
    "lev_money": ("Lev_Money_Positions_Long_All", "Lev_Money_Positions_Short_All"),
    "dealer": ("Dealer_Positions_Long_All", "Dealer_Positions_Short_All"),
    "other_rept": ("Other_Rept_Positions_Long_All", "Other_Rept_Positions_Short_All"),
    "nonrept": ("NonRept_Positions_Long_All", "NonRept_Positions_Short_All"),
}


def download(name: str) -> bytes:
    errors = []
    for base in BASES:
        request = urllib.request.Request(base + name, headers={"User-Agent": "Mozilla/5.0 (cot-dashboard data builder)", "Accept": "*/*"})
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                content = response.read()
            if not content.startswith(b"PK"):
                raise RuntimeError("response is not a ZIP file")
            return content
        except Exception as exc:
            errors.append(f"{base + name}: {exc}")
    raise RuntimeError("; ".join(errors))


SCHEDULE_URL = "https://www.cftc.gov/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm"
MONTHS = ("January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December")


class ScheduleParser(HTMLParser):
    """Reads 'YYYY Release Schedule' headings, then month names followed by day numbers."""

    def __init__(self) -> None:
        super().__init__()
        self.year = self.month = None
        self.dates: set[str] = set()

    def handle_data(self, data: str) -> None:
        for line in data.replace("\xa0", " ").splitlines():
            text = line.strip()
            if not text or text == "*":
                continue
            heading = re.search(r"\b(20\d\d) Release Schedule", text)
            if heading:
                self.year, self.month = int(heading.group(1)), None
            elif text in MONTHS:
                self.month = MONTHS.index(text) + 1
            elif self.year and self.month and re.fullmatch(r"(\d{1,2}\s*\*?\s*)+", text):
                for day in re.findall(r"\d{1,2}", text):
                    try:
                        value = date(self.year, self.month, int(day))
                    except ValueError:
                        continue
                    if value.weekday() < 5:
                        self.dates.add(value.isoformat())
            else:
                self.month = None


def release_dates() -> list[str]:
    """Official release dates. Keeps the last saved list if the page cannot be read."""
    try:
        request = urllib.request.Request(SCHEDULE_URL, headers={"User-Agent": "Mozilla/5.0 (cot-dashboard data builder)"})
        with urllib.request.urlopen(request, timeout=60) as response:
            parser = ScheduleParser()
            parser.feed(response.read().decode("utf-8", errors="replace"))
        if len(parser.dates) < 6:
            raise RuntimeError(f"only {len(parser.dates)} dates found; the page layout may have changed")
        dates = sorted(parser.dates)
        print(f"Release schedule: {len(dates)} dates, {dates[0]} to {dates[-1]}")
        return dates
    except Exception as exc:
        print(f"::warning::Release schedule not updated: {exc}")
        try:
            return json.loads(OUT.read_text(encoding="utf-8")).get("release_dates", [])
        except (OSError, ValueError):
            return []


def parse_date(value: str) -> str:
    value = (value or "").strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m-%d-%Y", "%Y%m%d"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError(f"Unrecognized CFTC report date: {value!r}")


def number(row: dict[str, str], field: str) -> int:
    raw = (row.get(field) or "").strip().replace(",", "")
    if not raw:
        return 0
    # CFTC historical text files may encode whole-number positions as decimals.
    return int(float(raw))


def read_archive(content: bytes, archive_name: str) -> list[dict[str, object]]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        candidates = [i for i in archive.infolist() if not i.is_dir() and i.filename.lower().endswith((".txt", ".csv"))]
        if not candidates:
            raise RuntimeError(f"No TXT/CSV data file inside {archive_name}")
        member = max(candidates, key=lambda item: item.file_size)
        raw = archive.read(member)
    text = raw.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise RuntimeError(f"No CSV header found in {archive_name}")
    # Normalize BOM/whitespace in headers while retaining original values.
    headers = {h.strip().lstrip("\ufeff"): h for h in reader.fieldnames if h}
    # CFTC has used both Report_Date_as_YYYY-MM-DD and Report_Date_as_MM_DD_YYYY.
    date_column = next((h for h in headers if h.startswith("Report_Date_as_")), None)
    if not date_column:
        raise RuntimeError(f"No report date column in {archive_name}. Columns: {list(headers)[:10]}")
    required = ["CFTC_Contract_Market_Code", "Open_Interest_All"]
    missing = [h for h in required if h not in headers]
    if missing:
        raise RuntimeError(f"Missing expected TFF columns in {archive_name}: {', '.join(missing)}")
    for pair in GROUP_FIELDS.values():
        for h in pair:
            if h not in headers:
                raise RuntimeError(f"Missing expected TFF position field {h} in {archive_name}")

    output = []
    for original in reader:
        row = {(k.strip().lstrip("\ufeff") if k else k): v for k, v in original.items()}
        code = (row.get("CFTC_Contract_Market_Code") or "").strip()
        if code not in {v["code"] for v in SYMBOLS.values()}:
            continue
        try:
            item = {
                "date": parse_date(row.get(date_column, "")),
                "oi": number(row, "Open_Interest_All"),
                "groups": {
                    group: [number(row, long_field), number(row, short_field)]
                    for group, (long_field, short_field) in GROUP_FIELDS.items()
                },
            }
        except (ValueError, TypeError) as exc:
            print(f"Skipping malformed row in {archive_name}: {exc}", file=sys.stderr)
            continue
        if item["oi"] > 0:
            output.append((code, item))
    print(f"{archive_name}: extracted {len(output)} ES/NQ/VIX rows")
    return output


def main() -> None:
    current_year = datetime.now(timezone.utc).year
    records: dict[str, dict[str, dict[str, object]]] = {s: {} for s in SYMBOLS}
    loaded = 0
    errors = []
    failed_years = []
    for year in range((date.today() - timedelta(days=KEEP_DAYS)).year, current_year + 1):
        name = f"fut_fin_txt_{year}.zip"
        try:
            rows = read_archive(download(name), name)
        except Exception as exc:
            # In early January the new year's file may not be published yet.
            errors.append(f"{name}: {exc}")
            failed_years.append(year)
            print(f"Could not process {name}: {exc}", file=sys.stderr)
            continue
        loaded += 1
        for code, item in rows:
            symbol = next(s for s, meta in SYMBOLS.items() if meta["code"] == code)
            records[symbol][str(item["date"])] = item
    # Never overwrite good data with a partial result (except the January case).
    # Only the new year's file may be missing, and only in January.
    allowed = [current_year] if date.today().month == 1 else []
    if not loaded or any(year not in allowed for year in failed_years):
        raise RuntimeError("Download failed. " + " | ".join(errors))

    cutoff = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
    result = {
        "source": "CFTC Traders in Financial Futures (TFF), Futures Only",
        "source_url": "https://www.cftc.gov/MarketReports/CommitmentsofTraders/HistoricalCompressed/index.htm",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "release_dates": release_dates(),
        "symbols": {},
    }
    for symbol, by_date in records.items():
        result["symbols"][symbol] = sorted((r for r in by_date.values() if str(r["date"]) >= cutoff), key=lambda r: str(r["date"]), reverse=True)
        if not result["symbols"][symbol]:
            raise RuntimeError(f"No historical records found for {symbol} ({SYMBOLS[symbol]['code']})")
        print(f"{symbol}: {len(result['symbols'][symbol])} dated observations, {result['symbols'][symbol][-1]['date']} to {result['symbols'][symbol][0]['date']}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {OUT} ({OUT.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
