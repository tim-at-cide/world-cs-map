# Market value: how it's estimated and how well it does

Written by `scripts/market_value.py` on 2026-11-30 (Liquipedia data of that day). The value is what it would cost to sign a player today, in euros, shown as a range. It's an estimate: fees in Counter-Strike are rarely confirmed and only a few are reported.

## 1. Level: expected prize money over the next 12 months

A Poisson regression on dollars (so it predicts the mean, keeping the gap between stars and tier-2 players), learned from 15,393 Liquipedia player-years (2016–2023) and scored on 4,371 player-years in 2024–2025 it hadn't seen. Inputs known on the day: prize money in the last 12 months and the 12 before (from yearly totals, spread evenly over the year), the team's level (its players' prize money in the last 12 months), on a team or not, benched, age group, AWPer, IGL.

| Check on 2024–2025 | Result |
| --- | --- |
| Rank agreement with real prize money (Spearman) | 0.73 |
| Same, using last year's prize money alone | 0.68 |
| Total predicted / total real | $44.1M / $45.1M |
| The 100 players it expected to win most: predicted / real | $13.1M / $16.5M |
| Typical miss for players who won $1,000+ | ×2.1 |

Weights (log scale per unit of each input; positive = more prize money): le1 +0.60, le2 +0.01, lteam +0.07, bench -0.49, a_u20 +0.50, a_20 +0.25, a_26 -0.08, a_29 -0.16, a_32 -0.04, a_x -0.82, awp +0.01, igl +0.17.

## 2. From level to a fee

Fitted on 19 points from `data/transfers/fees.csv`: one per player and move, using the most trusted claim (a range's middle; a shared fee split evenly), weighted official 1, reported 0.7, rumour 0.4 (and less for shared fees). Each fee is predicted from all the others (leave-one-out):

| Model | Typical miss (weighted median) |
| --- | --- |
| fee ∝ level (B = 1) (used) | ×1.62 |
| fee ∝ level, less after 25 (used if not worse) | ×1.72 |
| B fitted, pulled toward 1 | ×1.58 |
| B fitted freely | ×1.58 |

Used: fee = 18.5 × level^1.00 (euros; level in dollars of prize money). The range is ×0.45 to ×2.24 of the estimate; 70% of the fees fall inside it when each is predicted from the others.

| Move | Reported | Per player | Level at the move | Predicted from the others | Inside the range |
| --- | --- | --- | --- | --- | --- |
| NiKo, FaZe Clan → G2 Esports (2020-10) | $750k–1M (rumour) | €735k | $60,159 | €1.1M | yes |
| m0NESY, Natus Vincere Junior → G2 Esports (2022-01) | $600k (rumour) | €530k | $12,677 | €225k | no |
| stavn, Heroic → Astralis (2023-11) | $1.5–2M (reported, for 2) | €801k | $73,448 | €1.4M | yes |
| jabbi, Heroic → Astralis (2023-11) | $1.5–2M (reported, for 2) | €801k | $69,290 | €1.3M | yes |
| sh1ro, Cloud9 → Team Spirit (2023-12) | $1.75M (reported) | €1.6M | $40,702 | €703k | no |
| electroNic, Cloud9 → Virtus.pro (2024-04) | $1–1.5M (official) | €1.1M | $63,950 | €1.2M | yes |
| FL4MUS, GamerLegion → Virtus.pro (2024-12) | $1M (rumour) | €954k | $53,301 | €986k | yes |
| NiKo, G2 Esports → Team Falcons (2025-01) | $1–1.2M (reported) | €1.1M | $154,338 | €3.1M | no |
| TeSeS, HEROIC → Team Falcons (2025-01) | $6M+ (rumour, for 3) | €2.4M | $69,707 | €1.3M | yes |
| degster, HEROIC → Team Falcons (2025-01) | $6M+ (rumour, for 3) | €2.4M | $59,935 | €1.1M | yes |
| kyxsan, HEROIC → Team Falcons (2025-01) | $6M+ (rumour, for 3) | €2.4M | $79,700 | €1.5M | yes |
| tN1R, GUN5 Esports → HEROIC (2025-01) | $300k (rumour) | €290k | $26,017 | €493k | yes |
| jambo, Passion UA → Fnatic (2025-03) | $600k (rumour) | €555k | $34,094 | €634k | yes |
| m0NESY, G2 Esports → Team Falcons (2025-04) | $2–2.5M (rumour) | €2M | $262,357 | €5.1M | no |
| kyousuke, Team Spirit Academy → Team Falcons (2025-06) | €2M (official) | €2M | $85,702 | €1.5M | yes |
| tN1R, HEROIC → Team Spirit (2025-09) | $1.5M (rumour) | €1.3M | $21,783 | €380k | no |
| MUTiRiS, SAW → BC.Game Esports (2026-01) | $2.5M (rumour, for 3) | €710k | $46,718 | €868k | yes |
| krazy, SAW → BC.Game Esports (2026-01) | $2.5M (rumour, for 3) | €710k | $38,440 | €710k | yes |
| aragornN, SAW → BC.Game Esports (2026-01) | $2.5M (rumour, for 3) | €710k | $29,762 | €546k | yes |

## 3. Today

Free agents cost no fee; the page shows what they'd be worth under contract. Benched players: ×0.7. A reported contract end lowers the fee (0.3 + 0.7 × months left / 24, at most 1); an unknown end counts as a typical contract. Staff, retired and unknown-status players get no value.

Top 25 today (signed and benched players):

| Player | Team | Estimate | Range |
| --- | --- | --- | --- |
| donk | Team Spirit | €2.1M | €956k–€4.7M |
| apEX | Team Vitality | €1.8M | €825k–€4.1M |
| flameZ | Team Vitality | €1.6M | €734k–€3.6M |
| ZywOo | Team Vitality | €1.6M | €705k–€3.5M |
| ropz | Team Vitality | €1.5M | €685k–€3.4M |
| mezii | Team Vitality | €1.5M | €680k–€3.4M |
| kyousuke | Team Falcons | €1.5M | €678k–€3.4M |
| zont1x | Team Spirit | €1.4M | €638k–€3.2M |
| molodoy | FURIA | €1.3M | €600k–€3M |
| xertioN | MOUZ | €1.3M | €586k–€2.9M |
| PR | MOUZ | €1.3M | €581k–€2.9M |
| magixx | Team Spirit | €1.3M | €576k–€2.9M |
| xelex | MOUZ | €1.2M | €563k–€2.8M |
| zweih | PARIVISION | €1.2M | €547k–€2.7M |
| m0NESY | Team Falcons | €1.2M | €542k–€2.7M |
| FalleN | FURIA | €1.2M | €530k–€2.6M |
| sh1ro | Team Spirit | €1.2M | €526k–€2.6M |
| dziugss | FUT Esports | €1.2M | €526k–€2.6M |
| dem0n | FUT Esports | €1.2M | €524k–€2.6M |
| makazze | Natus Vincere | €1.1M | €490k–€2.4M |
| tN1R | Team Spirit | €1.1M | €477k–€2.4M |
| Krabeni | FUT Esports | €965k | €437k–€2.2M |
| KSCERATO | FURIA | €962k | €436k–€2.2M |
| yuurih | FURIA | €962k | €436k–€2.2M |
| YEKINDAR | FURIA | €961k | €435k–€2.2M |

## Known weak spots

- Few fees, nearly all top-tier deals: lower-tier values are an extrapolation and probably too high. Every fee added to `data/transfers/fees.csv` improves it, small ones and free transfers most.
- Prize money follows the team, so a strong player on a weak team is undervalued. Individual stats would help.
- Contract ends are mostly unknown; asking prices, buyout clauses and salaries aren't used.
- Ages and roles are today's Liquipedia values. Prize money is only known per year, so "the last 12 months" spreads each year's total evenly; for past moves that lets a little of the prize money won after the move in.
