"""Release notes: what changed, as short strings people can read (the app shows them under "What's changed")."""
from __future__ import annotations

import json

LIMIT_PER_DATASET = 200
TITLES = {"airports": ("Airport", "Luchthaven"), "stations": ("Station", "Station"), "countries": ("Country", "Land"),
          "visa_BE": ("Visa", "Visum"), "fx": ("Exchange rate", "Wisselkoers"), "airlines": ("Airline", "Luchtvaartmaatschappij"),
          "holidays": ("Holiday", "Feestdag"), "priceLevels": ("Price level", "Prijsniveau"), "fuel": ("Fuel", "Brandstof"),
          "tolls": ("Vignette", "Vignet"), "trainsNight": ("Night train", "Nachttrein"), "destinations": ("Destination", "Bestemming"),
          "climate": ("Climate", "Klimaat"), "sea": ("Sea temperature", "Zeetemperatuur"), "routes": ("Route", "Route"),
          "evCharging": ("Charging", "Laden")}


def name_of(dataset: str, record: dict) -> str:
    if dataset == "airports":
        return f"{record['iata']} {record['name']}"
    if dataset == "routes":
        return f"{record['origin']} → {record['destination']} ({record.get('airline') or record.get('airlineName')})"
    if dataset == "tolls":
        return f"{record['country']} {record['duration'].replace('_', ' ')}"
    if dataset == "holidays":
        return f"{record['country']} {record['date']} {record['name']['en']}"
    name = record.get("name")
    name = name.get("en") if isinstance(name, dict) else name
    country = record.get("country")
    if name:
        return f"{name} ({country})" if country and dataset not in ("airlines", "countries") else str(name)
    for field in ("currency", "iso2", "country", "iata", "id"):
        if record.get(field) not in (None, ""):
            return str(record[field])
    return "?"


def show(value) -> str:
    if isinstance(value, dict) and "value" in value and "verified" in value:
        value = value["value"]
    if isinstance(value, list):
        value = ", ".join(map(str, value[:6])) + ("…" if len(value) > 6 else "")
    if isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False)
    text = "–" if value is None else str(value)
    return text if len(text) <= 80 else text[:79] + "…"


def entry(dataset: str, op: str, key, old: dict | None, new: dict | None, source: str | None = None) -> dict:
    record = new or old or {}
    title_en, title_nl = TITLES.get(dataset, (dataset, dataset))
    label = record["name"] if key == "*" else name_of(dataset, record)
    result = {"op": op, "key": str(key), "label": {"en": f"{title_en} · {label}", "nl": f"{title_nl} · {label}"}}
    if op == "update":
        fields = [f for f in sorted(set(old) | set(new)) if old.get(f) != new.get(f)]
        result["fields"] = fields
        result["old"] = "; ".join(f"{f}: {show(old.get(f))}" for f in fields[:4])
        result["new"] = "; ".join(f"{f}: {show(new.get(f))}" for f in fields[:4])
    elif op == "add":
        result["new"] = label
    else:
        result["old"] = label
    if source:
        result["sourceUrl"] = source
    return result


def release_notes(applied: dict[str, list[dict]], release_id: str, published_at: str) -> dict:
    datasets = {}
    for dataset, changes in applied.items():
        entries = [entry(dataset, c["op"], c["key"], c["old"], c["new"]) for c in changes[:LIMIT_PER_DATASET]]
        if entries:
            datasets[dataset] = entries
            if len(changes) > LIMIT_PER_DATASET:
                datasets[dataset].append({"op": "more", "key": "", "label": {"en": f"and {len(changes) - LIMIT_PER_DATASET} more", "nl": f"en nog {len(changes) - LIMIT_PER_DATASET}"}})
    return {"releaseId": release_id, "publishedAt": published_at, "datasets": datasets}


def counts(applied: dict[str, list[dict]]) -> dict[str, dict[str, int]]:
    return {d: {op: sum(1 for c in changes if c["op"] == op) for op in ("add", "update", "remove")} for d, changes in applied.items() if changes}
