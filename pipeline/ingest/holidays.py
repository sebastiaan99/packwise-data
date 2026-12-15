"""Public holidays per country, and Flemish school holidays.

OpenHolidays (ODbL 1.0) for the ~36 countries it covers, with regions; Nager.Date (MIT) for the other countries.
Covers this year and next; OpenHolidays rows from last year on are kept too.
"""
from __future__ import annotations

import csv
import io
import re
import urllib.error

from ..core import Context
from ..base import Built, Current

OPENHOLIDAYS = "https://raw.githubusercontent.com/openpotato/openholidaysapi.data/develop/src/"
NAGER = "https://date.nager.at/api/v3/"
# Belgian school holidays of the Flemish Community (the "NL" group in OpenHolidays).
SCHOOL = {"be": "holidays.school.nl.csv"}
NAME = re.compile(r"(?:^|,)([A-Z]{2}) ")


def names(cell: str) -> dict[str, str]:
    """`FR Pâques,NL Pasen,EN Easter` → {"fr": "Pâques", "nl": "Pasen", "en": "Easter"}. Names may contain commas."""
    parts = NAME.split(cell)
    return {parts[i].lower(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


def parse_openholidays(text: str, first: str, last: str) -> list[dict]:
    records = []
    for row in csv.DictReader(io.StringIO(text.lstrip("﻿")), delimiter=";"):
        start = row["StartDate"]
        if not first <= start <= last:
            continue
        label = names(row["Name"])
        regions = [r for r in (row.get("Subdivisions") or row.get("Groups") or "").split(",") if r]
        kind = row["Type"].lower()
        records.append({"id": f"{row['Country']}-{start}-{kind}-{row['Id'][:8]}", "country": row["Country"], "date": start,
                        "endDate": row["EndDate"] or None, "type": "school" if kind == "school" else "public",
                        "name": {"en": label.get("en") or next(iter(label.values()), ""), **({"nl": label["nl"]} if "nl" in label else {})},
                        "regions": regions if row["RegionalScope"] == "Regional" and regions else None, "src": "openholidays-data"})
    return records


def parse_nager(rows: list[dict]) -> list[dict]:
    records = []
    for row in rows:
        if "Public" not in (row.get("types") or []):
            continue
        regions = [c.split("-", 1)[-1] for c in row.get("counties") or []]
        records.append({"id": f"{row['countryCode']}-{row['date']}-public-{re.sub(r'[^a-z0-9]+', '', row['name'].lower())[:12]}",
                        "country": row["countryCode"], "date": row["date"], "endDate": None, "type": "public",
                        "name": {"en": row["name"]}, "regions": regions or None, "src": "nager-date"})
    return records


def build(ctx: Context, current: Current, previous) -> Built:
    year = ctx.today.year
    first, last = f"{year - 1}-01-01", f"{year + 2}-12-31"
    listing = ctx.fetch(OPENHOLIDAYS + "countries.csv").decode("utf-8").lstrip("\ufeff")
    covered = sorted(row["IsoCode"].lower() for row in csv.DictReader(io.StringIO(listing), delimiter=";"))
    records = []
    for code in covered:
        try:
            text = ctx.fetch(f"{OPENHOLIDAYS}{code}/holidays/holidays.public.csv").decode("utf-8")
        except urllib.error.HTTPError:
            continue
        records += parse_openholidays(text, first, last)
        if code in SCHOOL:
            records += parse_openholidays(ctx.fetch(f"{OPENHOLIDAYS}{code}/holidays/{SCHOOL[code]}").decode("utf-8"), first, last)
    done = {code.upper() for code in covered}
    available = sorted(c["countryCode"] for c in ctx.json(NAGER + "AvailableCountries"))
    for code in available:
        if code in done:
            continue
        for y in (year, year + 1):
            try:
                records += parse_nager(ctx.json(f"{NAGER}PublicHolidays/{y}/{code}"))
            except urllib.error.HTTPError as error:
                if error.code != 404:
                    raise
            ctx.pause(0.2)
    known = {c["iso2"] for c in current.get("countries") or []}
    records = [r for r in records if not known or r["country"] in known]
    # The same holiday can appear twice (national and regional rows): keep the first per id.
    unique = {}
    for record in sorted(records, key=lambda r: (r["country"], r["date"], r["id"])):
        unique.setdefault(record["id"], record)
    today = ctx.today.isoformat()
    return Built(list(unique.values()), {"sourceDates": {"openholidays-data": today, "nager-date": today}})
