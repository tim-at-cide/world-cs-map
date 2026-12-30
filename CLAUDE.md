# Playerpool – how the code works

Playerpool is a free site about professional Counter-Strike players: who they have played with, where they play now, and how well they fit together. Live at https://playerpool.app/ (the repo keeps its first name, `world-cs-map`).

**This file is technical only, and the repo is public.** Decisions, their background and older versions are in the Claude project "CS map", in `claude/playerpool-notes-full.md` (a copy of this file from 26 Dec 2026, before it was shortened). Read that when the reason behind something matters. Never put plans, reviews, quotes from people, business ideas or talks with data providers in this repo: not in files, comments, commit messages or pull requests. Save those in the project.

## What the site publishes

- GitHub Pages builds `main` from the top folder. `_config.yml` is a list of what goes on the site: everything else is left out. **A new page, picture or data file needs a line there**, or it's missing on the site. `scripts/test_site.py` checks it with GitHub's own builder on every pull request.
- Pages: `index.html` (the whole app), `about.html`, `privacy.html`, `connect.html`, `numbers.html` (how the site is used, only for the owner), and `404.html` for addresses that don't exist (its links start with `/`). The icon is `favicon.svg`; `favicon.ico` and `apple-touch-icon.png` are drawn from it. A new page also goes in `sitemap.xml`. Data files and pictures are in `map/`; the small pages in `map/` only send old links on. Keep them.
- Don't delete `CNAME`: GitHub Pages reads the domain from it.
- Every push to `main` is live about a minute later, whether the tests pass or not.

## Where the data comes from

| Source | Fetched by | Raw data kept in |
| --- | --- | --- |
| Liquipedia (main source) | `scripts/fetch_liquipedia.py`, `fetch-liquipedia.yml` | Actions cache `liquipedia-*`; a copy in the repo on Mondays or after a run by hand |
| Valve standings and ranked matches | `scripts/fetch_valve.py`, `fetch_valve_matches.py`, `fetch-valve.yml` | `data/complement/`, `data/valve/vrs.json.gz` |
| FACEIT | `scripts/fetch_faceit.py`, `fetch_league.py`, `fetch-faceit.yml` | Actions cache `faceit-*` and `league-faceit-*`, never the repo |
| Leetify | `supabase/functions/leetify/`, live per player | The function's memory, at most 7.5 hours |
| Fees, rumours, reported contract ends | By hand and by a scheduled Claude task | `data/transfers/`, `data/contracts/reported.csv` |

- **Morning:** the scheduled task pushes `data/transfers/` around 07:30 in Sweden (only the date, in `last_checked.txt`, when there is no news), which starts the Liquipedia run (a new pull when the last is over 12 hours old, about 120 calls, stops cleanly at HTTP 429, waits an hour and finishes in a second run). It restores the FACEIT cache and rebuilds the map. The scheduled times in the workflow are the backup, since GitHub often starts them hours late.
- **Night:** the FACEIT run (set for 15:41 UTC, usually starts around 23 in Sweden) only fetches; the morning's rebuild shows the numbers. The job `league` after it commits only `map/league.json`. At most 80,000 calls, 10 a second. A 429 ends it cleanly. A cache made on a branch can't be read on `main`.
- The Claude GitHub connection can't start workflows: Tim does that under Actions.
- The `liquipedia-*` cache holds the finished tables, the place and the table a rate limit stopped halfway (`_partial/`). Its paths must be the same in all three workflows, or the cache isn't found.
- Cache and commit: never commit raw FACEIT data (`.gitignore`) or Steam IDs. Only what the pages show goes into `map/`. The build log and `data/build/faceit_review.csv` are public, so no unconfirmed account names there.

## Building

