# FACEIT data

Fetched by `scripts/fetch_faceit.py` (the "Fetch FACEIT data" workflow) from the
[FACEIT Data API](https://docs.faceit.com/docs/data-api/), game `cs2`.

This is FACEIT's data, not Liquipedia's, so the CC-BY-SA licence of `data/liquipedia/`
does not cover it. FACEIT's Developer Tools terms don't allow permanent copies,
databases or redistribution of API content, so the files below are **not in this
repo**: they live in the GitHub Actions cache between runs (`.gitignore` keeps them
out), and only what the pages show is built into `map/data.json` and `map/radar.json`.
The cache is dropped after 7 days without a run; the next FACEIT run then starts over.

| File | What it holds |
| --- | --- |
| `links.json.gz` | FACEIT accounts found by a lookup (Steam ID, FACEIT nickname, or an exact nickname in the same country), by Liquipedia page or `nick:<nickname>|<country>`. Links straight from a Liquipedia profile need no lookup and aren't stored here |
| `players.json.gz` | Per account: nickname, country, Elo, level, region, Steam ID, month the account was created, verified, date fetched |
| `rankings.json.gz` | The top of FACEIT's ranking per region and per country: `[position, id, nickname, country, Elo, level]` |
| `details.json.gz` | Lifetime matches, win %, K/D, headshot %, ADR, and the date of the last match |
| `elo.json.gz` | One Elo reading per account per day it was seen (last 400 days), to show who is rising |
| `_state.json` | What the last run did |

Anyone who wants their FACEIT account left out of the talent radar can open an issue; add them to `exclude.txt` (FACEIT nickname, FACEIT player id or Liquipedia page, one per line).
