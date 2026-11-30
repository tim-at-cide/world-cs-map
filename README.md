# World CS Map

A free, non-commercial fan project: a map of professional Counter-Strike players, who they have played with, and how well they fit together. The goal is a scouting and team-building tool for general managers.

## Maps

- [`map/world/`](map/world/) – the World CS Map: every player on a Valve-ranked roster, linked to the teammates they've played with (Valve lineups, Oct 2024 to Nov 2026).
- [`map/world-since-2022/`](map/world-since-2022/) – the same map with links built from every Valve lineup back to Feb 2022.
- [`map/sweden/`](map/sweden/) – the Swedish CS Map.

Each map is a single `index.html`. Open it through a web server (or GitHub Pages) rather than straight from disk, because the world maps load `data.json` from the same folder.

## Data sources

- **Valve** – lineups, results and team ranks from the [Counter-Strike regional standings](https://github.com/ValveSoftware/counter-strike_regional_standings).
- **Nationality** – player pages on Ensigame and Hotspawn, checked against other stats sites for the harder cases.
- **Liquipedia** – players, rosters with join and leave dates, roles, coaches and transfers, from the [LiquipediaDB API](https://liquipedia.net/api-terms-of-use). Data from [Liquipedia](https://liquipedia.net/counterstrike/), licensed [CC-BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). Data in `data/liquipedia/` and `data/sample/` is shared under the same licence.

## How the Liquipedia data is fetched

`scripts/fetch_liquipedia.py` runs as a GitHub Action (`.github/workflows/fetch-liquipedia.yml`). It reads the API key from the `LIQUIPEDIA_API_KEY` repository secret, keeps to a fixed delay between calls, and saves the results to `data/`, so the maps read stored files and never call the API themselves.

- `sample` mode fetches a few rows from each table to check access.
- `full` mode fetches whole tables. Each run makes a limited number of calls and the next run continues where it stopped.

## Docs

- [`docs/roadmap.md`](docs/roadmap.md) – plan for the Liquipedia data and the build order.
- [`docs/data-review.md`](docs/data-review.md) – review of every data source and 36 feature ideas.

## Licence

Code: MIT (see `LICENSE`). Liquipedia data: CC-BY-SA 3.0, as above.
