"""Airports from OurAirports (public domain): large and medium airports with an IATA code.

The output has the same fields as the app's bundled airports.json, so the app needs no migration.

The city: OurAirports often names the village the runway is in (Zaventem, Luton). Wikidata (CC0) knows which places
an airport serves (P931). Order: PackWise's own list (data/curated/airport_cities.json), then the source's town when
Wikidata agrees with it or when it is a real town (GeoNames, CC BY 4.0) not much smaller than the place served, then the
biggest place served within 100 km, then the source's town.
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from timezonefinder import TimezoneFinder

import unicodedata

from ..base import Built, Current
from ..core import CURATED, Context
from ..geo import km

SOURCE_ID = "ourairports"
URL = "https://raw.githubusercontent.com/davidmegginson/ourairports-data/main/airports.csv"
SIZES = {"large_airport": "large", "medium_airport": "medium"}


def fetch(ctx: Context) -> Path:
    return ctx.save(SOURCE_ID, "airports.csv", URL)


# Wikidata: P238 IATA airport code, P931 place served by transport hub, P297 ISO country code (to leave out countries),
# P1082 population, P625 coordinates.
SERVED_QUERY = """
SELECT ?iata ?placeLabel ?pop ?coord WHERE {
  ?airport wdt:P238 ?iata ; wdt:P931 ?place .
  FILTER NOT EXISTS { ?place wdt:P297 ?code }
  OPTIONAL { ?place wdt:P1082 ?pop }
  OPTIONAL { ?place wdt:P625 ?coord }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}"""
NOT_A_CITY = re.compile(r"\b(region|province|county|state|prefecture|governorate|department|oblast|district|municipality|metropolitan|"
                        r"area|island|islands|territory|canton|voivodeship|emirate)\b|^Q\d+$", re.I)
SERVED_KM = 100
# Every town of 1,000 people or more: small places (Bourke, Maupiti) count, regions don't.
TOWNS = "https://download.geonames.org/export/dump/cities1000.zip"
# Keep the source's town unless the place it serves is this many times bigger (Boryspil → Kyiv, but Keflavík stays Reykjavík).
BIGGER = 3


def plain(name: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", name or "") if not unicodedata.combining(c)).lower().strip()


def served_places(rows: list[dict]) -> dict[str, list[dict]]:
    """IATA → places Wikidata says the airport serves, without regions and unnamed items."""
    places: dict[str, list[dict]] = {}
    for row in rows:
        name = row.get("placeLabel", "")
        if not name or NOT_A_CITY.search(name):
            continue
        coord = row.get("coord", "")
        point = None
        if coord.startswith("Point("):
            lon, lat = coord[6:-1].split()
            point = (float(lat), float(lon))
        try:
            population = float(row.get("pop") or 0)
        except ValueError:
            population = 0
        entry = {"name": name, "population": population, "point": point}
        known = places.setdefault(row["iata"], [])
        if all(p["name"] != name for p in known):
            known.append(entry)
    return places


def town_sizes(rows: list[dict]) -> dict[tuple[str, str], int]:
    """(country, plain name) → population, for every name GeoNames knows a town by."""
    sizes: dict[tuple[str, str], int] = {}
    for row in rows:
        population = int(row.get("population") or 0)
        for name in [row["name"], row["asciiname"], *row["alternatenames"].split(",")]:
            key = (row["country"], plain(name))
            if name and population > sizes.get(key, -1):
                sizes[key] = population
    return sizes


def city(iata: str, municipality: str, cities: dict[str, str], served: list[dict] | None = None, at: tuple[float, float] | None = None,
         town_size: int | None = None, country: str | None = None, towns: dict[tuple[str, str], int] | None = None) -> str:
    """The city travelers know: no "(suburb)" or ", region" behind it, and the city served where the runway is in a village.

    Wikidata's "place served" is sometimes a region ("Central Luzon", "Connacht") or nonsense, so a served place only
    replaces the source's town when GeoNames knows a town by that name in the airport's country (`towns`)."""
    short = re.split(r"\s*[(,/]", municipality or "")[0].strip()
    if iata in cities:
        return cities[iata]
    near = [p for p in served or [] if (not at or not p["point"] or km(at[0], at[1], *p["point"]) <= SERVED_KM)
            and (towns is None or not short or (country, plain(p["name"])) in towns)]
    if short and any(plain(p["name"]) == plain(short) or plain(short) in plain(p["name"]) for p in near):
        return short
    if near:
        biggest = max(near, key=lambda p: p["population"])
        if short and town_size and biggest["population"] < town_size * BIGGER:
            return short
        return biggest["name"]
    return short or municipality or None


def parse(raw: Path, served: dict[str, list[dict]] | None = None, sizes: dict[tuple[str, str], int] | None = None, **_) -> list[dict]:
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
                "name": row["name"], "municipality": city(row["iata_code"], row["municipality"], cities, (served or {}).get(row["iata_code"]), (lat, lon),
                                     (sizes or {}).get((row["iso_country"], plain(re.split(r"\s*[(,/]", row["municipality"] or "")[0]))),
                                     row["iso_country"], sizes or None),
                "country": row["iso_country"], "region": row["iso_region"] or None, "lat": lat, "lon": lon,
                "size": SIZES[row["type"]], "timeZone": finder.timezone_at(lat=lat, lng=lon)})
    # The same IATA code twice happens for a few closed or renamed airports: keep the bigger one.
    unique = {}
    for airport in sorted(airports, key=lambda a: (a["size"] != "large", a["icao"] or "")):
        unique.setdefault(airport["iata"], airport)
    return sorted(unique.values(), key=lambda a: (a["size"] != "large", a["iata"]))


def build(ctx: Context, current: Current, previous) -> Built:
    raw = fetch(ctx)
    today = ctx.today.isoformat()
    try:
        from .destinations import rows as geonames_rows
        served, sizes = served_places(ctx.sparql(SERVED_QUERY)), town_sizes(geonames_rows(ctx.fetch(TOWNS)))
        dates, notes = {SOURCE_ID: today, "wikidata": today, "geonames-cities1000": today}, []
    except Exception as error:  # without Wikidata the towns of the source are used
        served, sizes, dates, notes = {}, {}, {SOURCE_ID: today}, [f"Wikidata not used for city names: {error}"]
    records = parse(raw, served=served, sizes=sizes)
    plain_records = {a["iata"]: a["municipality"] for a in parse(raw)} if served else {}
    changed = sum(1 for a in records if plain_records and plain_records.get(a["iata"]) != a["municipality"])
    if changed:
        notes.append(f"{changed} airports named after the city they serve instead of the town they are in")
    return Built(records, {"sourceDates": dates, "notes": notes})
