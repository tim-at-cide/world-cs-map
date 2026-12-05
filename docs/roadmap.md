# Roadmap: Liquipedia data

Written 30 Nov 2026, after Liquipedia API (LiquipediaDB, v3) access was granted. Builds on [data-review.md](data-review.md).

## Ground rules

- **The API key never goes in a page.** Pages are public code. The key lives in the `LIQUIPEDIA_API_KEY` repository secret, and only the GitHub Action uses it. Liquipedia's terms also say not to share the key with third parties.
- **Fetch on a schedule, never live.** The Action saves results to `data/`, and the maps read those files. This follows Liquipedia's rule to cache and re-use results for as long as possible.
- **Stay within the plan's rate limit.** The limit is shown in the LiquipediaDB dashboard (no public number). Set `REQUEST_DELAY` and `MAX_REQUESTS` in the workflow to match it.
- **Credit Liquipedia on every page that uses its data:** "Data from Liquipedia, CC-BY-SA 3.0" with a link.
- **Don't copy Liquipedia images or logos.** Many are under separate licences that may not be compatible with CC-BY-SA.

## Setup

1. Check the rate limit in the LiquipediaDB dashboard.
2. Create the repo (done: `tim-at-cide/world-cs-map`, public).
3. Add the `LIQUIPEDIA_API_KEY` repository secret: Settings → Secrets and variables → Actions → New repository secret.
4. Push the fetch script and workflow (done).
5. Test run: Actions → Fetch Liquipedia data → Run workflow → `sample`. Saves 5 rows per table to `data/sample/` and logs the field names.
6. Adjust the script to the real fields and set the request settings to the rate limit, then run `full`. With a low limit this takes several runs; each picks up where the last stopped.
7. Turn on the weekly schedule in the workflow once a full pull has worked.

## Tables to pull (Counter-Strike wiki)

| Table | Key fields | What it fixes or adds |
| --- | --- | --- |
| `player` | birth date, nationality (up to three), region, status, earnings, current team | Age and earnings on the scouting card. Second nationalities for Valve's region rule (majority citizenship). Replaces the Ensigame and Hotspawn nationality lookups |
| `squadplayer` | join, leave and inactive dates, role, position, type (player or staff), status | Pair scores going back years before Oct 2024. Benched vs inactive vs retired, fixing the weakest data. Exact time on team, roles and coaches |
| `transfer` | player, from and to teams, roles, date | A market feed that's no longer a month late |

## Decisions (30 Nov 2026)

- One map only: the full world map, with Liquipedia as the source and Valve data and earlier lookups filling gaps.
- Players: the Valve pro pool plus active free agents (Liquipedia-active, no team, left a pro-pool team in the last 12 months).
- Links: shared Liquipedia roster time over whole careers.
- The API returns at most 1000 rows per call.

## Build order

