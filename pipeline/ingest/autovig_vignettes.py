"""Motorway vignettes (time-based road tolls) per country, from Autovig (CC BY 4.0).

Autovig compiles the official prices of each national operator and links the source of every price.
Prices in another currency get a euro amount with the day's ECB rate. Distance-based tolls (France, Italy…)
come from the agent (task T3, phase P5).
"""
from __future__ import annotations

from ..core import Context
from ..base import Built, Current

BASE = "https://autovig.eu"
INDEX = BASE + "/data/v1/index.json"


def parse(country: dict, rates: dict[str, float]) -> list[dict]:
    code = country["countryCode"].upper()
    records = []
    for price in country.get("pricing") or []:
        currency = price["currency"].upper()
        rate = 1.0 if currency == "EUR" else rates.get(currency)
        base = "/".join(filter(None, [code, price["vehicleClass"], price["duration"], price.get("emissionClass"), price.get("validFrom") or ""]))
        identifier, n = base, 2
        while any(r["id"] == identifier for r in records):  # another variant the source distinguishes in a field we don't keep
            identifier, n = f"{base}#{n}", n + 1
        records.append({
            "id": identifier, "country": code, "duration": price["duration"], "vehicleClass": price["vehicleClass"],
            "emissionClass": price.get("emissionClass"),
            "amount": price["amount"], "currency": currency, "amountEUR": round(price["amount"] / rate, 2) if rate else None,
            "validFrom": price.get("validFrom"), "validTo": price.get("validTo"),
            "operator": (country.get("operator") or {}).get("name"), "buyUrl": country.get("officialBuyUrl"),
            "sourceUrl": price.get("sourceUrl"), "verifiedAt": price.get("verifiedAt")})
    return records


def build(ctx: Context, current: Current, previous) -> Built:
    rates = {r["currency"]: r["perEUR"] for r in current.get("fx") or []}
    index = ctx.json(INDEX)
    records = []
    for entry in index["countries"]:
        records += parse(ctx.json(BASE + entry["path"]), rates)
        ctx.pause(0.3)
    return Built(sorted(records, key=lambda r: r["id"]), {"sourceDates": {"autovig-vignettes": index["generatedAt"][:10]}})
