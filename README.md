# Playerpool

(Repository: `world-cs-map`; the project was called World CS Map until 30 Nov 2026.)

A free, non-commercial fan project: a map of professional Counter-Strike players, who they have played with, and how well they fit together. The goal is a scouting and team-building tool for general managers.

## The map

[`map/`](map/) – Counter-Strike pros and active free agents, grouped by nationality, with a line for every pair who shared a roster at any point in their careers. `index.html` loads `map/data.json`; open it through a web server (or GitHub Pages) rather than straight from disk.

Who is on it: everyone on a Valve top-150 roster since 2024, everyone on the current Liquipedia roster of a team those players have played for (academies and other teams outside Valve's ranking), plus active free agents who left one of those teams in the last 12 months.

The home page is the map, behind a short intro with a player search and a player in the spotlight; click or press *Explore the map* to use it. Tabs: **Players**, with two lists: *Pros* (everyone in the pro scene now, a sortable table with one set of filters: availability, status, role, region, team level, age) and *Talents* (the best FACEIT players outside the pro pool and young players, sortable by their recent FACEIT match stats, from `map/radar.json`), each with CSV download; **Market News** (tables of confirmed moves and benchings, rumours, and transfer fees, each row with its source, and how certain it is for rumours and fees); **Team Builder** (start from scratch, or fill in players from a real team; click an empty slot or press *Replace* to get ranked candidates with the reasons in words, plus chemistry, roles, Valve region and an estimated team value); and **Scouting** (everyone you're scouting in one list, with a stage, notes, side-by-side compare and CSV export; signed in, also *scout reports*: named lists you fill with pros and talents from anywhere on the site, alone or with others in a workspace). Signed out, the list is kept in your browser only.

Every player has a **profile** with its own link (`https://playerpool.app/#player=<Liquipedia page>`): availability first, a rough estimated value, then role, age, current and best team rank, team results with and without him, a career timeline, the team's Valve rank month by month, FACEIT numbers, links to his HLTV stats and X account, and who to ask about him (coaches and former teammates who worked with him longest, with the years and their X accounts).

Each player shows when they joined their team, loans, benchings and the **chance they leave their team within 6 and 12 months**. Real contract dates aren't public in Counter-Strike, so the chance is learned from Liquipedia roster history since 2019. It uses time on the team, team level, region, the player's earlier stints and teammates leaving, and it's checked against what really happened: see [docs/contract-backtest.md](docs/contract-backtest.md). Contract ends that were announced publicly are kept by hand in `data/contracts/reported.csv` and shown with their source.

**Estimated value** (a concept): every signed player and free agent gets a rough value range in euros from the team's place in Valve's ranking, age, role, being benched and a contract end that was reported publicly. The rank is the place the team has held in at least three of the last 12 months with the player, top-10 teams get no upper end, and offers and asking prices in `data/transfers/prices.csv` set the ends when there are any. Free agents go by the last ranked team they were on, worth less the longer ago that is, and are marked as free agents: there's no buyout to pay. It's a rule of thumb, checked against the reported fees, and shown with that check on each profile; see [`scripts/build_value.py`](scripts/build_value.py).

**Transfer fees and rumours** are kept by hand in `data/transfers/` (`fees.csv`, `rumours.csv`), one row per claim with who said it and a link, labelled official, reported, rumour or denied. Fees rarely get confirmed in Counter-Strike and reports disagree, so the page shows the most trusted claim and lists the others, denials included. Amounts are shown in euros; dollar figures are converted at the ECB's rate for the month of the move (`usd_per_eur.csv`). `scripts/build_fees.py` matches fees to Liquipedia's transfers and closes a rumour when Liquipedia records the move.

## Data sources

- **Liquipedia** (main source) – players, nationalities, status, roles, birth dates, and rosters with join and leave dates, from the [LiquipediaDB API](https://liquipedia.net/api-terms-of-use). Links between players come from shared roster time. Data from [Liquipedia](https://liquipedia.net/counterstrike/), licensed [CC-BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). Liquipedia data in `data/` and `map/data.json` is shared under the same licence.
- **Valve** (complement) – team ranks and ranked matches from the [Counter-Strike regional standings](https://github.com/ValveSoftware/counter-strike_regional_standings), which Liquipedia doesn't have. Kept in `data/complement/`: the earlier Valve-only maps, and `valve_standings.json.gz` (every monthly global ranking since 2024 and Valve's country-to-region table, from `scripts/fetch_valve.py`). Every ranked match since Feb 2024 with its lineup is in `data/valve/vrs.json.gz` (`scripts/fetch_valve_matches.py`, refreshed weekly by `.github/workflows/fetch-valve.yml`); from it each player gets their **team results**: share of ranked matches won with them in the lineup, the record against top-30 teams, and where each team ranked before and after their time there. These are team results, not personal stats.
- **FACEIT** – each player's FACEIT account, level and Elo, FACEIT's rankings per region and country, and lifetime stats, from the [FACEIT Data API](https://docs.faceit.com/docs/data-api/). FACEIT's terms don't allow permanent or redistributed copies, so the raw data stays in the GitHub Actions cache and only what the pages show is in `map/`; it isn't covered by the CC-BY-SA licence.
- **News reports** (kept by hand) – reported transfer fees and rumours in `data/transfers/`, each with its source link. Only the figure, who said it and a short note in our own words are kept, never article text.
- **Stats sites** (complement) – nationality found earlier on Ensigame, Hotspawn and others, used only for players with no Liquipedia page or nationality. Their links come from Valve lineups.

## Building the map

```
python3 scripts/build_map.py          # needs: pip install pycountry numpy; cd scripts/layout && npm install
python3 scripts/contract_backtest.py  # scores the contract estimate against past moves, writes docs/contract-backtest.md
```

Both fetch workflows run this automatically after each full run. `build_map.py` matches each Valve player to a Liquipedia page, adds active free agents, works out links and scores, and writes `data/build/players.csv` and `data/build/match_review.csv` (Valve players that need a look). `scripts/layout/layout.mjs` then places countries and players and writes `map/data.json`. Contract estimates come from `scripts/contract_model.py`; FACEIT links and the talent radar (`map/radar.json`, plus `data/build/faceit_review.csv`) from `scripts/build_extras.py`; team results from `scripts/build_results.py`. Profiles and the Market (`map/extra.json`, `map/careers.json`, `map/market.json`) come from `scripts/build_profiles.py`, using Liquipedia and Valve data only.

## How the Liquipedia data is fetched

`scripts/fetch_liquipedia.py` runs as a GitHub Action (`.github/workflows/fetch-liquipedia.yml`). It reads the API key from the `LIQUIPEDIA_API_KEY` repository secret, keeps to a fixed delay between calls, and saves the results to `data/`, so the maps read stored files and never call the API themselves.

- `sample` mode fetches a few rows from each table to check access.
- `full` mode fetches whole tables. Each run makes a limited number of calls and the next run continues where it stopped.

It runs every morning when the day's transfer news is pushed to `data/transfers/` (around 07:30 in Sweden): a fresh full pull of about 120 calls. If Liquipedia's rate limit stops it, it waits an hour and starts a run that finishes the pull. Scheduled runs at 04:17 and 05:47 UTC are the backup; GitHub often starts those hours late. The map is rebuilt whenever a table changed. The newest tables are kept in the GitHub Actions cache, which the Valve and FACEIT workflows also use for their rebuilds; the repo gets a copy only on Mondays (or when the workflow is started by hand), so it doesn't grow by about 6 MB a day. Local builds use that weekly copy.

## How the Valve data is fetched

`.github/workflows/fetch-valve.yml` clones Valve's public repository every morning at 04:53 UTC (or when started by hand). `scripts/fetch_valve_matches.py` reads each snapshot's global standings and roster pages, and `scripts/fetch_valve.py` refreshes the monthly rankings and regions in `data/complement/` from the same clone. The same match appears in many snapshots, so each team's side of a match is counted once (same day, same result, four of five players the same). When Valve has published something new, the workflow rebuilds the map. No key is needed.

## How the FACEIT data is fetched

`scripts/fetch_faceit.py` runs as a GitHub Action (`.github/workflows/fetch-faceit.yml`) every night (set for 15:41 UTC, but GitHub starts it 6 to 7 hours late, around 23 in Sweden) or when started by hand, with the key in the `FACEIT_API_KEY` repository secret. Each `full` run refreshes what is older than six days, most useful first (rankings, account links, map players, talents' recent form and match details, then lifetime stats), and stops after its call budget of 20,000; the next night continues. At night it only fetches: the morning's Liquipedia run puts the new numbers on the site. Between runs the raw data sits in the Actions cache, not the repo. `sample` prints which fields came back, and saves nothing.

## Tests

`.github/workflows/test.yml` runs them on every pull request and on pushes to `main` that touch the page, the scripts or the database: the estimated value (`scripts/test_value.py`), the database and who can reach what, the AI connection, and the page in a browser (`supabase/tests/`).

## Privacy

[`privacy.html`](privacy.html) says what the site shows about players, what it stores about visitors (nothing beyond your own browser), and how a player can ask to be left out.

## Docs

- [`docs/roadmap.md`](docs/roadmap.md) – plan for the Liquipedia data and the build order.
- [`docs/data-review.md`](docs/data-review.md) – review of every data source and 36 feature ideas.

## Licence

Code, design and texts: © 2026 Tim Fors Elington, all rights reserved (see `LICENSE`). The code is public to read, not to reuse; versions up to 19 December 2026 were MIT. Liquipedia data, and data adapted from it: CC-BY-SA 3.0, as above. FACEIT data: FACEIT's, used through their Data API.
