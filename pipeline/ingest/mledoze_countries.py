"""Countries from mledoze/countries (ODbL 1.0), enriched with PackWise's own table (data/curated/).

Same fields as the app's bundled countries.json. Every enriched value carries "verified"; it stays false until
two sources agree (plugs_checked.json) or someone checks it against an official source.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..core import CURATED, Context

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
