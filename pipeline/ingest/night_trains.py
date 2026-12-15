"""Night train lines in Europe from the Open Night Train Database by Back-on-Track Europe (ODbL 1.0).

Night train data © Back-on-Track Europe, Open Night Train Database (ODbL 1.0), back-on-track.eu.
Only the data is used, never the map artwork (CC BY-NC-ND).
"""
from __future__ import annotations

import json

from ..core import Context
from ..base import Built, Current

ROUTES = "https://raw.githubusercontent.com/Back-on-Track-eu/night-train-data/main/data/latest/routes.json"


def split(value: str, separator: str = ",") -> list[str]:
    return [part.strip() for part in (value or "").split(separator) if part.strip()]


def parse(data: bytes) -> list[dict]:
    records = []
    for route in json.loads(data).values():
        if route.get("is_active") != "Y":
            continue
        operators = [route.get(f"agency_{n}") for n in (1, 2, 3)]
        records.append({
            "id": int(route["route_id"]), "name": route.get("route_short_name") or "", "longName": route.get("route_long_name") or None,
            "from": route.get("origin_trip_0") or "", "to": route.get("destination_trip_0") or "",
            "operators": [o for o in operators if o] or split(route.get("agency_id", "")),
            "countries": split(route.get("countries", "")), "classes": split(route.get("classes", "")),
            "stops": route.get("route_desc") or None, "source": route.get("source") or None})
    return sorted(records, key=lambda r: r["id"])


def build(ctx: Context, current: Current, previous) -> Built:
    return Built(parse(ctx.fetch(ROUTES)), {"sourceDates": {"night-trains": ctx.today.isoformat()}})
