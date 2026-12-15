"""Fuel prices with taxes in the 27 EU countries, from the European Commission's Weekly Oil Bulletin.

The bulletin page links a new spreadsheet each week; the link is found on the page. Prices there are per 1,000 litres.
Countries outside the EU come from the agent (task T6, phase P5).
"""
from __future__ import annotations

import io
import re
import urllib.parse
from datetime import date, datetime

from openpyxl import load_workbook

from ..core import Context
from ..base import Built, Current

PAGE = "https://energy.ec.europa.eu/data-and-analysis/weekly-oil-bulletin_en"
LINK = re.compile(r'href="([^"]+)"[^>]*data-untranslated-label="Prices with taxes latest prices \(xlsx\)"', re.I)
COLUMNS = {"euro95": re.compile(r"euro[\s-]*super\s*95", re.I), "diesel": re.compile(r"gas\s*oil|diesel", re.I),
           "lpg": re.compile(r"\bLPG\b|\bGPL\b", re.I)}
# Names as the bulletin writes them.
EU = {"austria": "AT", "belgium": "BE", "bulgaria": "BG", "croatia": "HR", "cyprus": "CY", "czechia": "CZ", "czech republic": "CZ",
      "denmark": "DK", "estonia": "EE", "finland": "FI", "france": "FR", "germany": "DE", "greece": "GR", "hungary": "HU",
      "ireland": "IE", "italy": "IT", "latvia": "LV", "lithuania": "LT", "luxembourg": "LU", "malta": "MT", "netherlands": "NL",
      "poland": "PL", "portugal": "PT", "romania": "RO", "slovakia": "SK", "slovenia": "SI", "spain": "ES", "sweden": "SE"}
CODES = set(EU.values()) | {"EL"}


def find_link(html: str) -> str:
    match = LINK.search(html)
    if not match:
        raise ValueError("The bulletin page has no 'Prices with taxes latest prices (xlsx)' link any more")
    return urllib.parse.urljoin(PAGE, match.group(1).replace("&amp;", "&"))


def as_of(link: str) -> str | None:
    match = re.search(r"(\d{4}-\d{2}-\d{2})\.xlsx", urllib.parse.unquote(link))
    return match.group(1) if match else None


def country_of(cell) -> str | None:
    text = str(cell or "").strip()
    if text.upper() in CODES:
        return "GR" if text.upper() == "EL" else text.upper()
    key = re.sub(r"[^a-z ]", "", text.lower()).strip()
    return EU.get(key)


def number(cell) -> float | None:
    if isinstance(cell, (int, float)):
        return float(cell)
    text = str(cell or "").replace(" ", "").replace(" ", "").replace(",", "")
    return float(text) if re.fullmatch(r"\d+(\.\d+)?", text) else None


def parse(data: bytes) -> list[dict]:
    sheet = load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
    rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    columns: dict[str, int] = {}
    records = {}
    for row in rows:
        for i, cell in enumerate(row):
            for fuel, pattern in COLUMNS.items():
                if fuel not in columns and isinstance(cell, str) and pattern.search(cell):
                    columns[fuel] = i
        code = next((country_of(cell) for cell in row[:3] if country_of(cell)), None)
        if code and columns and code not in records:
            prices = {fuel: number(row[i]) for fuel, i in columns.items() if i < len(row)}
            # Per 1,000 litres in the bulletin; the app wants euros per litre.
            records[code] = {"country": code, **{f"{fuel}PerLitre": round(v / 1000, 3) if v and v > 50 else v for fuel, v in prices.items()}}
    if len(records) < 20:
        preview = [r[:6] for r in rows[:12]]
        raise ValueError(f"Could not read the bulletin: columns {columns}, countries {sorted(records)}, first rows {preview}")
    return sorted(({"country": r["country"], "euro95PerLitre": r.get("euro95PerLitre"), "dieselPerLitre": r.get("dieselPerLitre"),
                    "lpgPerLitre": r.get("lpgPerLitre")} for r in records.values()), key=lambda r: r["country"])


def sheet_date(data: bytes) -> str | None:
    """The bulletin's own date, in a cell near the top. The file name can be older than the prices inside."""
    sheet = load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
    for row in sheet.iter_rows(max_row=6, values_only=True):
        for cell in row:
            if isinstance(cell, datetime):
                return cell.date().isoformat()
    return None


def build(ctx: Context, current: Current, previous) -> Built:
    link = find_link(ctx.fetch(PAGE).decode("utf-8", "replace"))
    data = ctx.fetch(link)
    records = parse(data)
    day = sheet_date(data) or as_of(link) or ctx.today.isoformat()
    notes = []
    if (ctx.today - date.fromisoformat(day)).days > 45:
        notes.append(f"The latest bulletin on the page is from {day}; the Commission has not published a newer one.")
    return Built(records, {"asOf": day, "sourceDates": {"eu-oil-bulletin": day}, "notes": notes})
