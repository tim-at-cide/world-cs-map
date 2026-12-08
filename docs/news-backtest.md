# Does transfer news make the leave chance better?

Written by `scripts/news_backtest.py` from the Liquipedia data of 7 Dec 2026. Rerun it when `data/transfers/news_history.csv` or `rumours.csv` grows.

## How it's tested

Past news: 165 HLTV stories from Jan 2023 to May 2026 about players who were on a pro team that day (`news_history.csv`: "Sources:", "Media:" and team statements about a coming move; announcements of moves already made are left out), plus 0 medium- or high-certainty rumours from `rumours.csv` old enough to know how they ended. For each story: what the contract estimate would have said that day (learning only from roster history up to then), and whether the player's Liquipedia stint on that team really ended within 6 and 12 months. A loan counts as staying.

## What happened

| News | Stories | Estimate said (6 mo) | Really left within 6 mo | Estimate said (12 mo) | Left within 12 mo |
|---|---|---|---|---|---|
| Linked with or set to join another team | 98 | 48% | 96% | 68% | 99% |
| Set to leave or to be benched | 35 | 29% | 80% | 49% | 91% |
| Transfer-listed / open to offers | 32 | 31% | 72% | 56% | 100% |

Of the moves that happened within 6 months, 74% came within 30 days of the story.

## Held-out test

Each year's stories are scored with shifts learned from the other years only.

| | Stories | Brier, estimate alone | Brier, with the news | Log loss, alone | Log loss, with the news | Ranking, alone | Ranking, with the news |
|---|---|---|---|---|---|---|---|
| 6 months | 165 | 0.369 | 0.110 | 1.005 | 0.382 | 67% | 71% |
| 12 months | 159 | 0.206 | 0.033 | 0.579 | 0.142 | 73% | 77% |

Brier and log loss: lower is better. Ranking: how often a player who left got a higher chance than one who stayed.

## What the map uses

While a rumour is open (until Liquipedia records the move, the player goes elsewhere, or 60 days pass), his chance becomes the estimate's own chance with a shift added in log-odds. Several rumours about one player: the strongest one counts.

| News | Certainty high or medium: 20% becomes | Low certainty: 20% becomes | Low certainty, how |
|---|---|---|---|
| Linked with or set to join another team | 87% (6 mo), 91% from 35% (12 mo) | 56% (6 mo) | 0.5 × the tested shift (0 played out so far, 15 needed) |
| Set to leave or to be benched | 72% (6 mo), 81% from 35% (12 mo) | 44% (6 mo) | 0.5 × the tested shift (0 played out so far, 15 needed) |
| Transfer-listed / open to offers | 60% (6 mo), 86% from 35% (12 mo) | 38% (6 mo) | 0.5 × the tested shift (0 played out so far, 15 needed) |

## Limits

- The tested news is HLTV's: stories from an outlet with its own sources, which also picks which insider claims to pass on. Raw insider posts (Telegram, X, streams) aren't in the test; low-certainty rumours get half the shift until enough of them have played out in `rumours.csv` to learn their own.
- July 2024 and July–August 2025 are missing, and parts of some months were read from a summary of the archive page.
- Reported contract ends aren't used here: too few to test.
- Skipped: 2 kind stay (not used).
