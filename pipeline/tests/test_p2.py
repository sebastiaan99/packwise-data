"""P2 parsers and checks, with small inline examples in each source's real format. No network."""
from __future__ import annotations

import gzip
import io
import json
from datetime import date, datetime, timezone

from openpyxl import Workbook

from pipeline.core import Context
from pipeline.ingest import (airlines, autovig_vignettes, climate, destinations, ev_charging, eu_oil_bulletin, holidays,
                             mledoze_countries, night_trains, price_levels, routes, sea)
from pipeline.run import envelope
from pipeline.validate import problems

NOW = datetime(2026, 12, 15, 5, 0, tzinfo=timezone.utc)


def check(name, records, others=None, **meta):
    return problems(envelope(name, records, meta, NOW, "2026-12-15"), None, others or {}, strict=False)


# Holidays

def test_openholidays_names_regions_and_school_holidays():
    text = ("﻿Id;Country;StartDate;EndDate;Type;RegionalScope;Tags;Name;Subdivisions\n"
            "acdc4a9a-3ca7;DE;2027-01-06;;Public;Regional;;DE Heilige Drei Könige,EN Epiphany;BW,BY,ST\n"
            "bff5aa15-d762;DE;2027-01-01;;Public;National;;DE Neujahr,EN New Year's Day;\n"
            "0000aaaa-0000;DE;2020-01-01;;Public;National;;DE Alt,EN Old;\n")
    records = holidays.parse_openholidays(text, "2026-01-01", "2028-12-31")
    assert [r["name"]["en"] for r in records] == ["Epiphany", "New Year's Day"]
    assert records[0]["regions"] == ["BW", "BY", "ST"] and records[1]["regions"] is None
    school = holidays.parse_openholidays("Id;Country;StartDate;EndDate;Type;RegionalScope;Name;Groups\n"
                                         "6d01;BE;2026-12-21;2027-01-03;School;Regional;NL Kerstvakantie,FR Vacances d'hiver (Noël),EN Winter Holidays;NL\n",
                                         "2026-01-01", "2028-12-31")
    assert school[0]["type"] == "school" and school[0]["name"] == {"en": "Winter Holidays", "nl": "Kerstvakantie"} and school[0]["endDate"] == "2027-01-03"
    assert holidays.names("FR Lundi, de Pâques,EN Easter Monday") == {"fr": "Lundi, de Pâques", "en": "Easter Monday"}


def test_nager_keeps_public_holidays():
    rows = [{"date": "2027-03-22", "localName": "Human Rights Day", "name": "Human Rights Day", "countryCode": "ZA", "counties": None, "types": ["Public"]},
            {"date": "2027-05-09", "name": "Mother's Day", "countryCode": "ZA", "counties": None, "types": ["Observance"]}]
    records = holidays.parse_nager(rows)
    assert len(records) == 1 and records[0]["country"] == "ZA" and records[0]["type"] == "public"
    assert check("holidays", records) == []


# Price levels

def test_eurostat_jsonstat_and_rebasing_to_belgium():
    data = {"id": ["freq", "na_item", "ppp_cat", "geo", "time"], "size": [1, 1, 2, 3, 1],
            "dimension": {"ppp_cat": {"category": {"index": {"A0111": 0, "E011": 1}}}, "geo": {"category": {"index": {"BE": 0, "EL": 1, "NL": 2}}},
                          "time": {"category": {"index": {"2024": 0}}}},
            "value": {"0": 124.2, "1": 80.0, "2": 120.0, "3": 116.5, "4": 85.0, "5": 112.0}}
    values, year = price_levels.jsonstat(data)
    assert year == "2024" and values[("E011", "GR")] == 85.0 and values[("A0111", "BE")] == 124.2

    class Fake(Context):
        def json(self, url):
            if "eurostat" in url:
                return data
            return [{}, [{"countryiso3code": "BEL", "date": "2025", "value": 87.2}, {"countryiso3code": "ZAF", "date": "2025", "value": 43.6},
                         {"countryiso3code": "EGY", "date": "2025", "value": 15.5}, {"countryiso3code": "WLD", "date": "2025", "value": 60}]]
    countries = [{"iso2": c, "iso3": c3} for c, c3 in [("BE", "BEL"), ("GR", "GRC"), ("NL", "NLD"), ("ZA", "ZAF"), ("EG", "EGY")]]
    built = price_levels.build(Fake(today=date(2026, 12, 15)), {"countries": countries}, None)
    by_code = {r["country"]: r for r in built.records}
    assert by_code["BE"]["general"] == 100.0 and by_code["NL"]["general"] == round(112 / 116.5 * 100, 1)
    assert by_code["ZA"] == {"country": "ZA", "general": 50.0, "restaurantsAccommodation": 50.0, "year": 2025, "basis": "worldbank"}
    assert check("priceLevels", built.records, {"countries": [{"iso2": c["iso2"]} for c in countries]}) == []


