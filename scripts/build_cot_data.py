#!/usr/bin/env python3
"""Build a small static JSON feed from official CFTC TFF Futures-Only archives.

The browser never calls the CFTC API. GitHub Actions downloads and parses the
CFTC annual ZIP archives, then commits the filtered JSON for GitHub Pages.
"""
from __future__ import annotations

import csv
import io
import json
import os
import sys
import time
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://www.cftc.gov/files/dea/history/"
BUNDLE = "fin_fut_txt_2006_2016.zip"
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


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "cot-dashboard-data-builder/1.0", "Accept": "application/zip,*/*"})
    with urllib.request.urlopen(request, timeout=120) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status} downloading {url}")
        return response.read()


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
    required = ["CFTC_Contract_Market_Code", "Report_Date_as_MM_DD_YYYY", "Open_Interest_All"]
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
                "date": parse_date(row.get("Report_Date_as_MM_DD_YYYY", "")),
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
    archives = [BUNDLE] + [f"fut_fin_txt_{year}.zip" for year in range(2010, current_year + 1)]
    for name in archives:
        url = BASE + name
        try:
            payload = download(url)
            for code, item in read_archive(payload, name):
                symbol = next(s for s, meta in SYMBOLS.items() if meta["code"] == code)
                # Later year-specific files take precedence over the historical bundle.
                records[symbol][str(item["date"])] = item
        except Exception as exc:
            # 2010 and some archive years can have naming/availability differences;
            # the historical bundle still supplies the early period. Fail only if
            # the required bundle or the current-year archive is unavailable.
            required = name == BUNDLE or name == f"fut_fin_txt_{current_year}.zip"
            message = f"Could not process {name}: {exc}"
            if required:
                raise RuntimeError(message) from exc
            print(message, file=sys.stderr)

    result = {
        "source": "CFTC Traders in Financial Futures (TFF), Futures Only",
        "source_url": "https://www.cftc.gov/MarketReports/CommitmentsofTraders/HistoricalCompressed/index.htm",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "symbols": {},
    }
    for symbol, by_date in records.items():
        result["symbols"][symbol] = sorted(by_date.values(), key=lambda r: str(r["date"]), reverse=True)
        if not result["symbols"][symbol]:
            raise RuntimeError(f"No historical records found for {symbol} ({SYMBOLS[symbol]['code']})")
        print(f"{symbol}: {len(result['symbols'][symbol])} dated observations, {result['symbols'][symbol][-1]['date']} to {result['symbols'][symbol][0]['date']}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {OUT} ({OUT.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