- `python scripts/build_map.py` (needs `pip install pycountry numpy` and `npm ci` in `scripts/layout`) writes everything in `map/`. It calls `build_profiles.py` (`extra.json`, `careers.json`, `market.json`, `teams.json`), `build_fees.py`, `build_value.py`, `build_results.py`, `build_extras.py` (`radar.json`) and last `build_lists.py` (`lists.json`, `groups.json`, `prospects.json`).
- **Never commit `map/data.json` or `map/radar.json` from a local build.** Local builds have no FACEIT data and would wipe it. After one: `git checkout map/data.json map/radar.json data/build/faceit_review.csv`. `extra.json`, `careers.json`, `market.json`, `teams.json` and `lists.json` use no FACEIT figures and can be committed (run `python scripts/build_lists.py` again after the checkout).
- **Nothing goes live when much of the data is gone:** in every workflow `scripts/check_data.py` compares each build with the last one (`data/build/counts.json`, limits in `LIMITS`). Too big a drop fails the run and the site keeps what it has; it goes through by itself once the data is whole. A drop that's meant: run Fetch Liquipedia data by hand with the box ticked. A new data file needs a line in `count()`.
- Local builds use Monday's Liquipedia tables, so moves from the last days may be missing.
- Look through `data/build/match_review.csv` after changes to the matching.

## Who is in Playerpool

- **Pro pool:** Valve top-150 rosters since 2024; everyone in Valve's newest standings with 3+ ranked matches, the last within 90 days, whatever the rank (`valve_pool.py`); everyone on the current Liquipedia roster of a team a Valve pool player has played for (only the Valve pool's teams count, so it doesn't snowball); active free agents who left such a team in the last 12 months.
- Women's-circuit teams and players are left out for now: `womens_circuit()` in `build_extras.py`, list in `data/build/womens_teams.txt`.
- `profile_stints()`: when a team keeps no roster on Liquipedia, the player's profile gives the team.
- **Prospects** (`radar.json`): FACEIT level 10 from the rankings per region and country (`REGION_TOP`, `COUNTRY_TO`, `COUNTRY_MIN`, `COUNTRY_MAX`) and from every other flag in Europe's ranking at the same Elo (`FLAGS`, kept as `jp/EU`), plus Liquipedia players with under a year on rosters (`UPCOMING_MAX_ROSTER_DAYS`).
- **Three lists** (`build_lists.py`, constants at the top; `LISTS` in `index.html`): Pros = a top 150 team now, 5+ ranked matches for one in 6 months, or 20+ for any team. Low tier = the team outside the top 100, or not a pro by that. Prospects = only FACEIT. A player can be in two. Prospects with 20+ ESEA maps (`LGLOW`) in Advanced or higher are in Low tier too (`buildRows()` on the page).
- `data/faceit/exclude.txt`: people who asked to be left out, everywhere. `accounts.left_out()` finds every account that belongs to them; an account that would only be guessed to be theirs leaves Prospects too.

### Accounts and people
- `data/accounts.csv` is confirmed by hand and always wins (page, nickname, FACEIT id, HLTV `<id>/<name>`, source). Page `valve:<nickname>` = a prospect who is that nickname in Valve's lineups but isn't on the map: gets the team and results (`valve_only()`, in `split`). Also for one Liquipedia has a page for but no team.
- Otherwise: FACEIT id on Liquipedia, Steam ID (`by_steam()`), then nickname with checks (`by_nickname()`, `by_teammates()`, `by_team()`). `linkOf()`: `liquipedia`, `steam`, `hand` are sure; `name`, `nickname`, `team` show "Not confirmed". A nickname alone is never enough to join two people.
- `lists.json`: `same` = a prospect joined with a pro (`league` = proven by teammates, `name` = shown with "?"), `on` = placed on a team by league matches, `fix` and `split` = a namesake's ranked matches taken off, `maybe` = a prospect whose nickname has ranked matches nobody we have played: never joined, and not shown on the site. The page and the MCP (`untangle()`) apply them.
- **FACEIT's team names are never shown.** They're only used to work out who plays with whom.
- `scripts/hltv.py` works out who has an HLTV profile from our own data; overrides in `data/hltv.csv`. **Never read HLTV with a script or a browser tool:** its terms forbid it.

## Stats

