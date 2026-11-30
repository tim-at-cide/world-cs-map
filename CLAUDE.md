# Player Pool – project context

Player Pool (called World CS Map until 30 Nov 2026; the repo and web address keep `world-cs-map`) is Tim's fan project: an interactive map of professional Counter-Strike players and who they have played with. The aim is a scouting and team-building tool for esports general managers (contracts and availability, free agents, player profiles, player-to-player compatibility). Free data sources first.

## Status (30 Nov 2026)

- One map, `map/` (Tim only wants the full world map). Liquipedia is the source; Valve data and earlier nationality lookups only fill gaps. The earlier Valve-only maps (World, Feb 2022 version, Swedish) are in git history; their data lives on in `data/complement/`.
- Players: the Valve pro pool (on a Valve top-150 roster since 2024) plus active free agents (Liquipedia-active, no team, left a pro-pool team in the last 12 months). Links: shared Liquipedia roster time over whole careers.
- Liquipedia API (LiquipediaDB v3) access granted end of Nov 2026, for a free, non-commercial fan project with public code. Keep it that way unless agreed with Liquipedia.
- `scripts/fetch_liquipedia.py` and `.github/workflows/fetch-liquipedia.yml` fetch Liquipedia data into `data/liquipedia/` (gzipped). Runs are started by hand (Actions → Run workflow → full, "max_calls" default 300, one call every 2 s); each resumes where the last stopped and stops cleanly at HTTP 429. The first full run hit the rate limit after 108 calls. Max 1000 rows per call.
- Liquipedia's `player` table only has 5,593 CS players (pages with the newer profile box); rosters (`squadplayer`, 38,536 rows) mention ~13,900 people. The builder treats roster-only people as Liquipedia people too (nickname, real name, nationality from roster rows). Some teams don't store current rosters; then the player profile's `teampagename` gives the current team.
- `scripts/build_map.py` + `scripts/layout/layout.mjs` build `map/data.json`; the fetch workflow runs them after every successful full run (once the player and squadplayer tables are complete) and commits the new map. Matching is deterministic (ties go to same nationality, then shared teams, then name). First real build 30 Nov 2026: 1,724 players, 1,550 of 1,694 Valve players matched, 10 renamed duplicates merged, 11,435 links. Review `data/build/match_review.csv` after each build (no page, weak or contested matches, merges, nationality changes).
- Plans: `docs/roadmap.md` (Liquipedia steps and build order) and `docs/data-review.md` (all data sources and the 36 feature ideas).

## How the map works

- `map/index.html` uses D3 7.9 from cdnjs and loads `map/data.json`.
- `data.json`: `countries`, `clusters` (country circles), `nodes` as arrays (0 nick, 1 cc, 2 est, 3 tier, 4 best Valve rank or 999, 5 best team, 6 date, 7 status, 8 team now, 9 last ranked match, 10 ranked matches, 11 x, 12 y, 13 r, 14 Liquipedia page, 15 name, 16 birth date, 17 roles, 18 nationality source lp/lookup/est, 19 other nationalities, 20 earnings) and `edges` (0 a, 1 b, 2 score, 3 months, 4 Valve ranked matches together, 5 stints, 6 together now, 7–9 score parts, 10 teams [name, from, to, ranked matches]).
- Statuses: signed (on a roster), benched (on a roster, inactive), staff (coach or staff now), free (Liquipedia-active, no team), retired (Liquipedia inactive or retired), unknown.
- Score: time together 54·(1−e^(−months/13.6)), +8 per extra stint (max 24), +10 if on the same roster now or +5 if together in the last year.
- Tabs on the same page: Map, Players, Team builder (`body[data-view]`: map / list / team). Players tab: every map player in a sortable table (Team, Player, Country, Status, Team now, Role, Age; Tim removed best rank, matches, teammates and prize money on 30 Nov 2026; default order is best Valve team rank) with filters (search, country, status, role, team level, age range), CSV download of the filtered rows with the same columns, + / ✓ to add or remove from the team builder, click a name to open them on the map.
- Team builder tab (same page): 5 player slots + coach, chemistry = average pair score over the 10 pairs (0 for pairs who never shared a roster), suggestions from pair scores, Liquipedia role warnings (no IGL / no AWPer), region = most common Liquipedia region of the picks' countries. Exports a 1200×675 PNG drawn on canvas. Since 30 Nov 2026 it is a plain, light lineup sheet meant to invite changes rather than promote a team (Tim found the earlier dark, glowing version with a big chemistry number too flashy and "AI-looking"): team name, "What would you change?", the five as a list (flag, nick, role, team now), coach, and the strongest pairs who have played together, in words. No chemistry number, no prize money; signed "Player Pool" with the Liquipedia credit; no player photos: not in the API, separately licensed, and Claude doesn't put photos of real people into what it builds) ("Post on X": on touch devices the share menu gets picture + text + link; on computers the picture is copied to the clipboard and x.com/intent/tweet opens with text and team link, the user pastes the picture; also Download) and a link with the team in the hash (`#team=…&p=page~page…&c=coachpage`). Team saved in localStorage (`wcsm-team`). `data.json` has `coaches` ([nick, cc, page, name, team now, last team, [[player index, months coached]]], head coaches on pro-pool teams in the last 3 years) and `regions` (cc → Liquipedia region).
- Link previews: og/twitter meta tags on `map/index.html` and `index.html` point to the static `map/og.png` (redraw with `scripts/og/`). A per-team preview image would need a server (the team lives in the URL hash, which crawlers don't see).
- Women's-circuit rosters were filtered out of the Valve pool by hand earlier; free agents added from Liquipedia aren't filtered that way yet.

## Rules

- Never put the Liquipedia API key in a page or a commit. It is the `LIQUIPEDIA_API_KEY` repository secret, used only by the Action.
- Fetch on a schedule and cache; pages never call the API.
- Credit Liquipedia (CC-BY-SA 3.0, with a link) wherever its data is shown. Data in `data/` is shared under the same licence.
- Don't copy Liquipedia images or logos.
- Stay within the rate limit of the Liquipedia plan (shown in the LiquipediaDB dashboard).
- Private notes and shortlists don't go in this repo; it is public.

## Owner

Tim Fors Elington (GitHub: tim-at-cide, X: @ForsElington).