# Fuel

def bulletin() -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.append(["Prix pétroliers / Oil prices", None, None, None])
    sheet.append([__import__("datetime").datetime(2026, 12, 7), "1000 l", "1000 l", "1000 l"])
    sheet.append([None, "Euro-super 95 (I)", "Gas oil automobile / Automotive gas oil (I)", "GPL pour moteur / LPG motor fuel"])
    names = ["Austria", "Belgium", "Bulgaria", "Croatia", "Cyprus", "Czechia", "Denmark", "Estonia", "Finland", "France", "Germany", "Greece",
             "Hungary", "Ireland", "Italy", "Latvia", "Lithuania", "Luxembourg", "Malta", "Netherlands", "Poland", "Portugal", "Romania",
             "Slovakia", "Slovenia", "Spain", "Sweden"]
    for n, name in enumerate(names):
        sheet.append([name, f"{1650 + n:,}.40", 1590.0 + n, 790 if name != "Malta" else None])
    data = io.BytesIO()
    book.save(data)
    return data.getvalue()


def test_the_oil_bulletin_in_euros_per_litre():
    records = eu_oil_bulletin.parse(bulletin())
    belgium = next(r for r in records if r["country"] == "BE")
    assert len(records) == 27 and belgium == {"country": "BE", "euro95PerLitre": 1.651, "dieselPerLitre": 1.591, "lpgPerLitre": 0.79}
    assert next(r for r in records if r["country"] == "MT")["lpgPerLitre"] is None
    assert check("fuel", records, asOf="2026-12-08") == [] and eu_oil_bulletin.sheet_date(bulletin()) == "2026-12-07"
    html = '<a href="/document/download/abc_en?filename=Weekly%20Oil%20Bulletin%20Weekly%20prices%20with%20Taxes%20-%202026-12-08.xlsx" class="x" data-untranslated-label="Prices with taxes latest prices (xlsx)">'
    link = eu_oil_bulletin.find_link(html)
    assert link.startswith("https://energy.ec.europa.eu/document/download/abc_en") and eu_oil_bulletin.as_of(link) == "2026-12-08"


def test_fuel_prices_out_of_bounds_are_caught():
    assert any("outside" in p for p in check("fuel", [{"country": "BE", "euro95PerLitre": 16.5, "dieselPerLitre": 1.6, "lpgPerLitre": None}], asOf="2026-12-08"))


# Vignettes and night trains

