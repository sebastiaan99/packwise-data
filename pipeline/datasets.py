"""The published datasets: where each comes from, its key, licence and what it needs from other datasets."""
from __future__ import annotations

from dataclasses import dataclass, field
from types import ModuleType

from .ingest import frankfurter_ecb, mledoze_countries, ourairports, passport_index, trainline_stations


@dataclass(frozen=True)
class Dataset:
    name: str
    module: ModuleType
    key: str
    license: str
    schema_version: int = 1
    min_app_version: str = "1.0.0"
    # Other datasets whose records this one needs while parsing (built first).
    needs: tuple[str, ...] = field(default_factory=tuple)

    @property
    def source_id(self) -> str:
        return self.module.SOURCE_ID

    def inputs(self, records: dict[str, list[dict]]) -> dict:
        """Keyword arguments for parse() from datasets built earlier in the same run."""
        if self.name == "stations":
            return {"capitals": {c["iso2"]: c["capital"] for c in records.get("countries", [])}}
        return {}


# In build order: a dataset comes after the ones it needs.
DATASETS: dict[str, Dataset] = {d.name: d for d in [
    Dataset("countries", mledoze_countries, key="iso2", license="ODbL-1.0"),
    Dataset("airports", ourairports, key="iata", license="Public Domain"),
    Dataset("stations", trainline_stations, key="id", license="ODbL-1.0", needs=("countries",)),
    Dataset("visa_BE", passport_index, key="country", license="MIT"),
    Dataset("fx", frankfurter_ecb, key="currency", license="ECB reference rates (via Frankfurter, MIT)"),
]}
