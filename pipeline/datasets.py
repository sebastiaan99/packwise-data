"""The published datasets: their sources, key, licence, cadence and how each is built."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .base import Built, Current, single
from .core import Context
from .ingest import (airlines, autovig_vignettes, climate, destinations, ev_charging, eu_oil_bulletin, frankfurter_ecb, holidays,
                     mledoze_countries, night_trains, ourairports, passport_index, price_levels, routes, sea, trainline_stations)

@dataclass(frozen=True)
class Dataset:
    name: str
    key: str
    license: str
    sources: tuple[str, ...]
    cadence: str
    build: Callable[[Context, Current, list[dict] | None], Built]
    needs: tuple[str, ...] = ()
    schema_version: int = 1
    min_app_version: str = "1.0.0"
    # Datasets built a little per run (climate, sea) stay due until they are complete.
    incomplete: Callable[[list[dict] | None, Current], bool] | None = None


def registry() -> dict[str, Dataset]:
    return {d.name: d for d in [
        Dataset("fx", "currency", "ECB reference rates (via Frankfurter, MIT)", ("frankfurter-ecb",), "daily", single(frankfurter_ecb)),
        Dataset("countries", "iso2", "ODbL-1.0", ("mledoze-countries", "wikidata"), "monthly", mledoze_countries.build),
        Dataset("airports", "iata", "Public Domain; city names CC0 (Wikidata) and CC BY 4.0 (GeoNames)", ("ourairports", "wikidata", "geonames-cities15000"), "weekly", ourairports.build),
        Dataset("stations", "id", "ODbL-1.0", ("trainline-stations",), "weekly",
                single(trainline_stations, lambda current: {"capitals": {c["iso2"]: c["capital"] for c in current.get("countries") or []}}), needs=("countries",)),
        Dataset("visa_BE", "country", "MIT", ("passport-index",), "monthly", single(passport_index)),
        Dataset("airlines", "iata", "ODbL-1.0", ("wikidata-airlines", "openflights"), "monthly", airlines.build, needs=("countries",)),
        Dataset("holidays", "id", "ODbL-1.0", ("openholidays-data", "nager-date"), "quarterly", holidays.build, needs=("countries",)),
        Dataset("priceLevels", "country", "CC-BY-4.0", ("eurostat-ppp", "worldbank-pli"), "yearly", price_levels.build, needs=("countries",)),
        Dataset("fuel", "country", "European Commission re-use policy (attribution)", ("eu-oil-bulletin",), "weekly", eu_oil_bulletin.build),
        Dataset("tolls", "id", "CC-BY-4.0", ("autovig-vignettes",), "monthly", autovig_vignettes.build, needs=("fx",)),
        Dataset("trainsNight", "id", "ODbL-1.0", ("night-trains",), "weekly", night_trains.build),
        Dataset("destinations", "id", "CC-BY-4.0", ("geonames-cities15000",), "quarterly", destinations.build, needs=("countries", "airports", "stations")),
        Dataset("routes", "id", "CC-BY-SA-4.0", ("wikipedia-airport-destinations", "wikidata"), "weekly", routes.build, needs=("airports", "airlines")),
        Dataset("evCharging", "country", "CC-BY-4.0 (Eurostat); NDW data CC0-1.0", ("nap-charging-nl", "eurostat-electricity"), "weekly", ev_charging.build, needs=("countries", "fx")),
        # Built a part per run within the time budget, so they go last.
        Dataset("climate", "id", "CC-BY-4.0", ("open-meteo-archive",), "yearly", climate.build, needs=("destinations",), incomplete=climate.incomplete),
        Dataset("sea", "id", "CC-BY-4.0", ("open-meteo-marine",), "yearly", sea.build, needs=("destinations",), incomplete=sea.incomplete),
    ]}


DATASETS = registry()