def test_vignettes_in_euros():
    country = {"countryCode": "ch", "operator": {"name": "BAZG"}, "officialBuyUrl": "https://via.admin.ch",
               "pricing": [{"duration": "1_year", "vehicleClass": "car_up_to_3_5t", "amount": 40, "currency": "CHF", "validFrom": "2026-01-01",
                            "validTo": None, "sourceUrl": "https://www.bazg.admin.ch", "verifiedAt": "2026-10-20"}]}
    records = autovig_vignettes.parse(country, {"CHF": 0.9321})
    assert records[0]["amountEUR"] == 42.91 and records[0]["id"] == "CH/car_up_to_3_5t/1_year/2026-01-01"
    czech = {"countryCode": "cz", "pricing": [{"duration": "1_day", "vehicleClass": "car_up_to_3_5t", "emissionClass": e, "amount": a, "currency": "CZK",
                                               "validFrom": "2026-01-01"} for e, a in (("standard_fuel", 230), ("natural_gas_or_biomethane", 110), ("standard_fuel", 230))]}
    ids = [r["id"] for r in autovig_vignettes.parse(czech, {"CZK": 24.3})]
    assert ids == ["CZ/car_up_to_3_5t/1_day/standard_fuel/2026-01-01", "CZ/car_up_to_3_5t/1_day/natural_gas_or_biomethane/2026-01-01",
                   "CZ/car_up_to_3_5t/1_day/standard_fuel/2026-01-01#2"]
    assert check("tolls", records) == []
    free = {"countryCode": "at", "pricing": [{"duration": "annual", "vehicleClass": "trailer", "amount": 0, "currency": "EUR", "validFrom": "2025-12-01"}]}
    assert check("tolls", records + autovig_vignettes.parse(free, {})) == []  # trailers ride free in Austria
    assert check("tolls", [dict(records[0], amountEUR=0.4)]) != [] and check("tolls", [dict(records[0], amountEUR=400)]) != []
    assert check("tolls", [dict(records[0], vehicleClass="bus_10_to_23_seats", amountEUR=480)]) == []  # a bus for a year in Moldova


def test_active_night_trains():
    data = json.dumps({"1": {"route_id": 1, "agency_id": "ÖBB", "agency_1": "ÖBB", "agency_2": "", "agency_3": "", "route_short_name": "NJ 468 = NJ 469",
                             "route_long_name": "", "route_desc": "Wien Hbf - … - Bruxelles Midi", "is_active": "Y", "origin_trip_0": "Wien",
                             "destination_trip_0": "Bruxelles / Brussel", "classes": "seat, couchette, sleeper", "countries": "BE, DE, AT", "source": "https://www.nightjet.com/"},
                       "2": {"route_id": 2, "is_active": "N", "route_short_name": "old"}}).encode()
    records = night_trains.parse(data)
    assert len(records) == 1 and records[0]["classes"] == ["seat", "couchette", "sleeper"] and records[0]["countries"] == ["BE", "DE", "AT"]
    assert check("trainsNight", records) == []


# Airlines and country facts

def test_one_airline_per_code_and_corrections_win():
    rows = [{"item": "http://www.wikidata.org/entity/Q1", "iata": "SN", "icao": "DAT", "name": "Brussels Airlines", "iso": "BE", "links": "40"},
            {"item": "http://www.wikidata.org/entity/Q2", "iata": "SN", "name": "Old SN", "iso": "BE", "links": "2"},
            {"item": "http://www.wikidata.org/entity/Q3", "iata": "12", "name": "Digits", "links": "9"},
            {"item": "http://www.wikidata.org/entity/Q4", "iata": "AB", "name": "Air Berlin", "iso": "DE", "links": "50"},
            {"item": "http://www.wikidata.org/entity/Q5", "iata": "ZZ", "links": "3"}]
    best = airlines.choose(rows)
    assert best["SN"]["name"] == "Brussels Airlines" and "12" not in best
    curated = {"alliances": {"Star Alliance": ["SN"]}, "removeNames": ["Air Berlin"], "fixes": [{"iata": "FA", "icao": "SFR", "name": "FlySafair", "country": "ZA"}]}
    records = airlines.merge(best, curated, {"ZZ": "Zed Air"}, {"BE", "ZA", "DE"})
    by_code = {a["iata"]: a for a in records}
    assert by_code["SN"]["alliance"] == "Star Alliance" and "AB" not in by_code and by_code["ZZ"]["name"] == "Zed Air"
    assert by_code["FA"]["source"] == "packwise"
    assert check("airlines", records) == []


