"""Typical weather per destination and month: averages of the last 10 full years of ERA5 data, via Open-Meteo (CC BY 4.0).

One call per destination, and a 10-year call weighs about 180 of Open-Meteo's 10,000 free calls a day, so the dataset
is built a few destinations per run (capitals and the biggest cities first) and stays "due" until it is complete.
Open-Meteo's free API is for non-commercial use; see sources.yaml.
"""
from __future__ import annotations

import statistics
import urllib.error
import urllib.parse
from collections import defaultdict
from datetime import date

from ..core import Context
from ..base import Built, Current
from ..geo import daylight_hours

API = "https://archive-api.open-meteo.com/v1/archive"
DAILY = ["temperature_2m_max", "temperature_2m_min", "apparent_temperature_max", "precipitation_sum", "sunshine_duration",
         "relative_humidity_2m_mean", "wind_speed_10m_max"]
TARGET_POPULATION = 1_000_000
STOP_SECONDS = 180  # stop this long before the run's deadline
PER_RUN = 18
PAUSE_SECONDS = 25  # stays under Open-Meteo's 600 weighted calls a minute


def baseline(today: date) -> tuple[int, int]:
    return today.year - 10, today.year - 1


def targets(destinations: list[dict]) -> list[dict]:
    """Capitals first, then cities of a million or more, biggest first."""
    chosen = [d for d in destinations if d["isCapital"] or d["population"] >= TARGET_POPULATION or "climate" in d.get("tags", [])]
    return sorted(chosen, key=lambda d: (not d["isCapital"], -d["population"], d["id"]))


def months(daily: dict, latitude: float) -> list[dict]:
    by_month = defaultdict(lambda: defaultdict(list))
    years = set()
    for i, day in enumerate(daily["time"]):
        year, month = int(day[:4]), int(day[5:7])
        years.add(year)
        row = by_month[month]
        for key in DAILY:
            value = daily[key][i]
            if value is not None:
                row[key].append(value)
        row["wet"].append(1 if (daily["precipitation_sum"][i] or 0) >= 1 else 0)
    count = max(1, len(years))
    result = []
    for month in range(1, 13):
        row = by_month[month]
        mean = lambda key, digits=1: round(statistics.fmean(row[key]), digits) if row[key] else None  # noqa: E731
        result.append({
            "month": month, "tMaxMean": mean("temperature_2m_max"), "tMinMean": mean("temperature_2m_min"),
            "apparentTMaxMean": mean("apparent_temperature_max"),
            "precipDays": round(sum(row["wet"]) / count, 1), "precipMm": round(sum(row["precipitation_sum"]) / count),
            "sunshineHours": round(statistics.fmean(row["sunshine_duration"]) / 3600, 1) if row["sunshine_duration"] else None,
            "humidityMean": mean("relative_humidity_2m_mean", 0), "windMaxMean": mean("wind_speed_10m_max"),
            "daylightHours": round(daylight_hours(latitude, (month - 1) * 30 + 15), 1)})
    return result


def limit_text(error) -> str:
    text = getattr(error, "limit", "") or ""
    return next((w + " limit" for w in ("Minutely", "Hourly", "Daily") if w in text), "too many requests")


def incomplete(previous: list[dict] | None, current: Current) -> bool:
    first, last = baseline(date.today())
    done = {r["id"] for r in previous or [] if r["baselineYears"] == f"{first}-{last}"}
    return any(d["id"] not in done for d in targets(current.get("destinations") or []))


def build(ctx: Context, current: Current, previous: list[dict] | None) -> Built:
    first, last = baseline(ctx.today)
    period = f"{first}-{last}"
    wanted = targets(current.get("destinations") or [])
    wanted_ids = {d["id"] for d in wanted}
    kept = {r["id"]: r for r in previous or [] if r["id"] in wanted_ids}
    todo = [d for d in wanted if kept.get(d["id"], {}).get("baselineYears") != period][:PER_RUN]
    notes = []
    for n, destination in enumerate(todo):
        if ctx.time_left() < STOP_SECONDS:
            notes.append("Stopped in time for the run's time budget; the rest follows in the next runs.")
            break
        query = urllib.parse.urlencode({"latitude": destination["lat"], "longitude": destination["lon"], "start_date": f"{first}-01-01",
                                        "end_date": f"{last}-12-31", "daily": ",".join(DAILY), "timezone": "auto"})
        try:
            answer = ctx.json(f"{API}?{query}")
        except urllib.error.HTTPError as error:
            if error.code == 429:
                notes.append(f"Open-Meteo's limit reached ({limit_text(error)}); the rest follows in the next runs.")
                break
            raise
        kept[destination["id"]] = {"id": destination["id"], "name": destination["name"], "country": destination["country"],
                                   "baselineYears": period, "months": months(answer["daily"], destination["lat"])}
        if n < len(todo) - 1:
            ctx.pause(PAUSE_SECONDS)
    remaining = sum(1 for d in wanted if kept.get(d["id"], {}).get("baselineYears") != period)
    if remaining:
        notes.append(f"{len(wanted) - remaining} of {len(wanted)} destinations done; {remaining} to go.")
    return Built(sorted(kept.values(), key=lambda r: r["id"]), {"sourceDates": {"open-meteo-archive": ctx.today.isoformat()}, "notes": notes})
