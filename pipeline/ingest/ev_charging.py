"""What charging an electric car costs per country.

- Public charging: the Dutch National Access Point (NDW, OCPI 2.2.1 tariffs and locations). Medians of the walk-up
  (ad-hoc) price per kWh for AC, DC and high-power DC (150 kW or more). OCPI prices exclude VAT; 21 % is added.
- Home or holiday-home charging: Eurostat household electricity prices incl. taxes, band DC (2,500–5,000 kWh).
- Other countries' public prices (eleport report, Tesla Supercharger) come from the agent (task T10, phase P5).
  Germany's access point needs a contract and Belgium's lists no open tariff feed, so they wait for that too.
Countries without public data get null; the app then uses the European median.
"""
from __future__ import annotations

import gzip
import json
import statistics
from collections import defaultdict

from ..core import Context
from ..base import Built, Current

NDW = "https://opendata.ndw.nu/"
EUROSTAT = ("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/nrg_pc_204"
            "?format=JSON&lang=en&nrg_cons=KWH2500-4999&tax=I_TAX&currency=EUR&lastTimePeriod=1")
NL_VAT = 0.21
EUROSTAT_ISO = {"EL": "GR", "UK": "GB"}


def tariff_prices(tariffs: list[dict]) -> dict[str, dict]:
    """Per tariff id: energy price per kWh incl. VAT, per-minute price and session fee, from the first unrestricted element."""
    prices = {}
    for tariff in tariffs:
        if tariff.get("type") not in (None, "AD_HOC_PAYMENT"):
            continue
        components = {}
        for element in tariff.get("elements") or []:
            if element.get("restrictions"):
                continue
            for part in element.get("price_components") or []:
                components.setdefault(part["type"], part)
            break
        energy = components.get("ENERGY")
        if not energy or not energy.get("price"):
            continue
        vat = (energy.get("vat") if energy.get("vat") is not None else NL_VAT * 100) / 100
        prices[tariff["id"]] = {"kwh": energy["price"] * (1 + vat),
                                "minute": (components.get("TIME", {}).get("price") or 0) / 60 * (1 + vat),
                                "flat": (components.get("FLAT", {}).get("price") or 0) * (1 + vat)}
    return prices


def nap_medians(locations: list[dict], prices: dict[str, dict]) -> dict:
    groups = defaultdict(list)
    minutes, fees = [], []
    for location in locations:
        for evse in location.get("evses") or []:
            for connector in evse.get("connectors") or []:
                tariff = next((prices[t] for t in connector.get("tariff_ids") or [] if t in prices), None)
                if not tariff:
                    continue
                power = connector.get("max_electric_power") or 0
                kind = "dc" if connector.get("power_type") == "DC" else "ac"
                groups[kind].append(tariff["kwh"])
                if kind == "dc" and power >= 150_000:
                    groups["hpc"].append(tariff["kwh"])
                minutes.append(tariff["minute"] > 0)
                if tariff["flat"] > 0:
                    fees.append(tariff["flat"])
    median = lambda values: round(statistics.median(values), 3) if values else None  # noqa: E731
    return {"acMedianPerKwh": median(groups["ac"]), "dcMedianPerKwh": median(groups["dc"]), "hpcMedianPerKwh": median(groups["hpc"]),
            "perMinuteCommon": bool(minutes) and sum(minutes) / len(minutes) > 0.25, "typicalSessionFee": median(fees),
            "sampleSize": sum(len(v) for k, v in groups.items() if k != "hpc")}


def household(data: dict) -> tuple[dict[str, float], str]:
    geo = data["dimension"]["geo"]["category"]["index"]
    stride = 1
    for d, size in zip(reversed(data["id"]), reversed(data["size"])):
        if d == "geo":
            break
        stride *= size
    values = data["value"]
    prices = {}
    for code, i in geo.items():
        value = values.get(str(i * stride)) if isinstance(values, dict) else values[i * stride]
        if value is not None and len(code) == 2:
            prices[EUROSTAT_ISO.get(code, code)] = round(float(value), 4)
    return prices, next(iter(data["dimension"]["time"]["category"]["index"]))


def build(ctx: Context, current: Current, previous) -> Built:
    home, semester = household(ctx.json(EUROSTAT))
    tariffs = json.loads(gzip.decompress(ctx.fetch(NDW + "charging_point_tariffs_ocpi.json.gz")))
    locations = json.loads(gzip.decompress(ctx.fetch(NDW + "charging_point_locations_ocpi.json.gz")))
    netherlands = nap_medians(locations if isinstance(locations, list) else locations.get("data", []),
                              tariff_prices(tariffs if isinstance(tariffs, list) else tariffs.get("data", [])))
    known = {c["iso2"] for c in current.get("countries") or []}
    today = ctx.today.isoformat()
    records = []
    for code in sorted(set(home) | {"NL"}):
        if known and code not in known:
            continue
        public = netherlands if code == "NL" else {}
        records.append({"country": code, "acMedianPerKwh": public.get("acMedianPerKwh"), "dcMedianPerKwh": public.get("dcMedianPerKwh"),
                        "hpcMedianPerKwh": public.get("hpcMedianPerKwh"), "perMinuteCommon": public.get("perMinuteCommon"),
                        "typicalSessionFee": public.get("typicalSessionFee"), "teslaSupercharger": None, "homePerKwh": home.get(code),
                        "idleFeeNote": None, "basis": "nap" if public else "eurostat", "sampleSize": public.get("sampleSize"),
                        "asOf": today if public else semester})
    return Built(records, {"sourceDates": {"nap-charging-nl": today, "eurostat-electricity": today}, "notes": [f"Household electricity prices of {semester}"]})