def test_wikidata_confirms_but_never_changes_country_facts():
    countries = [{"iso2": "BE", "plugTypes": {"value": ["C", "E"], "verified": False}, "voltage": {"value": 230, "verified": False},
                  "drivingSide": {"value": "right", "verified": False}},
                 {"iso2": "ZA", "plugTypes": {"value": ["C", "D", "M", "N"], "verified": False}, "voltage": {"value": 230, "verified": False},
                  "drivingSide": {"value": "left", "verified": False}}]
    facts = mledoze_countries.wikidata_facts([
        {"iso": "BE", "plugLabel": "Europlug", "volt": "230", "sideLabel": "right"}, {"iso": "BE", "plugLabel": "Type E"},
        {"iso": "ZA", "plugLabel": "BS 546", "volt": "230", "sideLabel": "right"}, {"iso": "ZA", "plugLabel": "IEC 60906-1"},
        {"iso": "ZA", "plugLabel": "AC power plugs and sockets: British and related types"}])
    confirmed, notes = mledoze_countries.confirm(countries, facts)
    belgium, south_africa = confirmed
    assert belgium["plugTypes"]["verified"] and belgium["voltage"]["verified"] and belgium["drivingSide"]["verified"]
    assert south_africa["drivingSide"] == {"value": "left", "verified": False}
    assert any("ZA driving side" in n for n in notes)


# Destinations, climate and sea

def test_destinations_get_nearby_airports_stations_and_unesco():
    cities = [{"geonameid": "2800866", "name": "Brussels", "latitude": "50.85045", "longitude": "4.34878", "feature_code": "PPLC", "country": "BE",
               "admin1": "BRU", "population": "1019022", "timezone": "Europe/Brussels"},
              {"geonameid": "1", "name": "Village", "latitude": "50.0", "longitude": "5.0", "feature_code": "PPL", "country": "BE",
               "admin1": "", "population": "20000", "timezone": "Europe/Brussels"}]
    airports = [{"iata": "BRU", "lat": 50.9014, "lon": 4.4844, "size": "large"}, {"iata": "CRL", "lat": 50.4592, "lon": 4.4538, "size": "medium"}]
    stations = [{"id": 5974, "lat": 50.8357, "lon": 4.3366}]
    chosen = destinations.select(cities, airports, {"BE"})
    assert [c["name"] for c in chosen] == ["Brussels"]
    records = destinations.build_records(chosen, airports, stations, [(50.8467, 4.3525)], {2800866: {"geonameId": 2800866, "tags": ["city"]}})
    brussels = records[0]
    assert [a["iata"] for a in brussels["nearestAirports"]] == ["BRU", "CRL"] and brussels["nearestStations"][0]["id"] == 5974
    assert brussels["tags"] == ["city", "unesco"] and brussels["isCapital"]
    assert destinations.point("Point(4.35 50.85)") == (50.85, 4.35)
    assert check("destinations", records, {"airports": [{"iata": "BRU"}, {"iata": "CRL"}]}) == []


def test_climate_averages_per_month():
    days = ["2016-01-01", "2016-01-02", "2017-01-01", "2016-07-01"]
    daily = {"time": days, "temperature_2m_max": [5, 7, 6, 25], "temperature_2m_min": [0, 1, -1, 15], "apparent_temperature_max": [3, 5, 4, 26],
             "precipitation_sum": [2.0, 0.0, 4.0, 0.5], "sunshine_duration": [3600, 7200, 0, 36000], "relative_humidity_2m_mean": [90, 80, 85, 60],
             "wind_speed_10m_max": [20, 10, 30, 12]}
    months = climate.months(daily, 50.85)
    january = months[0]
    assert january["tMaxMean"] == 6.0 and january["precipDays"] == 1.0 and january["precipMm"] == 3 and january["sunshineHours"] == 1.0
    assert 7.5 < january["daylightHours"] < 9 and 15.5 < months[6]["daylightHours"] < 17
    assert months[1]["tMaxMean"] is None
    record = {"id": 2800866, "name": "Brussels", "country": "BE", "baselineYears": "2016-2025", "months": months}
    assert check("climate", [record]) == []


