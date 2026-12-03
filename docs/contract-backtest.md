# Does the contract estimate work?

Written by `scripts/contract_backtest.py` from the Liquipedia data of 30 Nov 2026. Rerun it after changing `scripts/contract_model.py`.

## How it's tested

Pretend it's an earlier date, eight times: every 1 January and 1 July from 2022 to 2025. Each time, the estimate learns only from roster history up to that day. It then gives every player on a pro team a chance of leaving within 6 and 12 months: 7,723 predictions in all, 5,589 of them for players who are on the map today. A pro team is any team a map player has played for; stand-ins and trials are left out. Then we look at who really left.

## The short answer

- **Who is more likely to leave?** Take one player who left within 12 months and one who stayed. The new estimate gives the leaver the higher chance 70% of the time. The earlier estimate managed 62%, and a coin toss gets 50%. For players on the map today: 69%, against 63% before.
- **Are the percentages honest?** Mostly, yes. When the new estimate says 60%, about 60% of those players really leave (table below). The earlier curves gave players they expected to stay almost no chance of leaving, and 37% of those players left anyway.
- **Yes or no within 12 months** (50%+ counts as yes): right 73% of the time; the earlier estimate was right 71%. Within 6 months: 63%, against 55%.
- **Base rate:** 71% of players on pro teams left within 12 months and 49% within 6, so moving is normal. The chance is most useful for comparing players, not as a yes or no.

## Every version, side by side

- Brier score: the average squared miss of the % (lower is better).
- Skill: how much better than giving everyone the same %.
- Ranking: how often a player who left got a higher % than one who stayed (50% = coin toss).

| Version | 6 mo Brier | 6 mo skill | 6 mo ranking | 12 mo Brier | 12 mo skill | 12 mo ranking | 12 mo yes/no right |
|---|---|---|---|---|---|---|---|
| Earlier estimate (Kaplan-Meier curves) | 0.241 | +4% | 60% | 0.203 | +2% | 62% | 71% |
| Month by month, multiplied out | 0.226 | +10% | 68% | 0.192 | +7% | 69% | 72% |
| Direct: time on the team, benched, loan | 0.235 | +6% | 63% | 0.192 | +7% | 65% | 73% |
| + time of year | 0.234 | +6% | 63% | 0.192 | +7% | 65% | 73% |
| + team level | 0.228 | +9% | 66% | 0.186 | +10% | 68% | 73% |
| + region | 0.225 | +10% | 68% | 0.185 | +10% | 69% | 74% |
| + player's own history | 0.224 | +10% | 68% | 0.184 | +11% | 69% | 74% |
| **+ teammates who left lately (the map's version)** | 0.224 | +10% | 68% | 0.184 | +11% | 70% | 73% |
| + other warning signs | 0.224 | +10% | 68% | 0.185 | +11% | 70% | 73% |
| Map's version without season | 0.224 | +10% | 68% | 0.184 | +11% | 70% | 73% |
| Map's version without level | 0.228 | +9% | 66% | 0.189 | +9% | 68% | 73% |
| Map's version without region | 0.226 | +9% | 67% | 0.185 | +10% | 69% | 74% |
| Map's version without history | 0.225 | +10% | 68% | 0.185 | +11% | 69% | 73% |
| Map's version without left | 0.224 | +10% | 68% | 0.184 | +11% | 69% | 74% |

- "Month by month, multiplied out" uses the same signals, but chains monthly chances together. It assumes no more teammates will leave in the months ahead. That makes it too sure that quiet teams stay together, so the map learns the 6- and 12-month chances directly instead. The month-by-month version only sets the timing: the months by which it's 25/50/75% likely a player has left.
- "Without X" rows drop one group from the map's version. If a row is worse than the map's version, that group helps.
- Teammates leaving changes the odds for the players it applies to (×1.2 to ×1.6, below) but barely moves the overall score. It stays because it's a real sign a scout can see and check. The other warning signs had no effect at all, so they're left out.

## Are the percentages honest? (12 months)

| Chance given | New estimate: players | said | really left | Earlier estimate: players | said | really left |
|---|---|---|---|---|---|---|
| 0%–20% | 110 | 16% | 16% | 322 | 2% | 37% |
| 20%–35% | 290 | 29% | 36% | 173 | 29% | 44% |
| 35%–50% | 594 | 43% | 48% | 327 | 45% | 59% |
| 50%–65% | 1,141 | 59% | 62% | 1,256 | 59% | 66% |
| 65%–80% | 2,962 | 74% | 72% | 5,091 | 69% | 74% |
| 80%–100% | 2,626 | 88% | 85% | 554 | 97% | 93% |

## Each test date

| Pretend date | Players on pro teams | Left within 6 months | Within 12 |
|---|---|---|---|
| Jan 2022 | 929 | 52% | 75% |
| Jul 2022 | 1,067 | 53% | 74% |
| Jan 2023 | 947 | 51% | 76% |
| Jul 2023 | 908 | 53% | 74% |
| Jan 2024 | 987 | 50% | 67% |
| Jul 2024 | 991 | 43% | 68% |
| Jan 2025 | 914 | 47% | 66% |
| Jul 2025 | 980 | 44% | 67% |

## What the 12-month estimate learned

These come from 96,587 player-months on pro teams since 2019, every month whose next 12 months are over. Each number multiplies the odds of leaving within 12 months, compared with an otherwise similar player. Above 1 means more likely to leave; below 1 means more likely to stay.

- **Month (vs January):** Feb ×1.06, Mar ×1.08, Apr ×1.07, May ×1.06, Jun ×1.04, Jul ×1.00, Aug ×1.05, Sep ×1.04, Oct ×1.02, Nov ×0.98, Dec ×0.96.
- **Team level: prize money its players won last year (vs $10k–50k):** no prize money recorded ×1.11, under $10k ×1.38, $50k–200k ×0.69, $200k–1M ×0.35, $1M or more ×0.23.
- **Region (vs Europe):** Asia ×0.73, CIS ×0.66, Middle East and Africa ×0.98, North America ×1.56, Oceania ×1.02, South America ×0.71, unknown ×1.12.
- **Player's earlier stints (vs averaging 9–18 months):** no earlier stints ×1.26, averaged under 9 months ×1.26, averaged 18+ months ×0.83.
- **Teammates who left in the last 6 months (vs none):** 1 ×1.20, 2 ×1.24, 3 or more ×1.62.
- **Other warning signs: tested, but not used on the map:** the team signed 1 player in the last 3 months ×0.97, signed 2 or more ×1.10, 6 or more active players ×1.07, 4 or fewer active players ×0.90, a new teammate (last 6 months) has the same role, AWP or IGL ×1.02, the team's prize money fell by more than half from the year before ×0.93.
- **Time on the team** and **benched** matter most: benched players are far more likely to leave (×10 against a player 6–8 months into an active stint). A loan: ×0.54.

## Limits

- Real contract dates aren't public. "Leaving" means the player's Liquipedia roster stint ended: released, transferred, or the team broke up. Being benched isn't leaving.
- Team level is prize money, not Valve's ranking. Valve's ranking only exists as it stands now, so the estimate can't learn from its history. The same goes for "the team keeps losing": the closest stand-in is the team's prize money halving from one year to the next, and that didn't predict moves.
- Player roles come from today's Liquipedia profiles, not the roles players had back then. That may be why a same-role signing didn't show up as a warning sign.
- Pro teams are the teams map players have played for, chosen with today's knowledge.
- The time of year barely changes the 6- and 12-month chances, but it does shape *when*: moves bunch up in December–January and around July.
