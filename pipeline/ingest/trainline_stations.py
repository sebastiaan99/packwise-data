"""Train stations of Europe from Trainline's stations.csv (ODbL 1.0), the same selection as the app's stations.json.

The source also has bus and coach stops, airports and cities. What counts as a train station is decided by the codes
railways use. "Main station" is not reliable in the source; the size of a station comes from the railways that sell
tickets there and how well known its city is.
"""
from __future__ import annotations

import csv
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

from ..core import Context

SOURCE_ID = "trainline-stations"
URL = "https://raw.githubusercontent.com/trainline-eu/stations/master/stations.csv"


def fetch(ctx: Context) -> Path:
    return ctx.save(SOURCE_ID, "stations.csv", URL)


RAIL_IDS = ["sncf", "entur", "db", "cff", "obb", "trenitalia", "ntv", "renfe", "cercanias", "atoc", "benerail", "westbahn"]
# The number Deutsche Bahn gives a station starts with the code of its railway. Other numbers are bus stops.
DB_RAIL = re.compile(r"^(1[0]|2[0-9]|5[0-9]|6[0-9]|7[0-9]|8[0-9]|94)\d{5}$")
NOT_A_TRAIN = re.compile(r"\bbuss?\b|bussterminal|busbahnhof|autobus|autobuz|gare routière|\btram\b|metrolink|supertram|\bzob\b|harderbahn|autosilo| post$|beauvais|\(gr\)|frontière|jernbanetorget", re.I)
# Here the source marks many real stations as "not for sale". In the other countries those are closed or for freight.
ALSO_UNSOLD = {"SE", "FI", "NO", "HU", "RS", "PT", "DK", "NL", "SK", "CZ", "PL", "SI", "GR", "RO", "BG", "HR", "LV", "LT", "EE"}
LANGUAGES = ["en", "nl", "fr", "de", "es", "it"]
# Missing or unclear in the source, and places people do travel to.
NAMES = {"Helsinki asema": "Helsinki", "Poznan Gl": "Poznań Główny"}

# Brussels has two names for everything. The source only knows the French ones.
DUTCH = {"Bruxelles-Midi": "Brussel-Zuid", "Bruxelles-Nord": "Brussel-Noord", "Bruxelles-Central": "Brussel-Centraal", "Bruxelles-Luxembourg": "Brussel-Luxemburg",
         "Bruxelles-Chapelle": "Brussel-Kapellekerk", "Bruxelles-Congrès": "Brussel-Congres", "Bruxelles-Schuman": "Brussel-Schuman", "Bruxelles-Ouest": "Brussel-West"}


def is_rail(row):
    name, country, uic, db = row["name"], row["country"], row["uic"], row["db_id"]
    if NOT_A_TRAIN.search(name):
        return False
    if country == "CH":
        # Numbers above 8509999 are buses, boats and cable cars.
        return any(re.match(r"^850\d{4}$", code) for code in (uic, db))
    if uic or DB_RAIL.match(db):
        return True
    if re.search(r"airport|lufthavn|aeropuerto", name, re.I):
        return False
    return bool(country == "AT" and row["obb_id"].startswith("81") and re.search(r"(Bahnhof|Bahnhst)$", name)
                or country == "IT" and row["obb_id"].startswith("83")
                or country == "ES" and row["cercanias_id"]
                or country in ("GB", "IE") and row["atoc_id"]
                or row["entur_id"] and re.search(r"(stasjon|station| S)$", name, re.I))


def tidy(name, country):
    """Without the word for station behind it. The app already says that it is one."""
    endings = {"AT": r" (Bahnhof|Bahnhst)$", "CH": r" (Bahnhof|Gare|Stazione)$", "NO": r" stasjon$", "FI": r" asema$", "SE": r" [Ss]tation$", "DK": r" St\.$"}
    name = re.sub(r"\s+", " ", NAMES.get(name, name)).strip()
    name = re.sub(r"Centralstation$", "Central", name)
    return re.sub(endings[country], "", name) if country in endings else name


def plain(name):
    """For comparing. A separate platform is the same station."""
    name = re.sub(r"\s*(\((S|peron|Bahnsteige?|tief|oben|unten)\b[^)]*\)|Gleis .*)$", "", name)
    return re.sub(r"[\W_]+", "", name).lower()


def distance(a, b):
    """Kilometers, good enough for places close together."""
    return math.hypot((a["lat"] - b["lat"]) * 111, (a["lon"] - b["lon"]) * 111 * math.cos(math.radians(a["lat"])))