1. **Player IDs.** Match each Valve nickname to a Liquipedia page name and use that as the player ID. Fixes renames splitting one player into two and replaces the 68 shared nicknames separated by hand. Expect a few tier-3 players to need checking by hand.
2. **Nationality swap and real statuses.**
3. **Pair scores from full roster history.** The biggest upgrade to the core chemistry feature.
4. **Scouting card:** age, role, earnings.
5. **Roles in the roster builder** (warn when there's no in-game leader or AWPer), target board by role, coaches layer.
6. **Go live:** GitHub Pages for a public link, then post a usable version on X.

## FACEIT, contracts and the talent radar (1 Dec 2026)

- **FACEIT accounts.** Liquipedia profiles link a FACEIT account for 1,411 of the 1,724 map players. The rest are looked up by Steam ID, then by an exact nickname in the same country (flagged as weaker). `data/build/faceit_review.csv` lists map players without a link and the nickname matches.
- **Talent radar.** Young players from Liquipedia plus the top of FACEIT's rankings per region (EU 2,000, NA/SA 600, SEA 400, OCE 200) and per country (100). Accounts with no Liquipedia match show as "not on Liquipedia". Elo is saved each run so the radar can show who is rising over 30 days.
- **Contracts.** Team since, loans, benchings and announcement links from Liquipedia's rosters and transfers, plus an estimated end from how long similar stints lasted. Real end dates aren't public; a "reported end" field with a source link is the next step.
- **Contracts, improved (3 Dec 2026).** The estimated end month is replaced by the chance of leaving within 6 and 12 months (`scripts/contract_model.py`). It's learned from all stints on pro teams since 2019, using time on the team or benched, time of year, team level (prize money the year before), region, the player's earlier stints and teammates who left lately. A backtest (`scripts/contract_backtest.py`, `docs/contract-backtest.md`) pretends it's each half year from 2022 to 2025 and scores the estimate against who really left. The ranking improves from 62% to 70% and the percentages are honest. Some signs didn't help and were left out: new signings, 6+ active players, a same-role newcomer, and the team's prize money halving. Reported contract ends now live in `data/contracts/reported.csv`, shown with their source; it starts with ZywOo and apEX (Vitality, end of 2028).
- **Next for contracts:** add reported ends as they're announced; try Valve rank history if it can be rebuilt from Valve's published standings (then "the team keeps losing" could be tested properly); look at whether HLTV-style role data would make the same-role sign work.
- **Next:** run the FACEIT `sample` once to confirm field names, then `full` about weekly; decide whether women's-circuit players belong on the radar; let radar players outside the pool into the team builder.

## Profiles, Market and shortlist (3 Dec 2026)

Built after a review of the site from a scout's point of view:

- **Player profile** with its own link: availability first, then role, age, current and best team rank, Valve region, career timeline and the team's Valve rank by month, FACEIT, and who to ask about the player (coaches, former teammates).
- **Market**: free agents, benched players, reported contract ends, players likely to move, and Liquipedia's transfers of the last four months; a weekly post for X.
- **Shortlist, notes and compare**, saved in the browser only; talent-radar players can be starred too.
- **Team builder**: familiarity instead of chemistry (a three-year core scores about 90), Valve's VRS region rule with a warning when a pick changes it, "Available only" suggestions.
- The pages show the **chance of leaving within 6 and 12 months** from the backtested contract model (above), with warning signs and reported contract ends; HooXi (Astralis, end of 2026) added to the reported ends.
- **FACEIT**: privacy page, removal route, attribution and a no-affiliation line. Still open: FACEIT's written OK before promoting the radar or turning on the weekly run.

Valve rank history now exists: `data/complement/valve_standings.json.gz` has every monthly Valve table since 2024, matched to players in `map/careers.json`, so "the team keeps losing" can now be tested in the contract model. Next: individual performance numbers for pros (GRID Open Access, or team results with and without a player from Valve's match data), a profile picture card to share, and putting the site in front of a few tier-2 GMs and coaches.

## Transfer fees and rumours (5 Dec 2026)

Fees aren't in Liquipedia's data and are rarely official in CS, and the numbers often disagree (kyousuke: an insider said $2M, Falcons' chairman said it wasn't close, Spirit later said around €2M). So every number is a claim with a source and a status, never a fact on its own.

- **Data, kept by hand** in `data/transfers/`: `fees.csv` (one row per claim: official, reported, rumour or denied; who said it, outlet, link, when), `rumours.csv` (moves talked about: rumour, reported, agreed, denied or dead; an asking price or offer if one was mentioned), `outlets.csv` (trust tier per outlet) and `usd_per_eur.csv` (ECB monthly rates).
- **Euros.** Amounts are shown in euros (Tim, 5 Dec 2026). Dollar figures are converted at the ECB rate of the month of the move and marked ≈, with the original amount next to them.
- **Build**: `scripts/build_fees.py`, called from `build_profiles.py`. Fees are matched to Liquipedia's transfers (player, teams, within 45 days; the arrival when Liquipedia splits a move in two). The page shows the most trusted claim (official, then reported, then rumour; tier, then newest) and lists the rest, denials included. Rumours close by themselves when Liquipedia records the move ("happened", or "went elsewhere"); open ones older than 60 days become "stale". Rows without a link are dropped and printed.
- **On the site**: a fee badge on moves in the Market's transfer feed, a Rumours list (open by default, closed ones on request) and a Reported fees list in the Market; rumours in the profile's availability card; fees on the career timeline and a "Transfer fees" list with every claim on the profile. The weekly post can add open rumours (off by default, marked "Rumour:"); fees go on post lines only when they're more than one insider's word.
- **Seeded** with 17 claims on 10 deals (kyousuke, m0NESY, NiKo twice, sh1ro, stavn and jabbi, tN1R twice, the SAW trio, FL4MUS) and 8 rumours (OG releasing its players, karrigan to Falcons' bench, two dead FL4MUS deals with Virtus.pro's asking prices).

Next: a daily GitHub Action that reads a few outlets' RSS feeds for fee and buyout words plus map players' names and opens one GitHub issue per hit (headline and link only) to review; team spending totals; a "linked with another team" rumour as a signal in the contract model, only if the backtest shows it helps.

## Estimated market value (5 Dec 2026)

Tim: show a value on every profile from day one, as a price range; it's fine that it's uncertain, it should get better over time.

- **What it is**: the estimated fee to sign a player today, in euros, as a range. Free agents cost no fee (the profile says what they'd be worth under contract).
- **How**: `scripts/market_value.py`. A level (expected prize money over the next 12 months, learned from Liquipedia player-years since 2016 and checked on 2024–2025) times a factor fitted on the reported fees, with the range from leave-one-out errors. Benched players and players with a reported contract end go for less. Details and the check: `docs/market-value-backtest.md`.
- **Fees backfilled** to 33 claims on 21 deals (HEROIC trio to Falcons, electroNic, jambo, m0NESY to G2, ropz on a free, the SAW denial and others), 19 usable fee points.
- **On the site**: profile, Players column and filter, Market column and "Lowest fee first", shortlist compare, team builder total.

Next, in order of what helps most: more fees (small tier-2 deals and free transfers, which the model has almost none of); individual performance (GRID, or team results with and without the player) so a strong player on a weak team isn't undervalued; Valve rank and results as level inputs once there are enough years; contract ends; then let B and an age discount be fitted once there are fees across tiers.
