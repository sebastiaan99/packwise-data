"""Distances and a simple grid to find nearby places quickly."""
from __future__ import annotations

import math
from collections import defaultdict


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(min(1.0, math.sqrt(a)))


class Grid:
    """Places in 1° cells; `near` looks in the surrounding cells only."""

    def __init__(self, places: list[dict]):
        self.cells = defaultdict(list)
        for place in places:
            self.cells[(math.floor(place["lat"]), math.floor(place["lon"]))].append(place)

    def near(self, lat: float, lon: float, radius_km: float) -> list[tuple[float, dict]]:
        reach = max(1, math.ceil(radius_km / 111 / max(0.2, math.cos(math.radians(lat)))))
        cell = (math.floor(lat), math.floor(lon))
        found = []
        for dy in range(-math.ceil(radius_km / 111), math.ceil(radius_km / 111) + 1):
            for dx in range(-reach, reach + 1):
                for place in self.cells.get((cell[0] + dy, (cell[1] + dx + 180) % 360 - 180), ()):
                    d = km(lat, lon, place["lat"], place["lon"])
                    if d <= radius_km:
                        found.append((d, place))
        return sorted(found, key=lambda pair: pair[0])


def daylight_hours(latitude: float, day_of_year: int) -> float:
    """Hours between sunrise and sunset (standard formula, without refraction)."""
    declination = math.radians(23.44) * math.sin(2 * math.pi * (284 + day_of_year) / 365)
    x = -math.tan(math.radians(latitude)) * math.tan(declination)
    return 24.0 if x < -1 else 0.0 if x > 1 else 24 / math.pi * math.acos(x)
