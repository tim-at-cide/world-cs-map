# World CS Map: data review and feature check

25 Nov 2026 · Tim. Copied from the project's Claude doc on 30 Nov 2026. Liquipedia API access has been granted since this was written; see [roadmap.md](roadmap.md) for the plan that follows from it.

## Summary

Today's data is solid for who played with whom, where players are from and how strong their teams are. It has no ages, roles, individual stats or contract dates. 28 of the 36 ideas can start with what we have, 7 need a free source, and contract end dates can only be tracked by hand.

- **Strongest data:** Valve's ranking data (official lineups and results, Oct 2024 to 1 Nov 2026), and nationality, which now has a source for 1,734 of 1,735 players.
- **Weakest data:** player status. "Benched" only means "no ranked match in 90+ days", so it mixes benched, inactive and retired players.
- **Biggest free unlock:** Liquipedia's data API, which gives roles, ages, real names, coaches and transfer dates. Access needs an approved application.
- **Second free unlock:** GRID Open Access, which gives free official match data with individual stats for selected tournaments.

## Current data sources

The map runs on one official source (Valve) plus our own nationality checks and status rules. That is enough for the map and the chemistry ideas, but not for scouting on age, role, form or contracts.

| Source | What it gives the map | Reliability | Weak spots |
| --- | --- | --- | --- |
| [Valve ranking data](https://github.com/ValveSoftware/counter-strike_regional_standings) | Lineups for 58,318 team-matches, with date, opponent, win/loss, LAN flag, team rank and points, and region. Covers Oct 2024 to 1 Nov 2026 | High. Official, and Valve invites teams from it | Players are nicknames, not IDs: a rename splits one player, and 68 shared nicknames were separated by hand. Only ranked matches. Monthly snapshots, latest 2 Nov 2026. No maps, player stats or coaches. No licence file |
| Nationality lookups | Country for 1,734 of 1,735 players: about 1,500 from Ensigame and Hotspawn pages, and 248 hand-checked against 16 other sites | High for tier 1 and 2, medium for tier 3 | 2 players rest on one source and 1 is still estimated. At least 8 earlier teammate-based guesses were wrong once checked. These are third-party pages whose terms don't cover commercial reuse |
| Status (on a team, free agent, benched) | Our own rule: a ranked match in the last 90 days means on a team; none in 90+ days means benched; Ensigame showing no team or mixes means free agent. 66 Swedish players were checked by hand | Medium | The 552 benched players include inactive and retired ones, plus teams that just haven't played a ranked match. Ensigame team text is a late-November snapshot. Split: 1,110 on a team, 70 free agents, 552 benched, 3 unclear |
| Pair scores and time together | Our own calculation from lineups: months together, separate stints, how recent | High, as far as the lineups go | Stand-ins count as teammates. History starts Oct 2024 |
| Women's-circuit filter | 79 identities removed by hand | Medium | Manual list that needs upkeep as rosters change |

## Free sources we can add

Liquipedia and GRID unlock the most, but both need an application in your name. PandaScore and BALLDONTLIE work the same day and also fix the nickname problem, because they give each player a stable ID (BALLDONTLIE includes the Steam ID).

| Source | What it adds | Access | Terms and caveats |
| --- | --- | --- | --- |
| [Liquipedia data API](https://liquipedia.net/api-terms-of-use) | Roles, real names, birth dates, full team history with join and leave dates, transfers, coaches and staff, active or retired | Apply. Approved requests get a plan with a rate limit; pricing is not published | Content is CC-BY-SA 3.0 and Liquipedia must be credited. Commercial use isn't addressed. Their general wiki API is for editing only, and pages can't be fetched automatically |
| [GRID Open Access](https://grid.gg/open-access/) | Official historical match data from selected CS2 tournaments: player stats, maps, rounds | Free sign-up for pre-revenue startups, independent developers and fans | Free only while the tool earns nothing, then a commercial licence. Selected tournaments, not all |
| [PandaScore free plan](https://pandascore.co/pricing) | Nationality (ISO code), real name, current team, active flag, each player's match list | Free account, 1,000 requests an hour | [Age and birthday need the paid plan](https://developers.pandascore.co/docs/about-players-age); role is empty for CS. Commercial use on the free plan isn't addressed |
| [BALLDONTLIE free tier](https://cs.balldontlie.io/) | Name, nickname, current team, age, birthday, Steam ID, active status | Free account, 5 requests a minute | Country needs the paid tier. [Commercial use allowed](https://www.balldontlie.io/terms), but the data is compiled from third-party sources |
| [FACEIT Data API](https://docs.faceit.com/docs/data-api/) | Public FACEIT data: level and Elo, league matches and stats from FACEIT-run matches | Free API key | [Demo downloads need a separate application](https://docs.faceit.com/getting-started/Guides/download-api) with about a 30-day wait, and may cost money. Commercial terms not found |
| [Wikidata](https://www.wikidata.org/wiki/Wikidata:Licensing) | Nationality, birth date and real name for well-known players | Free, no sign-up | CC0, so free for any use. Expect gaps below tier 1 |
| [GGScore API](https://github.com/ggscore-org) | Finished and upcoming CS2 matches | Free key | Results only. Terms still to check |
| [Esports Earnings API](https://www.esportsearnings.com/apidocs) | Prize money per player | Free key | Its terms page couldn't be read, so check before use |
| Demo parsers: [Awpy](https://awpy.readthedocs.io/en/latest/getting-started/license.html), demoparser2, demoinfocs | Our own stats from demo files: roles, opening duels, utility, maps | Free, MIT licence | Only as good as the demos we can get legally (GRID Open Access, or FACEIT after approval) |

## Contracts and availability (ideas 1 to 5)

Four of five can start now. Contract end dates have no source at all: CS has no public contract registry like [Riot's for League of Legends](https://www.sheepesports.com/es/articles/gcd-the-lol-esports-global-contract-database/en), and [only the top 15 to 20 teams use well-structured contracts](https://www.hotspawn.com/?p=80701).

| # | Idea | Verdict | Data we have | Missing, and free source |
| --- | --- | --- | --- | --- |
| 1 | Time on team | Ready now, better with free data | First and last ranked match per team, from Valve's lineups | Exact signing dates: Liquipedia join and leave dates |
| 2 | Contract end dates | Manual only | Nothing | Your own notes, plus end dates that orgs announce publicly |
| 3 | Finer availability statuses | Ready now, better with free data | Last ranked match, Ensigame team text, and lineups (stand-ins show as short spells in another team). Team names flag academies | Benched vs inactive vs retired: Liquipedia status, PandaScore and BALLDONTLIE active flags |
| 4 | Market feed | Ready now, better with free data | Lineup changes between Valve's monthly snapshots | Changes show up to a month late, and only once a team plays a ranked match. Dated transfers: Liquipedia. Current-team changes: PandaScore free plan, checked daily |
| 5 | Weekly refresh with alerts | Ready now, better with free data | A scheduled rebuild from Valve's data | Valve's snapshots are monthly, so weekly alerts need current-team data from PandaScore or Liquipedia |

## Player profiles (ideas 6 to 11)

Three of six can start now. The scouting card, stats and map pools need free sources, and free stats will only cover some tournaments.

| # | Idea | Verdict | Data we have | Missing, and free source |
| --- | --- | --- | --- | --- |
| 6 | Scouting card basics | Needs free data | Nationality, teams, regions played and team rank, from Oct 2024 | Role, birth date and real name: Liquipedia. Age: BALLDONTLIE free tier or Wikidata. Real name: PandaScore free plan. Prize money: Esports Earnings API. Languages: estimated (idea 15) |
| 7 | Performance | Rough version built (3 Dec 2026); player stats still need free data | Result of every ranked match the player played, LAN or online, and the opponent | Player stats such as rating, ADR and opening duels: GRID Open Access for selected tournaments, FACEIT Data API for FACEIT-run leagues. Full coverage needs a paid feed. Rough version now: team win rate with the player in the lineup |
| 8 | Map pool | Needs free data | Nothing. Valve's data has no maps | GRID Open Access (selected tournaments), FACEIT match stats for FACEIT-run matches |
| 9 | Strength of opposition | Built (3 Dec 2026) | Opponent and result for every ranked match, plus each opponent's monthly rank | Team level only, for example results with the player against top-30 teams. Individual numbers need idea 7's stats |
| 10 | Career curve | Built as team rank before and after each spell (3 Dec 2026) | Team rank in every monthly snapshot since Oct 2024 | Career before that: Liquipedia team history |
| 11 | Source and date on every field | Ready now | Source per nationality in our logs, Valve snapshot dates | Nothing missing; it only needs adding to the page |

## Team building and compatibility (ideas 12 to 18)

Five of seven can start now, so this group gets the most from data we already have. The region check can use Valve's rule: [a roster's region is the majority citizenship of its players](https://www.dust2.us/news/62526/valve-gets-rid-of-the-infamous-stewie2k-loophole-that-wildcard-used-for-the-austin-major), and [a tie goes to the stronger region](https://esportsinsider.com/2025/06/cs2-vrs-update-region-representation-change).

| # | Idea | Verdict | Data we have | Missing, and free source |
| --- | --- | --- | --- | --- |
| 12 | Roster builder | Ready now, better with free data | Pair scores, nationality, team ranks, Valve's region rule | Roles, to warn about a missing in-game leader or AWPer: Liquipedia. Ages: BALLDONTLIE or Liquipedia |
| 13 | Core finder | Ready now | Pair scores and current status | Nothing, though it improves as status gets more reliable (idea 3) |
| 14 | Players like X | Needs free data | Nationality, team level, past teams | Role: Liquipedia. Playstyle stats: GRID Open Access. Without them, "similar" can only mean similar team level and country |
| 15 | Language fit | Ready now, as an estimate | Nationality, plus any mixed-nationality teams the player has been on (a hint of English communication) | No source lists languages, so mark it as estimated |
| 16 | Fit score against your lineup | Ready now, better with free data | Pair scores, nationality, region | Role gaps: Liquipedia |
| 17 | Side-by-side comparison | Ready now | Everything on today's player panel | Gets richer with ideas 6 and 7 |
| 18 | Coaches layer | Needs free data | Nothing. Valve's lineups list players only | Coaches and staff, with dates: Liquipedia |

## General manager workflow (ideas 19 to 23)

Four of five can start now, because they need features more than data. Notes and shortlists should live on a private page, separate from any map you share.

| # | Idea | Verdict | Data we have | Missing, and free source |
| --- | --- | --- | --- | --- |
| 19 | Private shortlists with notes | Ready now | No outside data needed; the published page can store your notes | Nothing |
| 20 | Target board by role | Needs free data | The board itself needs nothing | Roles: Liquipedia. Until then, you tag roles by hand |
| 21 | Export to CSV or PDF | Ready now | Every field on the map | Nothing |
| 22 | Shareable links | Ready now | Every field on the map | Nothing |
| 23 | Per-player alerts | Ready now, better with free data | Monthly changes from Valve's data | Same as idea 5: faster alerts need PandaScore or Liquipedia |

## Map and exploration (ideas 24 to 28)

Four of five can start now. The talent radar needs ages and data from players below the top 150.

| # | Idea | Verdict | Data we have | Missing, and free source |
| --- | --- | --- | --- | --- |
| 24 | Different groupings | Ready now | Nationality, current team, the region each team plays in; language as an estimate | Nothing |
| 25 | Time slider | Ready now | Dated lineups since Oct 2024 | Earlier years: Liquipedia team history |
| 26 | Colour dots by status, role, age or form | Ready now, better with free data | Status, and form from recent team results | Role and age: Liquipedia, BALLDONTLIE |
| 27 | Team view | Ready now, better with free data | Lineup history, monthly rank and points, region | "Likely to leave" needs transfer news and benchings: Liquipedia |
| 28 | Talent radar | Needs free data | Players moving to higher-ranked teams over time | Age: BALLDONTLIE or Liquipedia. Players below the top 150, by FACEIT level, Elo and league: FACEIT Data API |

## Small fixes (ideas 29 to 36)

All eight are ready now. They need page work only, no new data.

| # | Idea | Why no new data is needed |
| --- | --- | --- |
| 29 | Taller layout on phones | Layout change only |
| 30 | Search showing flag and team | Both are already in the data |
| 31 | Reset-view and zoom buttons | Page change only |
| 32 | Legend for flag colours and line thickness | Page change only |
| 33 | More names as you zoom, a country's lines lit on hover | Page change only |
| 34 | Sortable table of all players | Every column is already in the data |
| 35 | "Last updated" date and changelog | Valve's snapshot date (2 Nov 2026) is in the data |
| 36 | Filter lines by how recently the pair played together | Each line already stores when the pair last played together |

## Suggested order

Start building with today's data while the free applications are processed.

1. **Now, with today's data:** core finder (13), a light roster builder (12), finer statuses (3), time on team (1), private shortlists (19), shareable links (22) and the small fixes (29 to 36).
2. **In parallel:** apply for Liquipedia's data API (done, access granted) and GRID Open Access, and get a FACEIT API key.
3. **Next:** open free PandaScore and BALLDONTLIE accounts. They bring stable player IDs, ages, real names, active flags and daily current-team checks. That covers part of 6, 26 and 28, and makes 4, 5 and 23 faster.
4. **With Liquipedia:** add roles, coaches and transfer dates, which complete 6, 14, 16, 18, 20 and 27.
5. **When GRID approves:** add player stats and maps for covered tournaments, which unlocks 7 and 8 and improves 14.
