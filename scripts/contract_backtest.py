#!/usr/bin/env python3
"""Check the contract estimate against what really happened.

Pretend it is an earlier date (every half year from Jan 2022 to Jul 2025): learn
only from roster history up to that day, give every player on a pro team a chance
of leaving within 6 and 12 months, then look at who actually left. The earlier
estimate (Kaplan-Meier curves) and the model with more and more of its signals
switched on are all scored the same way.

Writes docs/contract-backtest.md. Run from the repo root:
    python scripts/contract_backtest.py
Uses only the committed Liquipedia data, so it can run anywhere.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_map as B                                    # noqa: E402
from build_extras import womens_circuit                  # noqa: E402
import contract_model as CM                              # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CUTOFFS = [date(y, m, 1) for y in (2022, 2023, 2024, 2025) for m in (1, 7)]

# (name, how, feature groups). how: km = the earlier estimate; month = month-by-month
# chances multiplied out; direct = chance of leaving within 6 / 12 months learned directly
VARIANTS = [
    ("Earlier estimate (Kaplan-Meier curves)", "km", None),
    ("Month by month, multiplied out", "month", CM.USED),
    ("Direct: time on the team, benched, loan", "direct", []),
    ("+ time of year", "direct", ["season"]),
    ("+ team level", "direct", ["season", "level"]),
    ("+ region", "direct", ["season", "level", "region"]),
    ("+ player's own history", "direct", ["season", "level", "region", "history"]),
    ("+ teammates who left lately (the map's version)", "direct", CM.USED),
    ("+ other warning signs", "direct", CM.ALL_GROUPS),
]
DROP_ONE = [(f"Map's version without {g}", "direct", [x for x in CM.USED if x != g]) for g in CM.USED]
MAP = "+ teammates who left lately (the map's version)"


def auc(p, y):
    p, y = np.asarray(p), np.asarray(y)
    order = np.argsort(p)
    ranks = np.empty(len(p))
    # average ranks for ties
    sp = p[order]
    i = 0
    while i < len(sp):
        j = i
        while j + 1 < len(sp) and sp[j + 1] == sp[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    pos = y.sum()
    neg = len(y) - pos
    return (ranks[y == 1].sum() - pos * (pos + 1) / 2) / (pos * neg)


def score(p, y):
    p, y = np.asarray(p), np.asarray(y)
    flag = p >= 0.5
    return {
        "brier": float(np.mean((p - y) ** 2)),
        "skill": float(1 - np.mean((p - y) ** 2) / np.mean((y.mean() - y) ** 2)),
        "auc": float(auc(p, y)),
        "acc": float(np.mean(flag == (y == 1))),
        "prec": float(y[flag].mean()) if flag.any() else float("nan"),
        "recall": float(flag[y == 1].mean()) if (y == 1).any() else float("nan"),
        "flagged": float(flag.mean()),
    }


def main():
    today = B.liquipedia_today()
    lp = [p for p in B.load_gz("player") if p.get("namespace", 0) == 0]
    squad = [s for s in B.load_gz("squadplayer") if s.get("namespace", 0) == 0]
    P = {p["pagename"]: p for p in lp}
    S = B.read_stints(squad, P, today)
    data = json.loads((ROOT / "map" / "data.json").read_text(encoding="utf-8"))
    pages = [n[14] for n in data["nodes"] if n[14]]
    w_teams, w_players = womens_circuit(S)
    pro = {s["team"] for p in pages for s in S.get(p, [])} - w_teams
    R = CM.Roster(S, P, pro, today)
    rows = R.rows()
    print(f"{len(R.stints):,} stints, {len(rows):,} player-months, {sum(r[3] for r in rows):,} moves")

    results = {name: {"p6": [], "p12": []} for name, _, _ in VARIANTS + DROP_ONE}
    Y6, Y12, ON_MAP = [], [], []
    per_cut = []
    on_map = set(pages)
    for C in CUTOFFS:
        past = [r for r in rows if r[0] < C]
        train = [(f, y) for m, i, f, y in past]
        train6, train12 = R.ahead(past, 6, C), R.ahead(past, 12, C)
        # everyone on a pro team that day (not stand-ins or trials)
        ev = [(i, page, s) for i, (page, s) in enumerate(R.stints)
              if s["start"] < C and (s["leave"] is None or s["leave"] >= C) and page not in w_players]
        y6 = [1 if s["leave"] and s["leave"] < CM.add_months(C, 6) else 0 for _, _, s in ev]
        y12 = [1 if s["leave"] and s["leave"] < CM.add_months(C, 12) else 0 for _, _, s in ev]
        Y6 += y6; Y12 += y12; ON_MAP += [page in on_map for _, page, _ in ev]
        feats = [CM.month_features(R, page, s, C, horizon=12) for _, page, s in ev]
        tenure = CM.Tenure(S, pages, C)
        per_cut.append((C, len(ev), float(np.mean(y6)), float(np.mean(y12))))
        for name, how, groups in VARIANTS + DROP_ONE:
            if how == "km":
                p6, p12 = [], []
                for _, page, s in ev:
                    loan = bool(s.get("loanedto")) or bool(CM.LOAN_ROLE.search(s["role"] or ""))
                    ina = s.get("inactive")
                    kind, start = ("loan", s["start"]) if loan else ("bench", ina) if ina and ina < C else ("reg", s["start"])
                    p6.append(tenure.chance(kind, start, C, 182))
                    p12.append(tenure.chance(kind, start, C, 365))
            elif how == "month":
                model = CM.Model(groups).fit(train)
                fc = [CM.forecast(model, f, C) for f in feats]
                p6, p12 = [x["p6"] for x in fc], [x["p12"] for x in fc]
            else:
                m6, m12 = CM.Model(groups).fit(train6), CM.Model(groups).fit(train12)
                p6 = [m6.hazard(f[0]) for f in feats]
                p12 = [m12.hazard(f[0]) for f in feats]
            results[name]["p6"] += p6
            results[name]["p12"] += p12
        print(f"{C}: {len(ev):,} players on pro teams, {np.mean(y6):.0%} left within 6 months, {np.mean(y12):.0%} within 12")

    Y6, Y12, ON_MAP = np.array(Y6), np.array(Y12), np.array(ON_MAP)
    table = {name: (score(r["p6"], Y6), score(r["p12"], Y12)) for name, r in results.items()}
    sub = lambda name: (score(np.array(results[name]["p6"])[ON_MAP], Y6[ON_MAP]),
                        score(np.array(results[name]["p12"])[ON_MAP], Y12[ON_MAP]))
    OLD = VARIANTS[0][0]
    base, best = table[OLD], table[MAP]
    base_m, best_m = sub(OLD), sub(MAP)

    bins = [0, .2, .35, .5, .65, .8, 1.01]

    def calib(name):
        p = np.array(results[name]["p12"])
        out = {}
        for a, b in zip(bins, bins[1:]):
            m = (p >= a) & (p < b)
            if m.any():
                out[(a, min(b, 1))] = (int(m.sum()), float(p[m].mean()), float(Y12[m].mean()))
        return out
    cal_new, cal_old = calib(MAP), calib(OLD)

    # what the direct 12-month model learned from everything up to a year ago,
    # with the tested-but-unused signs switched on too, to show their (lack of) effect
    model = CM.Model(CM.ALL_GROUPS).fit(R.ahead(rows, 12, CM.month_start(today)))

    pct = lambda x: f"{100 * x:.0f}%"
    L = []
    L.append("# Does the contract estimate work?")
    L.append("")
    L.append(f"Written by `scripts/contract_backtest.py` from the Liquipedia data of {today:%-d %b %Y}. Rerun it after changing `scripts/contract_model.py`.")
    L.append("")
    L.append("## How it's tested")
    L.append("")
    L.append(f"Pretend it's an earlier date, eight times: every 1 January and 1 July from 2022 to 2025. Each time, the estimate learns only from roster history up to that day. It then gives every player on a pro team a chance of leaving within 6 and 12 months: {len(Y12):,} predictions in all, {int(ON_MAP.sum()):,} of them for players who are on the map today. A pro team is any team a map player has played for; stand-ins and trials are left out. Then we look at who really left.")
    L.append("")
    L.append("## The short answer")
    L.append("")
    b6, b12 = base
    n6, n12 = best
    L.append(f"- **Who is more likely to leave?** Take one player who left within 12 months and one who stayed. The new estimate gives the leaver the higher chance {pct(n12['auc'])} of the time. The earlier estimate managed {pct(b12['auc'])}, and a coin toss gets 50%. For players on the map today: {pct(best_m[1]['auc'])}, against {pct(base_m[1]['auc'])} before.")
    L.append(f"- **Are the percentages honest?** Mostly, yes. When the new estimate says 60%, about 60% of those players really leave (table below). The earlier curves gave players they expected to stay almost no chance of leaving, and {pct(cal_old.get((0, .2), (0, 0, 0))[2])} of those players left anyway.")
    L.append(f"- **Yes or no within 12 months** (50%+ counts as yes): right {pct(n12['acc'])} of the time; the earlier estimate was right {pct(b12['acc'])}. Within 6 months: {pct(n6['acc'])}, against {pct(b6['acc'])}.")
    L.append(f"- **Base rate:** {pct(Y12.mean())} of players on pro teams left within 12 months and {pct(Y6.mean())} within 6, so moving is normal. The chance is most useful for comparing players, not as a yes or no.")
    L.append("")
    L.append("## Every version, side by side")
    L.append("")
    L.append("- Brier score: the average squared miss of the % (lower is better).")
    L.append("- Skill: how much better than giving everyone the same %.")
    L.append("- Ranking: how often a player who left got a higher % than one who stayed (50% = coin toss).")
    L.append("")
    L.append("| Version | 6 mo Brier | 6 mo skill | 6 mo ranking | 12 mo Brier | 12 mo skill | 12 mo ranking | 12 mo yes/no right |")
    L.append("|---|---|---|---|---|---|---|---|")
    for name, _, _ in VARIANTS + DROP_ONE:
        a, b = table[name]
        bold = "**" if name == MAP else ""
        L.append(f"| {bold}{name}{bold} | {a['brier']:.3f} | {a['skill']:+.0%} | {a['auc']:.0%} | {b['brier']:.3f} | {b['skill']:+.0%} | {b['auc']:.0%} | {b['acc']:.0%} |")
    L.append("")
    L.append("- \"Month by month, multiplied out\" uses the same signals, but chains monthly chances together. It assumes no more teammates will leave in the months ahead. That makes it too sure that quiet teams stay together, so the map learns the 6- and 12-month chances directly instead. The month-by-month version only sets the timing: the months by which it's 25/50/75% likely a player has left.")
    L.append("- \"Without X\" rows drop one group from the map's version. If a row is worse than the map's version, that group helps.")
    L.append("- Teammates leaving changes the odds for the players it applies to (×1.2 to ×1.6, below) but barely moves the overall score. It stays because it's a real sign a scout can see and check. The other warning signs had no effect at all, so they're left out.")
    L.append("")
    L.append("## Are the percentages honest? (12 months)")
    L.append("")
    L.append("| Chance given | New estimate: players | said | really left | Earlier estimate: players | said | really left |")
    L.append("|---|---|---|---|---|---|---|")
    for k in sorted(set(cal_new) | set(cal_old)):
        a, b = k
        n = cal_new.get(k)
        o = cal_old.get(k)
        L.append(f"| {a:.0%}–{b:.0%} | " + (f"{n[0]:,} | {n[1]:.0%} | {n[2]:.0%}" if n else "0 | |") + " | "
                 + (f"{o[0]:,} | {o[1]:.0%} | {o[2]:.0%} |" if o else "0 | | |"))
    L.append("")
    L.append("## Each test date")
    L.append("")
    L.append("| Pretend date | Players on pro teams | Left within 6 months | Within 12 |")
    L.append("|---|---|---|---|")
    for C, n, a, b in per_cut:
        L.append(f"| {C:%b %Y} | {n:,} | {a:.0%} | {b:.0%} |")
    L.append("")
    L.append("## What the 12-month estimate learned")
    L.append("")
    L.append(f"These come from {len(R.ahead(rows, 12, CM.month_start(today))):,} player-months on pro teams since 2019, every month whose next 12 months are over. Each number multiplies the odds of leaving within 12 months, compared with an otherwise similar player. Above 1 means more likely to leave; below 1 means more likely to stay.")
    L.append("")
    names = {
        "season": "Month (vs January)", "level": "Team level: prize money its players won last year (vs $10k–50k)",
        "region": "Region (vs Europe)", "history": "Player's earlier stints (vs averaging 9–18 months)",
        "left": "Teammates who left in the last 6 months (vs none)",
        "other": "Other warning signs: tested, but not used on the map",
    }
    labels = {
        "tl0": "no prize money recorded", "tl1": "under $10k", "tl3": "$50k–200k", "tl4": "$200k–1M", "tl5": "$1M or more",
        "rg_cis": "CIS", "rg_na": "North America", "rg_sa": "South America", "rg_asia": "Asia", "rg_oce": "Oceania",
        "rg_mea": "Middle East and Africa", "rg_x": "unknown",
        "rookie": "no earlier stints", "hopper": "averaged under 9 months", "stayer": "averaged 18+ months",
        "left1": "1", "left2": "2", "left3": "3 or more",
        "joined1": "the team signed 1 player in the last 3 months", "joined2": "signed 2 or more",
        "roster6": "6 or more active players", "roster4": "4 or fewer active players",
        "role": "a new teammate (last 6 months) has the same role, AWP or IGL",
        "drop": "the team's prize money fell by more than half from the year before",
    }
    for g in CM.ALL_GROUPS:
        L.append(f"- **{names[g]}:** " + ", ".join(
            f"{labels.get(c) or date(2000, int(c[1:]), 1).strftime('%b')} ×{np.exp(model.effect(c)):.2f}"
            for c in CM.GROUPS[g]) + ".")
    L.append(f"- **Time on the team** and **benched** matter most: benched players are far more likely to leave (×{np.exp(model.effect('b0') - model.effect('t6')):.0f} against a player 6–8 months into an active stint). A loan: ×{np.exp(model.effect('loan')):.2f}.")
    L.append("")
    L.append("## Limits")
    L.append("")
    L.append("- Real contract dates aren't public. \"Leaving\" means the player's Liquipedia roster stint ended: released, transferred, or the team broke up. Being benched isn't leaving.")
    L.append("- Team level is prize money, not Valve's ranking. Valve's ranking only exists as it stands now, so the estimate can't learn from its history. The same goes for \"the team keeps losing\": the closest stand-in is the team's prize money halving from one year to the next, and that didn't predict moves.")
    L.append("- Player roles come from today's Liquipedia profiles, not the roles players had back then. That may be why a same-role signing didn't show up as a warning sign.")
    L.append("- Pro teams are the teams map players have played for, chosen with today's knowledge.")
    L.append("- The time of year barely changes the 6- and 12-month chances, but it does shape *when*: moves bunch up in December–January and around July.")
    (ROOT / "docs" / "contract-backtest.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
