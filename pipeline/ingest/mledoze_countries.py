"""Countries from mledoze/countries (ODbL 1.0), enriched with PackWise's own table (data/curated/).

Same fields as the app's bundled countries.json. Every enriched value carries "verified"; it stays false until
two sources agree (plugs_checked.json) or someone checks it against an official source.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..core import CURATED, Context
from ..base import Built, Current

SOURCE_ID = "mledoze-countries"
URL = "https://raw.githubusercontent.com/mledoze/countries/master/countries.json"

TIPPING = {"n": "none", "r": "roundUp", "a": "5-10", "b": "10-15", "c": "15-20"}
WATER = {"y": "yes", "n": "no", "v": "varies"}
# Adapter types to bring when none of your plugs fit, where the general order below is wrong.
PRIMARY_OVERRIDES = {"ZA": ["M", "N"], "MV": ["G"], "BD": ["G"], "BW": ["M"], "JP": ["A"], "TW": ["A"], "PH": ["A"],
                     "PE": ["A"], "BO": ["A"], "AR": ["I"], "CN": ["I"], "CL": ["L"], "TH": ["O"], "ER": ["L"]}
PRIMARY_ORDER = "GIMDNJLHBAOEFKC"
FITS_BELGIAN_PLUG = set("EFK")


class MissingEnrichment(ValueError):
    pass


def fetch(ctx: Context) -> Path:
    return ctx.save(SOURCE_ID, "countries.json", URL)


def enrichment_rows():
    """`ISO2 | plugs | volt | Hz | general/police/ambulance | tipping | tap water | dress note` lines."""
    for line in (CURATED / "countries_enrichment.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            cells = [c.strip() for c in line.split("|")]
            yield cells + [""] * (8 - len(cells))


def primary(code: str, plugs: str) -> list[str]:
    return PRIMARY_OVERRIDES.get(code) or [next(p for p in PRIMARY_ORDER if p in plugs)]


def enrichment() -> dict[str, dict]:
    checked = json.loads((CURATED / "plugs_checked.json").read_text(encoding="utf-8"))
    static = json.loads((CURATED / "countries_static.json").read_text(encoding="utf-8"))
    extra = {}
    for iso, plugs, volt, hz, emergency, tip, water, dress in enrichment_rows():
        general, police, ambulance = [None if n == "-" else n for n in emergency.split("/")]
        fits = (bool(FITS_BELGIAN_PLUG & set(plugs)) or plugs == "C") and iso not in ("MV", "BD")
        extra[iso] = {
            "plugTypes": {"value": list(plugs), "verified": iso in checked["plugs"]},
            "primaryPlugTypes": {"value": ["C", "E"] if fits and "E" in plugs else ["F"] if fits and "F" in plugs else primary(iso, plugs), "verified": False},
            "adapterFromBelgium": {"value": [] if fits else primary(iso, plugs), "verified": False},
            "voltage": {"value": int(volt), "verified": iso in checked["power"]},
            "frequency": {"value": int(hz), "verified": iso in checked["power"]},
            "emergency": {"value": {"general": general, "police": police, "ambulance": ambulance}, "verified": False},
            "tipping": {"value": TIPPING[tip], "verified": False},
            "tapWater": {"value": WATER[water], "verified": False},
            "drivingSide": {"value": "left" if iso in static["drivesLeft"] else "right", "verified": False},
            "dressNote": {"value": static["dressNotes"][dress], "verified": False} if dress else None,
        }
    return extra


def parse(raw: Path, **_) -> list[dict]:
    source = json.loads(raw.read_text(encoding="utf-8"))
    extra = enrichment()
    missing = sorted(c["cca2"] for c in source if c["cca2"] not in extra)
    if missing:
        raise MissingEnrichment(f"New in the source, not yet in data/curated/countries_enrichment.txt: {', '.join(missing)}")
    countries = []
    for c in sorted(source, key=lambda c: c["cca2"]):
        suffixes = c["idd"].get("suffixes") or []
        calling = c["idd"].get("root", "") + (suffixes[0] if len(suffixes) == 1 else "")
        countries.append({
            "iso2": c["cca2"], "iso3": c["cca3"],
            "name": {"en": c["name"]["common"], "nl": c["translations"].get("nld", c["name"])["common"]},
            "flag": "".join(chr(0x1F1E6 + ord(letter) - 65) for letter in c["cca2"]),
            "currencies": [{"code": k, "name": v["name"], "symbol": v.get("symbol", k)} for k, v in (c["currencies"] or {}).items()],
            "callingCode": calling or None, "capital": (c["capital"] or [None])[0] or None,
            "region": c["region"], "subregion": c["subregion"] or None, "languages": list(c["languages"].values()),
            "landlocked": c["landlocked"], "areaKm2": max(0, c["area"]),
            # The usual count of 195: members of the United Nations, Vatican City and Palestine. The rest are territories.
            "isCountry": bool(c["independent"]) or c["cca2"] == "PS", "lat": c["latlng"][0], "lon": c["latlng"][1], **extra[c["cca2"]]})
    return countries


# Wikidata (CC0) as a second opinion. Where it agrees with PackWise's table, the value counts as checked.
# Properties: P297 ISO 3166-1 alpha-2, P2853 electrical plug type, P2884 mains voltage, P1622 driving side.
FACTS_QUERY = """
SELECT ?iso ?plugLabel ?volt ?sideLabel WHERE {
  ?country wdt:P297 ?iso .
  OPTIONAL { ?country wdt:P2853 ?plug }
  OPTIONAL { ?country wdt:P2884 ?volt }
  OPTIONAL { ?country wdt:P1622 ?side }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}"""
# Wikidata names plugs by standard. Some standards cover two letters (BS 546 is D for 5 A and M for 15 A).
PLUG_NAMES = [(r"NEMA 1-15|\bType A\b", "A"), (r"NEMA 5-15|\bType B\b", "B"), (r"Europlug|CEE 7/16|\bType C\b", "C"),
              (r"BS 546", "DM"), (r"\bType D\b", "D"), (r"CEE 7/5|\bType E\b", "E"), (r"Schuko|CEE 7/4|\bType F\b", "F"),
              (r"BS 1363|\bType G\b", "G"), (r"SI 32|\bType H\b", "H"), (r"AS/NZS 3112|\bType I\b", "I"), (r"SEV 1011|\bType J\b", "J"),
              (r"107-2-D1|\bType K\b", "K"), (r"CEI 23-50|\bType L\b", "L"), (r"\bType M\b", "M"), (r"IEC 60906-1|NBR 14136|\bType N\b", "N"),
              (r"TIS 166|\bType O\b", "O")]


def plug_letters(label: str) -> set[str]:
    import re
    return {letter for pattern, letters in PLUG_NAMES if re.search(pattern, label) for letter in letters}


def wikidata_facts(rows: list[dict]) -> dict[str, dict]:
    facts: dict[str, dict] = {}
    for row in rows:
        entry = facts.setdefault(row["iso"], {"plugs": {}, "volts": set(), "sides": set()})
        if row.get("plugLabel") and (letters := plug_letters(row["plugLabel"])):
            entry["plugs"][row["plugLabel"]] = letters
        if row.get("volt"):
            entry["volts"].add(round(float(row["volt"])))
        if row.get("sideLabel") in ("left", "right"):
            entry["sides"].add(row["sideLabel"])
    return facts


def confirm(countries: list[dict], facts: dict[str, dict]) -> tuple[list[dict], list[str]]:
    """Marks values Wikidata agrees with as verified. Never changes a value and never un-verifies: differences are reported."""
    notes = []
    for country in countries:
        fact = facts.get(country["iso2"])
        if not fact:
            continue
        side = country["drivingSide"]
        if fact["sides"]:
            if fact["sides"] == {side["value"]}:
                side["verified"] = True
            else:
                notes.append(f"{country['iso2']} driving side: PackWise {side['value']}, Wikidata {'/'.join(sorted(fact['sides']))}")
        volt = country["voltage"]
        if fact["volts"]:
            if any(abs(v - volt["value"]) <= 10 for v in fact["volts"]):
                volt["verified"] = True
            else:
                notes.append(f"{country['iso2']} voltage: PackWise {volt['value']}, Wikidata {sorted(fact['volts'])}")
        plugs = set(country["plugTypes"]["value"])
        options = list(fact["plugs"].values())
        if options:
            agrees = all(option & plugs for option in options) and all(any(letter in option for option in options) for letter in plugs)
            if agrees:
                country["plugTypes"]["verified"] = True
            elif not country["plugTypes"]["verified"]:
                notes.append(f"{country['iso2']} plugs: PackWise {''.join(sorted(plugs))}, Wikidata {', '.join(sorted(fact['plugs']))}")
    return countries, notes


def build(ctx: Context, current: Current, previous) -> Built:
    records = parse(fetch(ctx))
    today = ctx.today.isoformat()
    try:
        records, notes = confirm(records, wikidata_facts(ctx.sparql(FACTS_QUERY)))
        dates = {SOURCE_ID: today, "wikidata": today}
    except Exception as error:  # Wikidata is a second opinion; without it the table is still published
        notes, dates = [f"Wikidata not checked: {error}"], {SOURCE_ID: today}
    return Built(records, {"sourceDates": dates, "notes": notes})
