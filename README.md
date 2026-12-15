# PackWise data

Open travel data for the [PackWise](https://github.com/sebastiaan99) iPhone app, rebuilt from public sources and
published on GitHub Pages: **https://sebastiaan99.github.io/packwise-data/v1/manifest.json**

No personal data lives here, and none ever should: this repository is public.

| Dataset | Source | Licence | Read |
|---|---|---|---|
| `countries` | mledoze/countries + PackWise's own table (`data/curated/`) | ODbL 1.0 | monthly |
| `airports` | OurAirports | Public domain | weekly |
| `stations` | Trainline stations | ODbL 1.0 | weekly |
| `visa_BE` | imorte/passport-index-data (indicative only) | MIT | monthly |
| `fx` | ECB reference rates via Frankfurter | ECB terms | daily |
| `airlines` | Wikidata (+ OpenFlights for missing names, PackWise corrections) | ODbL 1.0 | monthly |
| `holidays` | OpenHolidays (+ Flemish school holidays), Nager.Date | ODbL 1.0 | quarterly |
| `priceLevels` | Eurostat PPP, World Bank (Belgium = 100) | CC BY 4.0 | yearly |
| `fuel` | EU Weekly Oil Bulletin (EU 27) | EC re-use, attribution | weekly |
| `tolls` | Autovig (vignettes) | CC BY 4.0 | monthly |
| `trainsNight` | Open Night Train Database, © Back-on-Track Europe | ODbL 1.0 | weekly |
| `destinations` | GeoNames cities15000 + Wikidata (UNESCO) + `data/curated/destinations.yaml` | CC BY 4.0 | quarterly |
| `climate` | Open-Meteo ERA5 archive, 10-year monthly averages (built a part per run) | CC BY 4.0 | yearly |
| `sea` | Open-Meteo marine, sea temperature since 2022 (built a part per run) | CC BY 4.0 | yearly |
| `routes` | Wikipedia "Airlines and destinations" + Wikidata | CC BY-SA 4.0 | weekly |
| `evCharging` | NDW (Dutch access point), Eurostat household electricity | CC BY 4.0 / CC0 | weekly |

Every source, licence and cadence is in [`sources.yaml`](sources.yaml); attributions in [LICENSES.md](LICENSES.md).
What the AI agent may do: [AGENT.md](AGENT.md).

## How a run works

1. `.github/workflows/publish.yml` runs daily. A source is read only when it is due.
2. Each dataset is parsed, then checked: JSON Schema (`schemas/`), links between datasets, plausibility rules and size
   guards (`pipeline/validate.py`). A dataset that fails keeps its previous version online and opens an issue.
3. Changed data gets a new version number. Versioned files never change; the last 5 stay online.
4. `site/` is deployed to GitHub Pages with a manifest listing the sha256 of every file.

## Run it on a Mac

```bash
uv sync
uv run pytest
uv run python -m pipeline run --force --site site     # downloads the sources; writes site/
uv run python -m pipeline licenses                      # after changing sources.yaml
```
