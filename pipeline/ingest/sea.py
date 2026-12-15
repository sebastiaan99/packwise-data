"""Sea surface temperature per coastal destination and month, via Open-Meteo's marine API (CC BY 4.0).

The marine archive starts in 2022, so the averages have a short baseline (`baselineYears`). A destination is coastal
when the nearest sea cell of the marine model is within 30 km; inland destinations are remembered with `coastal: false`
so they aren't asked again. Built a part per run, like climate.

Open-Meteo weighs a request by its length: four years of hourly values cost about a hundred calls of the daily
allowance. So each place first gets a one-day question that only says where the nearest sea cell is; the long
question is asked only for coastal places (about a third).
"""
from __future__ import annotations

import statistics
import urllib.error
import urllib.parse
from collections import defaultdict
from datetime import date

from ..core import Context
from ..base import Built, Current
from ..geo import km

API = "https://marine-api.open-meteo.com/v1/marine"
FIRST_YEAR = 2022
COASTAL_KM = 30
STOP_SECONDS = 180  # stop this long before the run's deadline
PER_RUN = 200
PAUSE_SECONDS = 2


def period(today: date) -> str:
    return f"{FIRST_YEAR}-{today.year - 1}"


def monthly(hourly: dict) -> list[float | None]:
    values = defaultdict(list)
    for moment, value in zip(hourly["time"], hourly["sea_surface_temperature"]):
        if value is not None:
            values[int(moment[5:7])].append(value)
    return [round(statistics.fmean(values[m]), 1) if values[m] else None for m in range(1, 13)]


def ask(ctx: Context, destination: dict, start: str, end: str) -> dict | None:
    """Hourly sea temperature at the nearest sea cell, or None when there is no sea cell anywhere near."""
    query = urllib.parse.urlencode({"latitude": destination["lat"], "longitude": destination["lon"], "hourly": "sea_surface_temperature",
                                    "start_date": start, "end_date": end, "cell_selection": "sea", "timezone": "GMT"})
    try:
        return ctx.json(f"{API}?{query}")
    except urllib.error.HTTPError as error:
        if error.code == 400:
            return None
        raise


def incomplete(previous: list[dict] | None, current: Current) -> bool:
    done = {r["id"] for r in previous or [] if r["baselineYears"] == period(date.today())}
    return any(d["id"] not in done for d in current.get("destinations") or [])


def build(ctx: Context, current: Current, previous: list[dict] | None) -> Built:
    years = period(ctx.today)
    destinations = sorted(current.get("destinations") or [], key=lambda d: (not d["isCapital"], -d["population"], d["id"]))
    ids = {d["id"] for d in destinations}
    kept = {r["id"]: r for r in previous or [] if r["id"] in ids}
    todo = [d for d in destinations if kept.get(d["id"], {}).get("baselineYears") != years][:PER_RUN]
    notes = []
    for destination in todo:
        if ctx.time_left() < STOP_SECONDS:
            notes.append("Stopped in time for the run's time budget; the rest follows in the next runs.")
            break
        try:
            answer = ask(ctx, destination, f"{ctx.today.year - 1}-07-01", f"{ctx.today.year - 1}-07-01")
            distance = km(destination["lat"], destination["lon"], answer["latitude"], answer["longitude"]) if answer else None
            if distance is not None and distance <= COASTAL_KM:
                answer = ask(ctx, destination, f"{FIRST_YEAR}-01-01", f"{ctx.today.year - 1}-12-31")
        except urllib.error.HTTPError as error:
            if error.code != 429:
                raise
            notes.append("Open-Meteo's limit reached; the rest follows in the next runs.")
            break
        temperatures = monthly(answer["hourly"]) if answer and "hourly" in answer else [None] * 12
        coastal = distance is not None and distance <= COASTAL_KM and any(t is not None for t in temperatures)
        kept[destination["id"]] = {"id": destination["id"], "name": destination["name"], "country": destination["country"],
                                   "coastal": coastal, "seaCellKm": round(distance, 1) if distance is not None else None,
                                   "baselineYears": years, "monthlySeaC": temperatures if coastal else None}
        ctx.pause(PAUSE_SECONDS)
    remaining = sum(1 for d in destinations if kept.get(d["id"], {}).get("baselineYears") != years)
    if remaining:
        notes.append(f"{len(destinations) - remaining} of {len(destinations)} destinations checked; {remaining} to go.")
    return Built(sorted(kept.values(), key=lambda r: r["id"]), {"sourceDates": {"open-meteo-marine": ctx.today.isoformat()}, "notes": notes})