def test_climate_is_built_a_part_per_run():
    places = [{"id": i, "name": f"C{i}", "country": "BE", "lat": 50.0, "lon": 4.0, "population": 2_000_000 - i, "isCapital": i == 7} for i in range(1, 30)]
    asked = []

    class Fake(Context):
        def json(self, url):
            asked.append(url)
            return {"daily": {"time": ["2016-01-01"], **{key: [1.0] for key in climate.DAILY}}}
    ctx = Fake(today=date(2026, 12, 15), pause=lambda s: None)
    first = climate.build(ctx, {"destinations": places}, None)
    assert len(first.records) == climate.PER_RUN and first.records and any(r["id"] == 7 for r in first.records)
    second = climate.build(ctx, {"destinations": places}, first.records)
    assert len(second.records) == len(places) and not climate.incomplete(second.records, {"destinations": places})


def test_sea_temperature_only_for_coastal_places():
    hourly = {"time": ["2022-01-01T00:00", "2022-01-01T01:00", "2022-07-01T00:00"], "sea_surface_temperature": [14.0, 15.0, 24.0]}
    assert sea.monthly(hourly)[:7] == [14.5, None, None, None, None, None, 24.0]

    asked = []

    class Fake(Context):
        def json(self, url):
            asked.append(url)
            near = "latitude=-33.9" in url
            return {"latitude": -33.95 if near else 10.0, "longitude": 18.4 if near else 10.0, "hourly": hourly}
    places = [{"id": 1, "name": "Cape Town", "country": "ZA", "lat": -33.92, "lon": 18.42, "population": 3_400_000, "isCapital": False},
              {"id": 2, "name": "Johannesburg", "country": "ZA", "lat": -26.2, "lon": 28.05, "population": 4_000_000, "isCapital": False}]
    built = sea.build(Fake(today=date(2026, 12, 15), pause=lambda s: None), {"destinations": places}, None)
    by_name = {r["name"]: r for r in built.records}
    assert by_name["Cape Town"]["coastal"] and by_name["Cape Town"]["monthlySeaC"][0] == 14.5
    assert not by_name["Johannesburg"]["coastal"] and by_name["Johannesburg"]["monthlySeaC"] is None
    assert check("sea", built.records) == []
    windows = [u for u in asked if "-08&end_date=" in u]
    assert len(asked) == 2 + 36 and len(windows) == 36 and all("latitude=-33.9" in u for u in windows)  # inland: only the one-day question
    assert "start_date=2023-01-08&end_date=2023-01-21" in windows[0] and built.records[0]["baselineYears"] == "2023-2025"
    old = dict(built.records[0], baselineYears="2022-2025")
    assert not sea.incomplete([old, built.records[1]], {"destinations": places}) or date.today().year != 2026


# Routes

SECTION = """==Airlines and destinations==
===Passenger===
<!--PLEASE DO NOT ADD ROUTES WITHOUT A SOURCE-->
{{Airport-dest-list
<!-- -->
| [[Aegean Airlines]] | [[Athens International Airport|Athens]],<ref>{{cite news |title=A {{!}} B |url=https://x}}</ref> [[Larnaca International Airport|Larnaca]] <br /> '''Seasonal:''' [[Heraklion International Airport|Heraklion]]
<!-- -->
| [[Brussels Airlines]] | [[O. R. Tambo International Airport|Johannesburg]] (begins 15 June 2027), {{nowrap|[[Zanzibar Airport|Zanzibar]]}} (ends 26 March 2027) <br /> '''Seasonal charter:''' [[Agadir–Al Massira Airport|Agadir]]
}}
===Cargo===
{{Airport-dest-list
| [[DHL Aviation]] | [[Leipzig/Halle Airport|Leipzig/Halle]]
}}
"""