- **The yardstick is the prospects:** percentiles, Consistency, role guesses and the mix compare with the prospects (in the lists: within the open list).
- Form = the last `FORM_N` = 30 matches (the ADR trend `TREND_N` = 50), read every night (`DAILY_DAYS`), as is the Elo of pros outside the rankings; Impact = match details for `DETAIL_N` = 50 (kept as sums of ten matches, never the matches). `place()` decides who is fetched first: the highest `FULL_TOP` = 1,400 by Elo, then the rest, ten matches at a time (`NEXT_TEN`).
- Other numbers of matches (`SAMPLES` = 20, 50, 100): `samples.json`, loaded when chosen (`#rwin`, `loadSmp()`, `setVs()`). Only the form figures; opponents and Impact have at most 50, so a level of opponents and a number of matches can't be chosen together.
- Thin figures are grey: `NEED` maps per stat (opening duels won and flashes 50, clutches 100, the rest `THIN` = 20; ADR trend `TREND`). "What stands out" follows the same limits. Never one combined score for a player.
- Opponents' Elo: `opponents.json`, levels with 10+ matches, this season only. `vsFor()` and `setVs()` swap every stat when a level is chosen. `ratings_are_elo()` checks FACEIT's team rating every night.
- Seasons: FACEIT resets Elo. Add new ones to `SEASONS` in `faceit_season.py`. Last season's Elo is marked, sorted last and left out of filters.
- League (`league.json`): ESEA, other leagues, cups and qualifiers in one figure, never averaged with pugs, and ADR never compared between divisions. Shown from `LGMIN` = 10 maps, grey under `LGFEW` = 20.
- Lifetime K/D above 4 is left out (`sane_kd()`).
- Pros show no FACEIT unless More stats is open. The profile has ranked matches, leagues and FACEIT side by side (`doneCard()`).
- Leetify: names and formats exactly as in their app, nothing recalculated, their logos unmodified, nothing kept over 8 hours: never in `map/*.json`, the database or a CSV. `private.leetify_round()` keeps only yes or no per player.

## Contracts and the chance of leaving

- No public source has contract dates. `scripts/contract_model.py` gives the chance of leaving within 6 and 12 months, learned from every pro stint since 2019; `contract_backtest.py` scores it and writes `docs/contract-backtest.md`. Always shown as an estimate. Events only count when strictly before the date.
- **Announced ends** (team or player): `data/contracts/reported.csv` (page, team, ends YYYY-MM[-DD], source, added, note). Shown only while the player is on that team.
- **Contract ends from news and insiders:** rows in `data/transfers/rumours.csv` with kind `contract`, `from` = the team, `to` empty, `ends` = YYYY-MM[-DD]. Always low certainty. `build_fees.contract_rumours()` uses the newest one, only when `reported.csv` has nothing for that team; a newest row that is denied or dead drops it.
- News layer: an open rumour raises the chance (`build_fees.news_layer()`, shifts in `data/transfers/news_shifts.json`, tested by `news_backtest.py`, `docs/news-backtest.md`). `extra.json` `nw`.
- "Likely to move" starts at 65% (`LIKELY`), 80% for 12 months. The number is in three places: the page, `private.take_data()` and the MCP function.

## Transfer fees and rumours

- `data/transfers/`; the comment lines at the top of each file explain every column.
  - `fees.csv`: one row per claim. Currency EUR, USD or "USD?" when it isn't clearly dollars; "+" in `high` = more than; kind buyout/loan/free/undisclosed; status official/reported/rumour/denied.
  - `rumours.csv`: kind move/leave/bench/loan/listed/contract; stage rumour/reported/agreed/denied/dead; fee_kind asking/offer/agreed.
  - `prices.csv`: offers, asking prices and "worth" from people who'd know. Guesses by teammates or value sites aren't prices.
  - `outlets.csv`: tier 1 team or player, 2 news with own sources, 3 sites passing on insiders, 4 social.
  - `usd_per_eur.csv`: the ECB's monthly average. Later months use the last row, so add one now and then.
- `build_fees.py` matches a claim to a Liquipedia transfer (player, teams, ±45 days), converts dollars at the month of the move, picks the claim to show (status, then tier, then newest; never a denial) and prints rows it can't use. Rumours close by themselves: happened, went elsewhere, or stale after 60 days.
- `certainty()`: high = official or tier 1; medium = reported, agreed or denied by tier 2; low = the rest.
- The scheduled task adds rows every morning without review and commits `data/transfers/` with `map/extra.json`, `careers.json` and `market.json` to `main`. It leaves `checked` empty.

## Estimated value

