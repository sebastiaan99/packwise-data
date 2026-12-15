"""Airlines from Wikidata (CC0): current airlines with an IATA code. OpenFlights (ODbL) only fills missing names.

PackWise's own corrections in data/curated/airlines.json win: fixed codes and names, alliance members,
and airlines that no longer fly. Same fields as the app's airlines.json.
"""
from __future__ import annotations

import csv
import io
import json
import re

from ..core import CURATED, Context
from ..base import Built, Current

# Wikidata properties, looked up once: P229 IATA airline designator, P230 ICAO airline designator,
# P576 dissolved, P17 country, P297 ISO 3166-1 alpha-2, P114 airline alliance.
QUERY = """
SELECT ?item ?iata ?icao ?name ?iso ?links WHERE {
  ?item wdt:P229 ?iata .
  FILTER NOT EXISTS { ?item wdt:P576 ?dissolved }
  OPTIONAL { ?item wdt:P230 ?icao }
  OPTIONAL { ?item wdt:P17 ?country . ?country wdt:P297 ?iso }
  OPTIONAL { ?item rdfs:label ?name FILTER(lang(?name) = "en") }
  ?item wikibase:sitelinks ?links .
}"""
OPENFLIGHTS = "https://raw.githubusercontent.com/jpatokal/openflights/master/data/airlines.dat"
CODE = re.compile(r"^(?![0-9]{2}$)[A-Z0-9]{2}$")


def choose(rows: list[dict]) -> dict[str, dict]:
    """One airline per IATA code: codes get reused, so the best-known one (most Wikipedia articles) wins."""
    best: dict[str, dict] = {}
    for row in rows:
        iata = row.get("iata", "").strip().upper()
        if not CODE.match(iata):
            continue
        score = (int(row.get("links", 0)), bool(row.get("icao")), bool(row.get("name")))
        if iata not in best or score > best[iata]["score"]:
            best[iata] = {"score": score, "iata": iata, "icao": (row.get("icao") or "").upper() or None,
                          "name": row.get("name"), "country": row.get("iso"), "item": row["item"].rsplit("/", 1)[-1]}
    return best


def openflights_names(data: bytes) -> dict[str, str]:
    names = {}
    for line in csv.reader(io.StringIO(data.decode("utf-8", "replace")), escapechar="\\"):
        if len(line) >= 8 and line[7] == "Y" and CODE.match(line[3]):
            names.setdefault(line[3], line[1].strip())
    return names


def merge(best: dict[str, dict], curated: dict, fill_names: dict[str, str], countries: set[str]) -> list[dict]:
    alliance = {code: name for name, codes in curated["alliances"].items() for code in codes}
    removed = {name.lower() for name in curated["removeNames"]}
    airlines = {}
    for iata, row in best.items():
        name = row["name"] or fill_names.get(iata)
        if not name or name.lower() in removed:
            continue
        country = row["country"] if row["country"] in countries or not countries else None
        icao = row["icao"] if row["icao"] and re.fullmatch(r"[A-Z]{3}", row["icao"]) else None
        airlines[iata] = {"iata": iata, "icao": icao, "name": name, "country": country, "alliance": alliance.get(iata), "source": "wikidata"}
    for fix in curated["fixes"]:
        airlines[fix["iata"]] = {**fix, "alliance": alliance.get(fix["iata"]), "source": "packwise"}
    return sorted(airlines.values(), key=lambda a: (a["name"].lower(), a["iata"]))


def build(ctx: Context, current: Current, previous) -> Built:
    curated = json.loads((CURATED / "airlines.json").read_text(encoding="utf-8"))
    best = choose(ctx.sparql(QUERY))
    fill = openflights_names(ctx.fetch(OPENFLIGHTS)) if any(not row["name"] for row in best.values()) else {}
    countries = {c["iso2"] for c in current.get("countries") or []}
    records = merge(best, curated, fill, countries)
    missing = sorted(set(curated["required"]) - {a["iata"] for a in records})
    if missing:
        raise ValueError(f"airlines needed for baggage presets are missing: {', '.join(missing)}")
    today = ctx.today.isoformat()
    return Built(records, {"sourceDates": {"wikidata-airlines": today, **({"openflights": today} if fill else {})}})