def parse(raw: Path, capitals: dict[str, str] | None = None, **_) -> list[dict]:
    """`capitals`: ISO2 → capital in English, from the countries dataset. The capital's stations rank higher."""
    capitals = capitals or {}
    with open(raw, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    by_id = {row["id"]: row for row in rows}
    siblings = Counter(row["parent_station_id"] for row in rows if row["parent_station_id"] and row["uic"])
    cities = {(row["country"], row["name"]): row for row in rows if row["is_city"] == "t" and row["is_suggestable"] == "t"}
    found = []
    for row in rows:
        sold = row["is_suggestable"] == "t"
        if row["same_as"] or not row["latitude"] or not row["time_zone"] or not is_rail(row):
            continue
        if not sold and not (row["country"] in ALSO_UNSOLD and (row["uic"] or DB_RAIL.match(row["db_id"]))):
            continue
        # Some stations in a city are not tied to it: "Bruxelles-Schuman" belongs to "Bruxelles".
        parent = by_id.get(row["parent_station_id"]) or (cities.get((row["country"], row["name"].split("-")[0])) if "-" in row["name"] and row["is_city"] != "t" else None)
        name = tidy(row["name"], row["country"])
        # "Main station" is not reliable in the source. What tells more: railways that sell tickets there, coach companies that
        # go to the city, names of the city in other languages, and more stations in the same city.
        place = parent or row
        sellers = sum(row[f"{key}_is_enabled"] == "t" for key in RAIL_IDS if f"{key}_is_enabled" in row)
        coaches = sum(place[f"{key}_is_enabled"] == "t" for key in ("busbud", "distribusion", "flixbus"))
        translated = min(3, len({place[f"info:{language}"] for language in LANGUAGES if place[f"info:{language}"] and place[f"info:{language}"] != place["name"]}))
        is_central = bool(re.search(r"\b(Hbf|HB|Centraal|Central|Centrale|Termini|hl\.n\.|Główn[ay]|Glavni)", name)) or bool(parent) and parent["name"] == name or row["is_city"] == "t"
        is_main = row["is_main_station"] == "t"
        own = sellers + 2 * is_central + 2 * is_main
        capital = capitals.get(row["country"])
        of_city = coaches + translated + min(3, siblings[row["parent_station_id"]] // 2) + (4 if capital and capital in (place["info:en"], place["name"]) else 0)
        # What people call the city in their own language, also when only the city itself has those names.
        others = [place[f"info:{language}"] for place in (row, parent) if place for language in LANGUAGES] + ([parent["name"]] if parent else []) + ([DUTCH[name]] if name in DUTCH else [])
        found.append({"id": row["id"], "name": name, "city": parent["name"] if parent else None, "english": row["info:en"] or (parent or {}).get("info:en") or None, "others": others, "country": row["country"],
                      "lat": round(float(row["latitude"]), 4), "lon": round(float(row["longitude"]), 4), "timeZone": row["time_zone"], "weight": own, "ofCity": of_city, "isMain": is_main, "isKnown": parent is not None and name.startswith(parent["name"]) and sum(bool(row[f"{key}_id"]) for key in RAIL_IDS) >= 4, "place": place["id"], "isCity": row["is_city"] == "t"})

    # What makes a city important counts for its main stations, not for every stop in the suburbs.
    best = {}
    for station in found:
        if station["place"] not in best or station["weight"] > best[station["place"]]["weight"]:
            best[station["place"]] = station
    for station in found:
        if station["isMain"] or best[station["place"]] is station:
            station["weight"] += station.pop("ofCity")
        elif station["isKnown"]:
            # Such as London Euston or Paris Gare de Lyon: not the first of the city, but not a stop in a suburb either.
            station["weight"] = max(station["weight"], 4)

    # The same station can be in the source twice, and a city can have the code of its station.
    found.sort(key=lambda s: (s["isCity"], -s["weight"], int(s["id"])))
    kept, near = [], defaultdict(list)
    for station in found:
        cell = (round(station["lat"] * 10), round(station["lon"] * 10))
        around = [other for x in (-1, 0, 1) for y in (-1, 0, 1) for other in near[(cell[0] + x, cell[1] + y)]]
        if any(plain(other["name"]) == plain(station["name"]) and distance(other, station) < 3 for other in around):
            continue
        if station["isCity"] and any(distance(other, station) < 10 and other["name"].startswith(station["name"]) for other in around):
            continue
        kept.append(station)
        near[cell].append(station)

    stations = []
    for station in sorted(kept, key=lambda s: (s["country"], s["name"], int(s["id"]))):
        known = station["name"].lower()
        # Other names to find it by, only when they add something.
        others = sorted({name for name in station["others"] if name and name.lower() not in known})
        entry = {"id": int(station["id"]), "name": station["name"], "country": station["country"], "lat": station["lat"], "lon": station["lon"], "timeZone": station["timeZone"], "size": 3 if station["weight"] >= 13 else 2 if station["weight"] >= 9 else 1 if station["weight"] >= 4 else 0}
        city = station["english"] or station["city"]
        if city and city.lower() not in known:
            entry["city"] = city
        if others:
            entry["otherNames"] = others
        stations.append(entry)
    return stations