- `scripts/build_value.py`: a band from the team's Valve rank (`held_rank()`: held in 3+ of the last 12 monthly tables with the player) × age, AWP, bench and contract end, moved by the player's own newest fee (`own_fee()`) and by offers and prices (`claims()`). No upper end on a top-10 team (`open_top()`).
- The bands are the usual price. Reported fees are mostly the expensive ones, so check them against what teams say they paid in total too, not only against `fees.csv`.
- Free agents: the band of the last ranked team × 0.5, falling with time, shown as "if under contract". A team they only stood in for does not count (`own_team()`, `STANDIN_MONTHS`). They cost nothing in every budget filter, by status.
- `learn()` turns itself on at 40 deals (`GATE_DEALS`) if it helps (`GATE_GAIN`). `talVal()` on the page is for prospects: keep it in step with this file.

## Team ranks and results

- Ranks come from Valve's monthly global standings. `strict_team()` keeps academies apart. A player under two teams in one table: Liquipedia's team, else the highest ranked (`one_place()`). The best team rank in `data.json` is the best in `careers.json`, so they always agree. `close_team()` allows a loose name match only when someone in Valve's roster has played for the Liquipedia team; else the rank most teammates have.
- `build_results.py`: ranked matches with the player in the lineup, against the top 30, per spell, and with and without the player. The same match is counted once (same day, same result, four of five the same).

## Data files

