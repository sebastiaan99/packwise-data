"""Parsers, checks and the publish step, with small fixtures and without network."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from pipeline.core import Context, sha256
from pipeline.datasets import DATASETS
from pipeline.ingest import frankfurter_ecb, mledoze_countries, ourairports, passport_index, trainline_stations
from pipeline.run import envelope, is_due, live_site, run
from pipeline.validate import problems

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 15, 5, 0, tzinfo=timezone.utc)
URLS = {
    ourairports.URL: "airports.csv",
    trainline_stations.URL: "stations.csv",
    mledoze_countries.URL: "countries.json",
    passport_index.BASE + "passport-index.json": "passport-index.json",
    passport_index.BASE + "README.md": "passport-README.md",
    frankfurter_ecb.URL: "rates.json",
}


def fake_fetch(overrides: dict[str, bytes] | None = None):
    def fetch(url: str) -> bytes:
        if url not in URLS:
            raise ConnectionError(f"no fixture for {url}")
        if overrides and URLS[url] in overrides:
            return overrides[URLS[url]]
        return (FIXTURES / URLS[url]).read_bytes()
    return fetch


P1 = {"fx", "countries", "airports", "stations", "visa_BE"}


def go(tmp_path: Path, site: str, live: str | None = None, now: datetime = NOW, overrides=None, only=P1, **kwargs):
    ctx = Context(today=now.date(), fetch=fake_fetch(overrides), raw=tmp_path / "raw", pause=lambda seconds: None)
    return run(ctx, live_site(str(tmp_path / (live or "nothing"))), tmp_path / site, now, strict=False, only=only, **kwargs)


# Parsers

def test_airports_keep_scheduled_large_and_medium_with_time_zones():
    airports = ourairports.parse(FIXTURES / "airports.csv")
    by_code = {a["iata"]: a for a in airports}
    assert set(by_code) == {"BRU", "JNB", "CPT", "JFK", "AMS", "CRL", "KJK"}
    assert by_code["BRU"]["municipality"] == "Brussels" and by_code["CRL"]["municipality"] == "Charleroi"
    assert by_code["JFK"]["municipality"] == "New York"
    assert by_code["CPT"]["timeZone"] == "Africa/Johannesburg" and by_code["BRU"]["timeZone"] == "Europe/Brussels"
    assert [a["size"] for a in airports][:5] == ["large"] * 5


def test_countries_get_the_enrichment():
    countries = {c["iso2"]: c for c in mledoze_countries.parse(FIXTURES / "countries.json")}
    belgium = countries["BE"]
    assert belgium["name"] == {"en": "Belgium", "nl": "België"} and belgium["callingCode"] == "+32"
    assert belgium["plugTypes"]["value"] == ["C", "E"] and belgium["adapterFromBelgium"]["value"] == []
    assert countries["ZA"]["drivingSide"]["value"] == "left" and countries["ZA"]["adapterFromBelgium"]["value"] == ["M", "N"]
    assert not countries["GF"]["isCountry"]


def test_a_new_country_without_enrichment_stops_the_dataset(tmp_path):
    source = json.loads((FIXTURES / "countries.json").read_text())
    source.append({**source[0], "cca2": "QQ", "cca3": "QQQ"})
    raw = tmp_path / "countries.json"
    raw.write_text(json.dumps(source))
    with pytest.raises(mledoze_countries.MissingEnrichment, match="QQ"):
        mledoze_countries.parse(raw)


def test_stations_rank_the_capital():
    stations = trainline_stations.parse(FIXTURES / "stations.csv", capitals={"BE": "Brussels", "NL": "Amsterdam"})
    by_name = {s["name"]: s for s in stations}
    assert "Bruxelles-Midi" in by_name and "Brussel-Zuid" in by_name["Bruxelles-Midi"].get("otherNames", [])
    assert by_name["Bruxelles-Midi"]["size"] >= 2
    assert all(s["timeZone"] == "Europe/Brussels" for s in stations if s["country"] == "BE")


def test_visa_for_belgian_passports():
    records = passport_index.parse(FIXTURES / "passport-index.json")
    assert [r["country"] for r in records] == ["DE", "FR", "GB", "NL", "US", "ZA"]
    assert {"country": "ZA", "status": "visa free", "days": 90} in records and {"country": "NL", "status": "visa free", "days": None} in records


def test_visa_also_reads_lowercase_codes(tmp_path):
    raw = tmp_path / "passport-index.json"
    raw.write_text(json.dumps({"be": {"za": {"status": "visa free", "days": 90}}}))
    assert passport_index.parse(raw) == [{"country": "ZA", "status": "visa free", "days": 90}]


def test_visa_date_comes_from_the_readme(tmp_path):
    raw = tmp_path / "passport-index.json"
    raw.write_bytes((FIXTURES / "passport-index.json").read_bytes())
    (tmp_path / "README.md").write_bytes((FIXTURES / "passport-README.md").read_bytes())
    assert passport_index.meta(raw) == {"sourceDate": "2026-02-17"}


def test_rates_per_euro():
    records = frankfurter_ecb.parse(FIXTURES / "rates.json")
    assert [r["currency"] for r in records] == ["CHF", "GBP", "USD", "ZAR"]
    assert frankfurter_ecb.meta(FIXTURES / "rates.json") == {"asOf": "2026-12-15"}


# Checks

def built(name, records, **meta):
    return envelope(name, records, meta, NOW, "2026-12-15")


def test_schemas_accept_the_parsed_data():
    countries = mledoze_countries.parse(FIXTURES / "countries.json")
    assert problems(built("countries", countries), None, {}, strict=False) == []
    airports = ourairports.parse(FIXTURES / "airports.csv")
    assert problems(built("airports", airports), None, {"countries": countries}, strict=False) == []


def test_unknown_countries_and_wrong_time_zones_are_caught():
    countries = mledoze_countries.parse(FIXTURES / "countries.json")
    airports = ourairports.parse(FIXTURES / "airports.csv")
    airports = [{**a, "timeZone": "Europe/Paris"} if a["iata"] == "BRU" else a for a in airports]
    airports.append({**airports[1], "iata": "ZZZ", "country": "XX"})
    found = problems(built("airports", airports), None, {"countries": countries}, strict=False)
    assert any("BRU has time zone Europe/Paris" in p for p in found) and any("unknown country codes: XX" in p for p in found)


def test_a_dataset_may_not_shrink_much_or_start_too_small():
    rates = frankfurter_ecb.parse(FIXTURES / "rates.json")
    previous = rates + [{"currency": c, "perEUR": 1.5} for c in ("AUD", "CAD", "NZD", "SGD", "HKD", "NOK", "SEK", "DKK")]
    assert any("shrinks" in p for p in problems(built("fx", rates, asOf="2026-12-15"), previous, {}, strict=False))
    assert any("expected at least" in p for p in problems(built("fx", rates, asOf="2026-12-15"), None, {}, strict=True))


def test_exchange_rates_may_not_jump():
    rates = frankfurter_ecb.parse(FIXTURES / "rates.json")
    jumped = [{**r, "perEUR": r["perEUR"] * 1.5} if r["currency"] == "USD" else r for r in rates]
    found = problems(built("fx", jumped, asOf="2026-12-16"), rates, {}, strict=False)
    assert any("USD moves" in p for p in found)


def test_bad_records_fail_the_schema():
    found = problems(built("visa_BE", [{"country": "ZA", "status": "maybe", "days": 90}]), None, {}, strict=False)
    assert found and found[0].startswith("schema:")


# Publishing

def manifest(site: Path) -> dict:
    return json.loads((site / "v1" / "manifest.json").read_text())


def test_first_release_publishes_every_dataset_with_matching_hashes(tmp_path):
    release, outcomes = go(tmp_path, "site1")
    assert not release.failed, release.failed
    published = manifest(tmp_path / "site1")
    assert set(published["datasets"]) == P1
    for name, entry in published["datasets"].items():
        data = (tmp_path / "site1" / "v1" / entry["path"]).read_bytes()
        assert sha256(data) == entry["sha256"] and len(data) == entry["bytes"] and entry["version"] == 1
        assert (tmp_path / "site1" / "v1" / "data" / f"{name}.latest.json").read_bytes() == data
        assert json.loads(data)["dataset"] == name
    assert (tmp_path / "site1" / "index.html").exists() and (tmp_path / "site1" / "LICENSES.html").exists()


def test_nothing_changed_keeps_the_manifest_bytes(tmp_path):
    go(tmp_path, "site1")
    release, _ = go(tmp_path, "site2", live="site1", now=NOW + timedelta(days=8), force=True)
    assert release.changed == []
    assert (tmp_path / "site2/v1/manifest.json").read_bytes() == (tmp_path / "site1/v1/manifest.json").read_bytes()


def test_a_change_makes_a_new_version_and_keeps_the_old_one(tmp_path):
    go(tmp_path, "site1")
    newer = (FIXTURES / "rates.json").read_text().replace("1.0733", "1.0811").replace("2026-12-15", "2026-12-16").encode()
    release, _ = go(tmp_path, "site2", live="site1", now=NOW + timedelta(days=1), overrides={"rates.json": newer})
    assert release.changed == ["fx"]
    published = manifest(tmp_path / "site2")
    assert published["datasets"]["fx"]["version"] == 2 and published["datasets"]["airports"]["version"] == 1
    assert (tmp_path / "site2/v1/data/fx.v1.json").exists() and (tmp_path / "site2/v1/data/fx.v2.json").exists()
    assert json.loads((tmp_path / "site2/v1/versions.json").read_text())["fx"] == [1, 2]
    assert "fx (v2)" in published["summary"]["en"]


def test_only_due_sources_are_read(tmp_path):
    go(tmp_path, "site1")
    _, outcomes = go(tmp_path, "site2", live="site1", now=NOW + timedelta(days=1))
    assert {name for name, o in outcomes.items() if o.checked} == {"fx"}
    assert is_due(None, "weekly", NOW) and not is_due("2026-12-14T05:00:00Z", "weekly", NOW) and is_due("2026-12-08T05:00:00Z", "weekly", NOW)


def test_one_broken_source_does_not_stop_the_others(tmp_path):
    release, _ = go(tmp_path, "site1", overrides={"stations.csv": b"not;a;stations;file\n1;2;3;4\n"})
    assert set(release.failed) == {"stations"}
    published = manifest(tmp_path / "site1")
    assert "stations" not in published["datasets"] and "airports" in published["datasets"]
    state = json.loads((tmp_path / "site1/v1/state.json").read_text())
    assert "lastError" in state["stations"]


def test_a_failed_update_keeps_the_previous_version_online(tmp_path):
    go(tmp_path, "site1")
    jumped = (FIXTURES / "rates.json").read_text().replace("1.0733", "2.4").encode()
    release, _ = go(tmp_path, "site2", live="site1", now=NOW + timedelta(days=1), overrides={"rates.json": jumped})
    assert set(release.failed) == {"fx"} and release.changed == []
    assert manifest(tmp_path / "site2")["datasets"]["fx"]["version"] == 1
    assert (tmp_path / "site2/v1/data/fx.latest.json").read_bytes() == (tmp_path / "site1/v1/data/fx.v1.json").read_bytes()
