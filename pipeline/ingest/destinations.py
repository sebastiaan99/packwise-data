"""Destinations: cities from GeoNames cities15000 (CC BY 4.0) with their nearest airports and train stations.

Kept: capitals, cities of 300,000 people or more, and towns of 50,000 or more within 30 km of a large airport.
Tags (beach, ski, …), best months and transport hints come from data/curated/destinations.yaml, which the agent
extends through proposals (task T7). UNESCO World Heritage sites nearby come from Wikidata (CC0).
"""
from __future__ import annotations

import csv
import io
import zipfile

import yaml

from ..core import CURATED, Context
from ..base import Built, Current
from ..geo import Grid, km

URL = "https://download.geonames.org/export/dump/cities15000.zip"
COLUMNS = ["geonameid", "name", "asciiname", "alternatenames", "latitude", "longitude", "feature_class", "feature_code", "country",
           "cc2", "admin1", "admin2", "admin3", "admin4", "population", "elevation", "dem", "timezone", "modified"]
# Wikidata: P1435 heritage designation = Q9259 World Heritage Site, P625 coordinates.
UNESCO_QUERY = """
SELECT ?site ?coord WHERE { ?site wdt:P1435 wd:Q9259 ; wdt:P625 ?coord . }"""
UNESCO_KM = 25


def rows(data: bytes) -> list[dict]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        text = archive.read(next(n for n in archive.namelist() if n.endswith(".txt"))).decode("utf-8")
    return [dict(zip(COLUMNS, line)) for line in csv.reader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE)]


def point(wkt: str) -> tuple[float, float] | None:
    """`Point(4.35 50.85)` → (lat, lon)."""
    try:
        lon, lat = wkt[wkt.index("(") + 1:wkt.index(")")].split()
        return float(lat), float(lon)
    except ValueError:
        return None


def select(cities: list[dict], airports: list[dict], countries: set[str]) -> list[dict]:
    large = Grid([a for a in airports if a["size"] == "large"])
    chosen = []
    for city in cities:
        if countries and city["country"] not in countries:
            continue
        population = int(city["population"] or 0)
        lat, lon = float(city["latitude"]), float(city["longitude"])
        if city["feature_code"] == "PPLC" or population >= 300_000 or population >= 50_000 and large.near(lat, lon, 30):
            chosen.append(city)
    return chosen


def build_records(cities: list[dict], airports: list[dict], stations: list[dict], unesco: list[tuple[float, float]], curated: dict) -> list[dict]:
    airport_grid, station_grid = Grid(airports), Grid(stations)
    unesco_grid = Grid([{"lat": lat, "lon": lon} for lat, lon in unesco])
    records = []
    for city in cities:
        lat, lon = float(city["latitude"]), float(city["longitude"])
        nearby = airport_grid.near(lat, lon, 250)[:3]
        if not nearby:
            nearby = sorted(((km(lat, lon, a["lat"], a["lon"]), a) for a in airports), key=lambda p: p[0])[:1]
        trains = station_grid.near(lat, lon, 30)[:3]
        sites = len(unesco_grid.near(lat, lon, UNESCO_KM))
        identifier = int(city["geonameid"])
        extra = curated.get(identifier) or {}
        tags = sorted(set(extra.get("tags", [])) | ({"unesco"} if sites else set()))
        records.append({
            "id": identifier, "name": city["name"], "country": city["country"], "admin1": city["admin1"] or None,
            "lat": round(lat, 4), "lon": round(lon, 4), "timeZone": city["timezone"], "population": int(city["population"] or 0),
            "isCapital": city["feature_code"] == "PPLC",
            "nearestAirports": [{"iata": a["iata"], "km": round(d)} for d, a in nearby],
            "nearestStations": [{"id": s["id"], "km": round(d, 1)} for d, s in trains],
            "unescoSitesNearby": sites, "tags": tags,
            **{key: extra[key] for key in ("bestMonths", "avoidMonths", "notes") if key in extra}})
    return sorted(records, key=lambda r: r["id"])


def curated_destinations() -> dict[int, dict]:
    path = CURATED / "destinations.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None
    return {int(entry["geonameId"]): entry for entry in (data or {}).get("destinations") or []}


def build(ctx: Context, current: Current, previous) -> Built:
    airports, stations = current.get("airports") or [], current.get("stations") or []
    countries = {c["iso2"] for c in current.get("countries") or []}
    cities = select(rows(ctx.fetch(URL)), airports, countries)
    unesco = [p for row in ctx.sparql(UNESCO_QUERY) if (p := point(row["coord"]))]
    records = build_records(cities, airports, stations, unesco, curated_destinations())
    today = ctx.today.isoformat()
    return Built(records, {"sourceDates": {"geonames-cities15000": today, "wikidata": today}})