- Keys (`pKey`): the Liquipedia page, else `nick|cc`; players known only from FACEIT are `fc:<FACEIT id>`.
- `data.json` `nodes`: 0 nick, 1 cc, 2 est, 3 tier, 4 best Valve rank or 999, 5 best team, 6 date, 7 status, 8 team now, 9 last ranked match, 10 ranked matches, 11 x, 12 y, 13 r, 14 Liquipedia page, 15 name, 16 birth date, 17 roles, 18 nationality source, 19 other nationalities, 20 earnings, 21 contract [0 since, 1 kind, 2–4 months by which it's 25/50/75% likely they've left, 5 loan from, 6 loan to, 7 benched since, 8 source, 9 % within 6 months, 10 within 12, 11 signs, 12 reported end, 13 its source, 14 its confidence], 22 FACEIT [id, nickname, Elo, level, how linked, 1 = last season's] or [], 23 team results [matches, wins, vs top 30, wins vs top 30, the same four for 12 months, spells] or [], 24 last FACEIT match (only for unclear status).
- `data.json` `edges`: 0 a, 1 b, 2 score, 3 months, 4 ranked matches together, 5 stints, 6 together now, 7–9 score parts, 10 teams. Also `coaches`, `regions`, `valve`, `clusters`, `countries`.
- `radar.json` rows: 0 nick, 1 cc, 2 age, 3 pool/lp/none, 4 map index or -1, 5 page, 6 status, 7 team, 8 roles, 9 FACEIT id, 10 FACEIT nick, 11 Elo, 12 level, 13 region, 14 region rank, 15 country rank, 16 matches, 17 K/D, 18 HS %, 19 win %, 20 last match, 21 Elo change, 22 FACEIT since, 23 how linked, 24 form (`FORMK` on the page: `FORM_KEYS`, consistency, kills per match), 25 flags, 26 Impact and role guess, 27 last season's Elo, 28 [opponents' average Elo, matches], 29 HLTV nickname, 30 [day the form was read, day Impact was] or [].
- `prospects.json`: the first 100 of `radar.json`'s prospects (same rows), `n` = how many there are, `league` = their part of `league.json`. Prospects opens on it while the rest loads, only without filters or another sorting (`asOpened()`).
- `samples.json`: FACEIT id → {matches: figures in the order of `keys`}; `samples` in `radar.json` says which there are.
- `queue.json`: FACEIT duos, see `pack_queue()` in `build_extras.py`; `queue` in `radar.json` = how many. The button is hidden at 0.
- `extra.json`: `p` key → [team rank, Valve's team name, then a copy of the contract estimate], `val` value, `nw` news, `x` X account, `hl` HLTV, `vrs` country → region. `careers.json` `p`: `s` stints, `t` Valve names, `r` rank by month, `f` fees. `market.json`: `transfers`, `fees`, `rumours`. `teams.json`: roster stints of people not on the map. `lists.json`: see the docstring in `build_lists.py`. `groups.json`: the docstring of `together()` there. `league.json`: the docstring in `fetch_league.py`.
- **The database reads `data.json`, `extra.json` and `market.json` by position and name**, and the MCP and Leetify functions read `map/` too. A change to these files, or to `avail()`, needs the same change in `private.take_data()` and `supabase/functions/mcp/data.ts`.
- Statuses: signed, benched, staff, free, retired, unknown. Unknown is hidden unless the player was on FACEIT in the last 30 days or is searched by name.
- Pair score: 54·(1−e^(−months/13.6)), +8 per extra stint (at most 24), +10 if together now, +5 if within a year. Time together comes from Liquipedia's rosters; where it has none for the pair, from Valve's lineups (`valve_pool.played_together()`: 4+ match days over 14+ days). Chemistry = the average over the pairs of min(100, score × 100/66).

## The page (`index.html`)

- D3 7.9 from cdnjs. Every data file goes through `dataUrl()` (`GAMES`, `GAME`). Text from people or data goes through `esc()` before it becomes HTML.
- **Addresses:** `setView()` pushes `#view=…` with filters and sorting. A new filter needs an id in `LFALL` and a line in `FKEYS`; a new stat a column in `LCOLS`, its key in `RNGK` and in its group under More stats (`SGRP`). Also `#player=`, `#teampage=`, `#org=`, `#team=`, `#scout=`, `#invite=`, `#connect=`. Old addresses keep working (`VALIAS`). Country takes several: `country=se.dk`, and `-ru.by` = everyone except those (`ccSplit()`, `ccOpt()`).
- **Back goes to where you were** (`keepPlace()`, `toPlace()`). Never call `window.scrollTo` for a page someone comes Back to.
- **One engine for the lists:** `LCOLS`, `filtered()`, `renderList()`. What's filtered or sorted on is always shown as a column, and filters in use stay in sight (`drawChips()`).
- **The same tap everywhere:** the row opens the player, + adds to a lineup, ☆ saves to scouting, ★ opens the menu with the reports. A removed player can be undone, and in a shared workspace it asks first.
- Words: lineup, prospects, chemistry, "Worked with". Gender-neutral.
- **Look:** three levels, `--bg`, `--card`, `--pop`. Orange = buttons, links and who's picked (`--acct` for text, `--accb` under white text, `--acc` for lines); green = free, high certainty; yellow = benched, on trial, medium; blue = strengths. Text at least 4.5:1. Light is the default; use `isDark()`, never the media query.
- **Phones:** fields 16 px or more under 700 px (iPhones zoom in otherwise), heights in `svh`, never `dvh`. Check at 360 and 390 px, and tables from 1,280 px.
- Team Builder: a slot holds an index into `N` or `"@" + key`; always read it with `plr(i)`. Candidates come from the same three lists as Players (`candidates()` for Pros and Low tier, `talCands()` for Prospects). Pros and Low tier are ranked by team level, role, chemistry and region. A roster's region follows Valve's rule.
- **Duos & trios** (`#view=duos`, `renderDuos()`): two or three on the same team now, all playing or all benched, one slot per role. Its own page under Players, not part of the lists' engine. Drawn as a table like the lists (`duHead()`, `duWho()`): one `tbody` per group, a line per player, and what they've done together once beside them. The headings sort; up to 1,060 px each group is a card and Sort by is among the filters. Matches together: `groups.json`, from `together()` in `build_lists.py`. Without a role on Liquipedia, FACEIT gives "probably AWPer/Rifler". What it says about points following three players is Valve's rule in December 2026: check it when Valve changes the rules. **FACEIT duos** (`renderQueue()`, `#view=duos&size=faceit`): `queue_pairs()` in `fetch_faceit.py` counts them every night from the answers the form is read from, `PAIR_MIN` = 20 matches on the same side and `PAIR_ODDS` = 4 times as many as against each other. Only the sums are kept.
- Team pages, the map's team search and organizations: `openTeam()`, `buildOrgs()`; short names in `TALIAS` (keep in step with `SHORT` in the MCP).
- Supabase's library loads only for people who sign in; change `LIB` and `LIBHASH` together.
- No photos of players. Link pictures are static: `map/og.jpg`, drawn by `scripts/og/og.js` in the front page's style. Change it, and the `og:` texts, when the front page's headline changes.
- Team Builder's picture (`drawCard()`): 1080 × 1350 at twice the size, in the same style as Playerpool's pictures on X. Its flags are in `map/flags.png` (`scripts/og/flags.js`), loaded only when someone saves a picture.

## Accounts, workspaces and the AI connection

Read `supabase/README.md` first. Run `supabase/tests/run.py` and `page.js` after a change.

- Everyone who signs in (Discord, or a code by email) has a private workspace (`teams.personal_of`) and can create or join up to 10 shared ones. A workspace holds players (`tracked_players`), scout reports (`needs`, `need_players`), notes and verdicts (`player_notes`) and lineups (`lineups`). Roles: owner, member, reader. Write rules use `private.can_edit()`, not `is_member()`.
- Email: `signInWithOtp()` and `verifyOtp()`, a code and never a link (a link opens in another browser and loses the invite). No passwords: `private.no_password()`. Same address = same account.
- **News by email:** nothing is sent yet. Yes and no are rows in `news_consent` with the words shown (`NEWS_ASK` on the page = `set_news()`). Signing in is never a yes. Send only to `private.news_list()`.
- One workspace at a time: nothing from another one is shown, except that something is new, under Settings. Workspace settings are only under Your page → Settings.
- `only_me` notes are hidden from everyone else, owners included, and never in links or the CSV.
- Who a report suggests: `private.fits()` and `fitsNeed()` must agree. A new filter needs a column in `needs` and a line in both.
- News: `private.tick()` every 3 hours. `private.runs` says why nothing was told.
- A new table people write in must be added to `private.backup()` and `supabase/backup/restore.sql`. A copy goes to a second project every night; `backup-check.yml` fails when it's over two days old.
- Discord posts (`team_hooks`, `set_discord()`) are built but closed to everyone.
- **MCP** (`supabase/functions/mcp/`, deploy without JWT checks): read-only, only for accounts that turned it on (`private.ai_access`, `private.ai_is_on()`). It never gives FACEIT or Leetify figures. New data on the site needs a line in `full()` or `get_team`.
- **An app's token counts as the person**, so `public.check_request()` runs before every request and lets apps reach only `ai_on`, `ai_scouting`, `ai_notes` and `ai_lineups`. A new function for apps must be added there. Never remove it while Supabase's OAuth server is on.
- **Counting visits:** `COUNT()` in `index.html` → `count_visit()` → daily totals, shown on `numbers.html` to `private.admins` only. No id, IP address, search text or player, ever: see `supabase/README.md`. Tag links in posts with `?from=x-…`.
- Leetify function: deploy without JWT checks. Its keys are secrets in Supabase.

## Tests

`.github/workflows/test.yml` runs everything on pull requests and pushes: `scripts/test_*.py`, `supabase/tests/`. Add a test with a new rule. `contrast.js` measures every text, `flows.js` the ways through the site, `avail.js` that page and database agree.

## Rules

- Text on the site is gender-neutral: "the player", "they". In text about one player, "he" or "she" is fine when it's known, for example because the source says so.
- Never put an API key in a page or a commit. `LIQUIPEDIA_API_KEY` and `FACEIT_API_KEY` are repository secrets used only by the Actions; the server functions' keys are in Supabase.
- Fetch on a schedule and cache. Pages never call the Liquipedia or FACEIT API.
- Stay within the rate limits, and never work around them.
- The code is all rights reserved. Don't add an open-source licence, and check the licence of any code added from elsewhere.
- Credit Liquipedia (CC-BY-SA 3.0, with a link) wherever its data is shown. Data in `data/` is shared under the same licence. The footer is one line with the credit, About and Privacy; the rest is on `about.html`.
- Don't copy Liquipedia images or logos.
- Private notes, shortlists, plans and reviews don't go in this repo.
- When the site starts showing or storing something new about people, update `privacy.html`.
- Fees and rumours: every row needs a source link and a status. Never show a rumour or an insider's number as fact. Keep denials next to the claims they deny. Notes in our own words, never pasted article text. Remove a row when the player asks.

## Owner

Tim Fors Elington (GitHub: tim-at-cide, X: @tforselington).