def test_routes_read_from_the_destinations_template():
    pairs = routes.rows(SECTION)
    assert len(pairs) == 2
    aegean = routes.destinations(pairs[0][1])
    assert [d["article"] for d in aegean] == ["Athens International Airport", "Larnaca International Airport", "Heraklion International Airport"]
    assert [d["seasonal"] for d in aegean] == [False, False, True]
    brussels = routes.destinations(pairs[1][1])
    assert brussels[0]["startsOn"] == "2027-06-15" and brussels[1]["endsOn"] == "2027-03-26"
    assert brussels[2]["seasonal"] and brussels[2]["charter"]


def test_both_names_of_the_destinations_template():
    other = SECTION.replace("{{Airport-dest-list", "{{Airport destination list ", 1)
    assert len(routes.rows(other)) == 2


def test_routes_from_a_wikitable_too():
    table = """{| class="wikitable sortable"
! Airlines !! Destinations
|-
| [[Airlink]] || [[Skukuza Airport|Skukuza]], [[Kruger Mpumalanga International Airport|Nelspruit]]
|-
| [[FlySafair]] || [[Cape Town International Airport|Cape Town]]
|}"""
    pairs = routes.rows(table)
    assert len(pairs) == 2 and routes.LINK.search(pairs[0][0]).group(1) == "Airlink"
    assert [d["article"] for d in routes.destinations(pairs[0][1])] == ["Skukuza Airport", "Kruger Mpumalanga International Airport"]


def test_routes_must_use_known_airports():
    record = {"id": "BRU-ZZZ-SN", "origin": "BRU", "destination": "ZZZ", "airline": "SN", "airlineName": "Brussels Airlines", "seasonal": False,
              "charter": False, "startsOn": None, "endsOn": None, "confirmedBy": None}
    found = check("routes", [record], {"airports": [{"iata": "BRU"}], "airlines": [{"iata": "SN"}]})
    assert any("unknown airports: ZZZ" in p for p in found)


# EV charging

def test_dutch_charging_medians_include_vat():
    tariffs = [{"id": "t1", "type": None, "elements": [{"price_components": [{"type": "ENERGY", "price": 0.36, "vat": None}], "restrictions": None}]},
               {"id": "t2", "type": None, "elements": [{"price_components": [{"type": "ENERGY", "price": 0.59, "vat": None},
                                                                             {"type": "FLAT", "price": 0.5, "vat": None}], "restrictions": None}]},
               {"id": "t3", "type": "PROFILE_GREEN", "elements": [{"price_components": [{"type": "ENERGY", "price": 0.1}]}]}]
    prices = ev_charging.tariff_prices(tariffs)
    assert set(prices) == {"t1", "t2"} and round(prices["t1"]["kwh"], 4) == 0.4356
    locations = [{"evses": [{"connectors": [{"power_type": "AC_3_PHASE", "max_electric_power": 11000, "tariff_ids": ["t1"]}]},
                            {"connectors": [{"power_type": "DC", "max_electric_power": 300000, "tariff_ids": ["t2"]}]}]}]
    medians = ev_charging.nap_medians(locations, prices)
    assert medians["acMedianPerKwh"] == 0.436 and medians["hpcMedianPerKwh"] == 0.714 and medians["typicalSessionFee"] == 0.605
    data = {"id": ["freq", "siec", "nrg_cons", "unit", "tax", "currency", "geo", "time"], "size": [1, 1, 1, 1, 1, 1, 2, 1],
            "dimension": {"geo": {"category": {"index": {"BE": 0, "EL": 1}}}, "time": {"category": {"index": {"2026-S1": 0}}}},
            "value": {"0": 0.3712, "1": 0.2101}}
    assert ev_charging.household(data) == ({"BE": 0.3712, "GR": 0.2101}, "2026-S1")
    assert gzip.decompress(gzip.compress(b"[]")) == b"[]"


# Airport cities

