"""Checks a dataset before it may be published. Any problem keeps the previous version online.

Kept here with tests: the JSON Schema, unique keys, links to other datasets, plausibility rules and size guards.
"""
from __future__ import annotations

import json
from functools import cache

from jsonschema import Draft202012Validator, FormatChecker

from .core import SCHEMAS, canonical
from .datasets import DATASETS

MAX_BYTES = 10 * 1024 * 1024
MAX_SHRINK = 0.05
# A first release must at least look complete. Later runs are guarded by MAX_SHRINK.
MIN_RECORDS = {"countries": 240, "airports": 3000, "stations": 15000, "visa_BE": 150, "fx": 20}
EXPECTED_TIME_ZONES = {"BRU": "Europe/Brussels", "JNB": "Africa/Johannesburg", "CPT": "Africa/Johannesburg", "JFK": "America/New_York"}
FX_MAX_DAILY_MOVE = 0.20
# Currencies that can move faster than the guard allows.
HYPERINFLATION = {"ARS", "VES", "ZWL", "SDG", "LBP", "TRY"}
# Rough sanity bounds, euro-based.
FX_BOUNDS = {"USD": (0.5, 2.5), "GBP": (0.4, 1.5), "CHF": (0.5, 2.0), "ZAR": (5, 60), "JPY": (50, 400)}


@cache
def validator(name: str) -> Draft202012Validator:
    schema = json.loads((SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


def problems(envelope: dict, previous: list[dict] | None, others: dict[str, list[dict] | None], strict: bool = True) -> list[str]:
    """Everything wrong with this envelope, as sentences. Empty when it may be published."""
    name = envelope["dataset"]
    found = [f"schema: {'/'.join(map(str, e.absolute_path)) or '(top)'}: {e.message[:200]}" for e in list(validator(name).iter_errors(envelope))[:20]]
    if found:
        return found
    records = envelope["records"]
    key = DATASETS[name].key
    keys = [r[key] for r in records]
    duplicates = sorted({str(k) for k in keys if keys.count(k) > 1}) if len(set(keys)) != len(keys) else []
    if duplicates:
        found.append(f"duplicate {key}: {', '.join(duplicates[:10])}")
    if len(canonical(envelope)) > MAX_BYTES:
        found.append(f"file larger than {MAX_BYTES // 1024 // 1024} MB")
    if strict and len(records) < MIN_RECORDS.get(name, 1):
        found.append(f"only {len(records)} records, expected at least {MIN_RECORDS[name]}")
    if previous and len(records) < len(previous) * (1 - MAX_SHRINK):
        found.append(f"shrinks from {len(previous)} to {len(records)} records (more than {MAX_SHRINK:.0%})")
    countries = {c["iso2"] for c in others.get("countries") or []}
    if countries and name in ("airports", "stations", "visa_BE"):
        field = "country"
        unknown = sorted({r[field] for r in records} - countries)
        if unknown:
            found.append(f"unknown country codes: {', '.join(unknown[:10])}")
    found += RULES.get(name, lambda *_: [])(records, previous)
    return found


def airports(records, previous):
    zones = {a["iata"]: a["timeZone"] for a in records}
    return [f"{iata} has time zone {zones[iata]}, expected {zone}" for iata, zone in EXPECTED_TIME_ZONES.items() if iata in zones and zones[iata] != zone]


def countries(records, previous):
    by_code = {c["iso2"]: c for c in records}
    found = []
    if "BE" in by_code and by_code["BE"]["plugTypes"]["value"] != ["C", "E"]:
        found.append("Belgium should have plug types C and E")
    if "ZA" in by_code and not {"M", "N"} & set(by_code["ZA"]["plugTypes"]["value"]):
        found.append("South Africa should have plug type M or N")
    return found


def fx(records, previous):
    found = []
    rates = {r["currency"]: r["perEUR"] for r in records}
    for currency, (low, high) in FX_BOUNDS.items():
        if currency in rates and not low <= rates[currency] <= high:
            found.append(f"{currency} at {rates[currency]} per euro is outside {low}–{high}")
    for old in previous or []:
        new = rates.get(old["currency"])
        if new and old["currency"] not in HYPERINFLATION and abs(new / old["perEUR"] - 1) > FX_MAX_DAILY_MOVE:
            found.append(f"{old['currency']} moves from {old['perEUR']} to {new} per euro (more than {FX_MAX_DAILY_MOVE:.0%})")
    return found


RULES = {"airports": airports, "countries": countries, "fx": fx}
