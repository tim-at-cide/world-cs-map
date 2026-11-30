# World CS Map – project context

Tim's fan project: an interactive map of professional Counter-Strike players and who they have played with. The aim is a scouting and team-building tool for esports general managers (contracts and availability, free agents, player profiles, player-to-player compatibility). Free data sources first.

## Status (30 Nov 2026)

- Three prototype maps in `map/`, built as Claude artifacts and copied here:
  - `map/world/` – the current World CS Map (1,735 players, Valve lineups Oct 2024 to Nov 2026). Shared publicly as a Claude artifact.
  - `map/world-since-2022/` – newer version whose links use every Valve lineup back to Feb 2022 (1,694 players on a top-150 roster since Nov 2024). Was a private preview.
  - `map/sweden/` – the earlier Swedish CS Map, with hand-checked statuses for Swedish players. Data is embedded in the page.
- Liquipedia API (LiquipediaDB v3) access granted end of Nov 2026, for a free, non-commercial fan project with public code. Keep it that way unless agreed with Liquipedia.
- `scripts/fetch_liquipedia.py` and `.github/workflows/fetch-liquipedia.yml` fetch Liquipedia data into `data/`. Not yet run against the real API; the next step is the `sample` run.
- Plans: `docs/roadmap.md` (Liquipedia steps and build order) and `docs/data-review.md` (all data sources and the 36 feature ideas).

## How the maps work

- Each map is one `index.html` using D3 7.9 from cdnjs. The world maps load `data.json` from the same folder; the Swedish map has its data inline.
- `data.json` has `updated`, `lastdata`, `countries`, `clusters`, `nodes` (players) and `edges` (pairs of teammates with time together and shared lineups).
- Data today: Valve Regional Standings lineups, nationality from Ensigame and Hotspawn checked against other stats sites, status from each player's last ranked match (90-day rule), women's-circuit rosters filtered out by hand.

## Rules

- Never put the Liquipedia API key in a page or a commit. It is the `LIQUIPEDIA_API_KEY` repository secret, used only by the Action.
- Fetch on a schedule and cache; pages never call the API.
- Credit Liquipedia (CC-BY-SA 3.0, with a link) wherever its data is shown. Data in `data/` is shared under the same licence.
- Don't copy Liquipedia images or logos.
- Stay within the rate limit of the Liquipedia plan (shown in the LiquipediaDB dashboard).
- Private notes and shortlists don't go in this repo; it is public.

## Owner

Tim Fors Elington (GitHub: tim-at-cide, X: @ForsElington).