def test_airports_are_named_after_the_city_they_serve():
    from pipeline.ingest import ourairports
    served = ourairports.served_places([
        {"iata": "BRU", "placeLabel": "Brussels", "pop": "195546", "coord": "Point(4.3517 50.8467)"},
        {"iata": "BRU", "placeLabel": "Brussels-Capital Region", "pop": "1255795", "coord": "Point(4.3525 50.8467)"},
        {"iata": "BGY", "placeLabel": "Bergamo", "pop": "121108", "coord": "Point(9.67 45.695)"},
        {"iata": "BGY", "placeLabel": "Milan", "pop": "1371498", "coord": "Point(9.19 45.4669)"},
        {"iata": "CRL", "placeLabel": "Q81046", "pop": "204322", "coord": "Point(4.4442 50.4167)"},
        {"iata": "XXX", "placeLabel": "Faraway", "pop": "9000000", "coord": "Point(100 10)"}])
    assert [p["name"] for p in served["BRU"]] == ["Brussels"] and "CRL" not in served
    city = ourairports.city
    assert city("BRU", "Zaventem", {}, served["BRU"], (50.90, 4.48)) == "Brussels"
    assert city("BGY", "Orio al Serio (Bergamo)", {}, served["BGY"], (45.67, 9.70)) == "Milan"
    assert city("BGY", "Bergamo", {}, served["BGY"], (45.67, 9.70)) == "Bergamo"
    assert city("BGY", "Orio al Serio", {"BGY": "Bergamo"}, served["BGY"], (45.67, 9.70)) == "Bergamo"
    assert city("XXX", "Smalltown", {}, served["XXX"], (0, 0)) == "Smalltown"
    assert city("CRL", "Charleroi, Gosselies", {}, None, (50.46, 4.45)) == "Charleroi"
    assert city("KEF", "Reykjavík", {}, [{"name": "Keflavík", "population": 15000, "point": None}], (63.98, -22.6), 118000) == "Reykjavík"
    assert city("KBP", "Boryspil", {}, [{"name": "Kyiv", "population": 2900000, "point": None}], (50.34, 30.89), 60000) == "Kyiv"
    # Wikidata sometimes names a region; only towns GeoNames knows in that country count.
    towns = {("PH", "angeles"): 300000, ("PH", "mabalacat"): 250000, ("DE", "frankfurt am main"): 750000}
    assert city("CRK", "Mabalacat", {}, [{"name": "Central Luzon", "population": 12000000, "point": None}], (15.19, 120.56), 250000, "PH", towns) == "Mabalacat"
    assert city("LUM", "Dehong", {}, [{"name": "statutory interpretation", "population": 0, "point": None}], (24.4, 98.53), None, "CN", towns) == "Dehong"
    assert city("KBP", "Boryspil", {}, [{"name": "Kyiv", "population": 2900000, "point": None}], (50.34, 30.89), 60000, "UA", {("UA", "kyiv"): 2900000}) == "Kyiv"
    sizes = ourairports.town_sizes([{"name": "Reykjavík", "asciiname": "Reykjavik", "alternatenames": "Reikiavik,Rejkjavik", "country": "IS", "population": "118918"}])
    assert sizes[("IS", "reykjavik")] == 118918


def test_open_meteo_hourly_limit_stops_at_once():
    import io
    import urllib.error
    from pipeline import core

    calls = []

    def refuse(request, timeout):
        calls.append(request.full_url)
        raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", {},
                                     io.BytesIO(b'{"error":true,"reason":"Hourly API request limit exceeded. Please try again in the next hour."}'))
    original = core.urllib.request.urlopen
    core.urllib.request.urlopen = refuse
    try:
        try:
            core.download("https://marine-api.open-meteo.com/v1/marine?x")
        except urllib.error.HTTPError as error:
            assert error.code == 429 and sea.limit_text(error) == "Hourly limit"
    finally:
        core.urllib.request.urlopen = original
    assert len(calls) == 1  # no waiting and retrying for an hour's limit
