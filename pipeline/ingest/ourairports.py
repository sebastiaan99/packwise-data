"""Airports from OurAirports (public domain): large and medium airports with an IATA code.

The output has the same fields as the app's bundled airports.json, so the app needs no migration.
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from timezonefinder import TimezoneFinder

from ..core import CURATED, Context

SOURCE_ID = "ourairports"
URL = "https://raw.githubusercontent.com/davidmegginson/ourairports-data/main/airports.csv"
SIZES = {"large_airport": "large", "medium_airport": "medium"}


def fetch(ctx: Context) -> Path:
    return ctx.save(SOURCE_ID, "airports.csv", URL)


def city(iata: str, municipality: str, cities: dict[str, str]) -> str:
    """The city travelers know: no "(suburb)" or ", region" behind it, and a fixed name where the runway is in a village."""
    short = re.split(r"\s*[(,/]", municipality or "")[0].strip()
    return cities.get(iata) or short or municipality or None


def parse(raw: Path, **_) -> list[dict]:
    cities = json.loads((CURATED / "airport_cities.json").read_text(encoding="utf-8"))
    finder = TimezoneFinder()
    airports = []
    with open(raw, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            # Not filtered on scheduled_service: OurAirports leaves it empty for many airports with real flights,
            # and the app's trips (past ones too) must keep finding every airport they use.
            if row["type"] not in SIZES or len(row["iata_code"]) != 3:
                continue
            lat, lon = round(float(row["latitude_deg"]), 5), round(float(row["longitude_deg"]), 5)
            airports.append({
                "iata": row["iata_code"], "icao": row.get("icao_code") or row.get("gps_code") or None,
                "name": row["name"], "municipality": city(row["iata_code"], row["municipality"], cities),
                "country": row["iso_country"], "region": row["iso_region"] or None, "lat": lat, "lon": lon,
                "size": SIZES[row["type"]], "timeZone": finder.timezone_at(lat=lat, lng=lon)})
    # The same IATA code twice happens for a few closed or renamed airports: keep the bigger one.
    unique = {}
    for airport in sorted(airports, key=lambda a: (a["size"] != "large", a["icao"] or "")):
        unique.setdefault(airport["iata"], airport)
    return sorted(unique.values(), key=lambda a: (a["size"] != "large", a["iata"]))
