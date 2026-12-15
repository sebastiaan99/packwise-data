"""Price levels per country, Belgium = 100: what the same shopping basket costs there.

Eurostat (PPP, about 37 European countries) for household consumption and for restaurants and hotels;
the World Bank for every other country (household consumption only). Both rebased so Belgium is 100.
"""
from __future__ import annotations

from ..core import Context
from ..base import Built, Current

EUROSTAT = ("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_ppp_ind"
            "?format=JSON&lang=en&na_item=PLI_EU27_2020&ppp_cat=E011&ppp_cat=A0111&lastTimePeriod=1")
WORLD_BANK = "https://api.worldbank.org/v2/country/all/indicator/PA.NUS.PRVT.PLI?format=json&mrnev=1&per_page=400"
# Eurostat categories: E011 household final consumption expenditure, A0111 restaurants and hotels.
GENERAL, RESTAURANTS = "E011", "A0111"
# Eurostat's own codes that differ from ISO 3166-1.
EUROSTAT_ISO = {"EL": "GR", "UK": "GB"}


def jsonstat(data: dict) -> tuple[dict[tuple[str, str], float], str]:
    """{(category, geo): value} from a JSON-stat 2.0 answer with one time period."""
    dims, sizes = data["id"], data["size"]
    index = {d: data["dimension"][d]["category"]["index"] for d in ("ppp_cat", "geo")}
    strides, stride = {}, 1
    for d, size in zip(reversed(dims), reversed(sizes)):
        strides[d] = stride
        stride *= size
    values = {}
    for cat, i in index["ppp_cat"].items():
        for geo, j in index["geo"].items():
            position = i * strides["ppp_cat"] + j * strides["geo"]
            value = data["value"].get(str(position)) if isinstance(data["value"], dict) else data["value"][position]
            if value is not None:
                values[(cat, EUROSTAT_ISO.get(geo, geo))] = float(value)
    return values, next(iter(data["dimension"]["time"]["category"]["index"]))


def build(ctx: Context, current: Current, previous) -> Built:
    eurostat, year = jsonstat(ctx.json(EUROSTAT))
    bank = ctx.json(WORLD_BANK)[1]
    iso3 = {c["iso3"]: c["iso2"] for c in current.get("countries") or []}
    base_eu = eurostat[(GENERAL, "BE")]
    base_eu_rest = eurostat.get((RESTAURANTS, "BE"))
    records = {}
    for (cat, geo), value in eurostat.items():
        if cat != GENERAL or len(geo) != 2 or geo not in iso3.values():
            continue
        rest = eurostat.get((RESTAURANTS, geo))
        records[geo] = {"country": geo, "general": round(value / base_eu * 100, 1),
                        "restaurantsAccommodation": round(rest / base_eu_rest * 100, 1) if rest and base_eu_rest else round(value / base_eu * 100, 1),
                        "year": int(year[:4]), "basis": "eurostat"}
    belgium = next(row["value"] for row in bank if row["countryiso3code"] == "BEL")
    bank_years = []
    for row in bank:
        code = iso3.get(row["countryiso3code"])
        if not code or row["value"] is None or code in records:
            continue
        level = round(row["value"] / belgium * 100, 1)
        records[code] = {"country": code, "general": level, "restaurantsAccommodation": level, "year": int(row["date"]), "basis": "worldbank"}
        bank_years.append(int(row["date"]))
    today = ctx.today.isoformat()
    return Built(sorted(records.values(), key=lambda r: r["country"]), {"sourceDates": {"eurostat-ppp": today, "worldbank-pli": today}})
