#!/usr/bin/env python3
"""How much does transfer news say about a move? Learn it from past news and check it.

The contract estimate (contract_model.py) only sees Liquipedia roster history, so it can't know that a player is
reported to be on his way out. This script takes past news (data/transfers/news_history.csv, HLTV stories from 2023
on, plus rumours.csv rows that are old enough to know how they ended), asks what the estimate would have said on the
day of each story (learning only from data up to then), and looks at who really left his team within 6 and 12 months.

It learns one shift per kind of news, in log-odds, added to the estimate's own chance while a rumour is open:
  move    linked with or set to join another team
  leave   set to leave or to be benched
  listed  team put him on the transfer list / open to offers
Shifts are learned from news with certainty high or medium (an outlet with its own sources, or the team or player).
Low-certainty rumours (insiders, sites passing them on, social posts) get their own shift once 15 or more of a kind
have played out; until then they get LOW_FACTOR of the tested shift (Tim, 8 Dec 2026: "consider the low confident
rumours but they have less impact").

Writes data/transfers/news_shifts.json (read by build_profiles.py) and docs/news-backtest.md. Run from the repo root
after adding news history, or now and then as rumours.csv grows:
    python scripts/news_backtest.py
"""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_map as B                                    # noqa: E402
from build_extras import womens_circuit                  # noqa: E402
from build_fees import certainty, read_rows, page_key    # noqa: E402
import contract_model as CM                              # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
GROUP = {"move": "move", "loan": None, "leave": "leave", "bench": "leave", "listed": "listed", "stay": None,
         "contract": None}
GROUPS = ["move", "leave", "listed"]
LOW_FACTOR = 0.5          # low-certainty rumours: this share of the tested shift, until they have their own record
LOW_MIN = 15              # played-out low-certainty rumours of a kind needed to learn their own shift
LAM = 1.0                 # light pull of each shift towards 0
GRACE = timedelta(days=14)    # Liquipedia often dates a move to the 1st of the month


def logit(p: float) -> float:
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def sig(z: float) -> float:
    return 1 / (1 + math.exp(-z))


def fit(rows, key, lam=LAM):
    """Shift per group: maximise the likelihood of what happened, with logit(model chance) + shift."""
    out = {}
    for g in GROUPS:
        rs = [r for r in rows if r["g"] == g and r.get(key) is not None]
        s = 0.0
        for _ in range(40):
            ps = [sig(logit(r["p" + key[1:]]) + s) for r in rs]
            grad = sum(r[key] - q for r, q in zip(rs, ps)) - lam * s
            hess = sum(q * (1 - q) for q in ps) + lam
            s += grad / hess
        out[g] = round(s, 3)
    return out


def brier(p, y):
    return float(np.mean((np.array(p) - np.array(y)) ** 2))


def logloss(p, y):
    return float(-np.mean([b * math.log(max(a, 1e-6)) + (1 - b) * math.log(max(1 - a, 1e-6)) for a, b in zip(p, y)]))


def auc(p, y):
    pos = [a for a, b in zip(p, y) if b]
    neg = [a for a, b in zip(p, y) if not b]
    if not pos or not neg:
        return float("nan")
    return sum((a > b) + 0.5 * (a == b) for a in pos for b in neg) / (len(pos) * len(neg))


def main():
    today = B.liquipedia_today()
    lp = [p for p in B.load_gz("player") if p.get("namespace", 0) == 0]
    squad = [s for s in B.load_gz("squadplayer") if s.get("namespace", 0) == 0]
    P = {p["pagename"]: p for p in lp}
    S = B.read_stints(squad, P, today)
    data = json.loads((ROOT / "map" / "data.json").read_text(encoding="utf-8"))
    pages = [n[14] for n in data["nodes"] if n[14]]
    w_teams, _ = womens_circuit(S)
    pro = {s["team"] for p in pages for s in S.get(p, [])} - w_teams
    R = CM.Roster(S, P, pro, today)
    rows = R.rows()
    by_page = defaultdict(list)
    for pg, s in R.stints:
        by_page[pg].append(s)
    norm = lambda t: "".join(ch for ch in (t or "").lower() if ch.isalnum())

    # ---- the news: history file (certainty medium: an outlet with its own sources, or a team statement), and
    # rumours.csv rows said 6+ months ago (their own certainty)
    news, skipped = [], Counter()
    for r in read_rows(ROOT / "data" / "transfers" / "news_history.csv"):
        news.append({"date": date.fromisoformat(r["date"]), "page": page_key(r["page"]), "team": r["team"],
                     "kind": r["kind"], "q": "medium", "src": r["source"], "from": "history"})
    tiers = {r["outlet"].lower(): int(r["tier"]) for r in read_rows(ROOT / "data" / "transfers" / "outlets.csv")
             if r.get("outlet") and (r.get("tier") or "").isdigit()}
    for r in read_rows(ROOT / "data" / "transfers" / "rumours.csv"):
        try:
            d = date.fromisoformat(r.get("said", ""))
        except ValueError:
            continue
        stage = (r.get("stage") or "").lower()
        if CM.add_months(d, 6) > today or stage in ("denied", "dead"):
            continue
        news.append({"date": d, "page": page_key(r.get("page")), "team": r.get("from", ""), "kind": (r.get("kind") or "move").lower(),
                     "q": certainty(stage, tiers.get((r.get("outlet") or "").lower(), 3)), "src": r.get("source", ""),
                     "from": "rumours.csv"})

    models6, models12, out = {}, {}, []
    for it in news:
        g = GROUP.get(it["kind"])
        if not g:
            skipped[f"kind {it['kind']} (not used)"] += 1
            continue
        d = it["date"]
        live = [s for s in by_page.get(it["page"], []) if s["start"] < d and (s["leave"] is None or s["leave"] >= d - GRACE)]
        if it["team"]:
            live = [s for s in live if norm(it["team"]) in norm(s["team"]) or norm(s["team"]) in norm(it["team"])] or live
        if not live:
            skipped["not on a pro team that day"] += 1
            continue
        s = max(live, key=lambda s: s["start"])
        C = CM.month_start(d)
        if C not in models6:
            past = [x for x in rows if x[0] < C]
            models6[C] = CM.Model(CM.USED).fit(R.ahead(past, 6, C))
            models12[C] = CM.Model(CM.USED).fit(R.ahead(past, 12, C))
        f = CM.month_features(R, it["page"], s, d, horizon=12)[0]
        y6 = 1 if s["leave"] and s["leave"] < CM.add_months(d, 6) else 0
        y12 = (1 if s["leave"] and s["leave"] < CM.add_months(d, 12) else 0) if CM.add_months(d, 12) <= today or y6 else None
        out.append(dict(it, g=g, p6=models6[C].hazard(f), p12=models12[C].hazard(f), y6=y6, y12=y12,
                        yr=d.year, team_lp=s["team"]))
    # one story per player, month and kind
    seen, rows_n = set(), []
    for r in sorted(out, key=lambda r: (r["q"] != "medium", r["date"])):
        k = (r["page"], r["date"].strftime("%Y-%m"), r["g"], r["q"] == "low")
        if k not in seen:
            seen.add(k)
            rows_n.append(r)
    main_rows = [r for r in rows_n if r["q"] in ("high", "medium")]
    low_rows = [r for r in rows_n if r["q"] == "low"]

    # ---- held out: each year scored with shifts learned from the other years
    test = {"6": ([], [], []), "12": ([], [], [])}
    for yr in sorted({r["yr"] for r in main_rows}):
        tr = [r for r in main_rows if r["yr"] != yr]
        sh6, sh12 = fit(tr, "y6"), fit(tr, "y12")
        for r in (r for r in main_rows if r["yr"] == yr):
            test["6"][0].append(r["p6"]); test["6"][1].append(sig(logit(r["p6"]) + sh6[r["g"]])); test["6"][2].append(r["y6"])
            if r["y12"] is not None:
                test["12"][0].append(r["p12"]); test["12"][1].append(sig(logit(r["p12"]) + sh12[r["g"]])); test["12"][2].append(r["y12"])
    sh = {"p6": fit(main_rows, "y6"), "p12": fit(main_rows, "y12")}
    low, low_how = {"p6": {}, "p12": {}}, {}
    for g in GROUPS:
        lr = [r for r in low_rows if r["g"] == g]
        if len(lr) >= LOW_MIN:
            low["p6"][g], low["p12"][g] = fit(lr, "y6")[g], fit(lr, "y12")[g]
            low_how[g] = f"learned from {len(lr)} rumours"
        else:
            low["p6"][g], low["p12"][g] = round(LOW_FACTOR * sh["p6"][g], 3), round(LOW_FACTOR * sh["p12"][g], 3)
            low_how[g] = f"{LOW_FACTOR:g} × the tested shift ({len(lr)} played out so far, {LOW_MIN} needed)"
    res = {"made": today.isoformat(), "shift": sh, "low": low, "low_how": low_how,
           "n": {g: sum(r["g"] == g for r in main_rows) for g in GROUPS},
           "n_low": {g: sum(r["g"] == g for r in low_rows) for g in GROUPS}}
    (ROOT / "data" / "transfers" / "news_shifts.json").write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")

    # ---- the write-up
    pct = lambda x: f"{100 * x:.0f}%"
    names = {"move": "Linked with or set to join another team", "leave": "Set to leave or to be benched",
             "listed": "Transfer-listed / open to offers"}
    L = ["# Does transfer news make the leave chance better?", "",
         f"Written by `scripts/news_backtest.py` from the Liquipedia data of {today:%-d %b %Y}. Rerun it when `data/transfers/news_history.csv` or `rumours.csv` grows.", "",
         "## How it's tested", "",
         f"Past news: {sum(1 for r in main_rows if r['from'] == 'history')} HLTV stories from {min(r['date'] for r in main_rows):%b %Y} to {max(r['date'] for r in main_rows):%b %Y} about players who were on a pro team that day "
         "(`news_history.csv`: \"Sources:\", \"Media:\" and team statements about a coming move; announcements of moves already made are left out), "
         f"plus {sum(1 for r in main_rows if r['from'] == 'rumours.csv')} medium- or high-certainty rumours from `rumours.csv` old enough to know how they ended. "
         "For each story: what the contract estimate would have said that day (learning only from roster history up to then), and whether the player's Liquipedia stint on that team really ended within 6 and 12 months. A loan counts as staying.", "",
         "## What happened", "",
         "| News | Stories | Estimate said (6 mo) | Really left within 6 mo | Estimate said (12 mo) | Left within 12 mo |", "|---|---|---|---|---|---|"]
    for g in GROUPS:
        rs = [r for r in main_rows if r["g"] == g]
        r12 = [r for r in rs if r["y12"] is not None]
        if rs:
            L.append(f"| {names[g]} | {len(rs)} | {pct(np.mean([r['p6'] for r in rs]))} | {pct(np.mean([r['y6'] for r in rs]))} | "
                     f"{pct(np.mean([r['p12'] for r in r12])) if r12 else '–'} | {pct(np.mean([r['y12'] for r in r12])) if r12 else '–'} |")
    days = [(r_s - r["date"]).days for r in main_rows if r["y6"]
            for r_s in [next(s["leave"] for s in by_page[r["page"]] if s["team"] == r["team_lp"] and s["leave"])]]
    L += ["", f"Of the moves that happened within 6 months, {pct(np.mean([x <= 30 for x in days]))} came within 30 days of the story.", "",
          "## Held-out test", "",
          "Each year's stories are scored with shifts learned from the other years only.", "",
          "| | Stories | Brier, estimate alone | Brier, with the news | Log loss, alone | Log loss, with the news | Ranking, alone | Ranking, with the news |",
          "|---|---|---|---|---|---|---|---|"]
    for k in ("6", "12"):
        p0, p1, y = test[k]
        if y:
            L.append(f"| {k} months | {len(y)} | {brier(p0, y):.3f} | {brier(p1, y):.3f} | {logloss(p0, y):.3f} | {logloss(p1, y):.3f} | {pct(auc(p0, y))} | {pct(auc(p1, y))} |")
    L += ["", "Brier and log loss: lower is better. Ranking: how often a player who left got a higher chance than one who stayed.", "",
          "## What the map uses", "",
          "While a rumour is open (until Liquipedia records the move, the player goes elsewhere, or 60 days pass), his chance becomes the estimate's own chance with a shift added in log-odds. Several rumours about one player: the strongest one counts.", "",
          "| News | Certainty high or medium: 20% becomes | Low certainty: 20% becomes | Low certainty, how |", "|---|---|---|---|"]
    for g in GROUPS:
        L.append(f"| {names[g]} | {pct(sig(logit(.2) + sh['p6'][g]))} (6 mo), {pct(sig(logit(.35) + sh['p12'][g]))} from 35% (12 mo) | "
                 f"{pct(sig(logit(.2) + low['p6'][g]))} (6 mo) | {low_how[g]} |")
    L += ["", "## Limits", "",
          "- The tested news is HLTV's: stories from an outlet with its own sources, which also picks which insider claims to pass on. Raw insider posts (Telegram, X, streams) aren't in the test; low-certainty rumours get half the shift until enough of them have played out in `rumours.csv` to learn their own.",
          "- July 2024 and July–August 2025 are missing, and parts of some months were read from a summary of the archive page.",
          "- Reported contract ends aren't used here: too few to test.",
          f"- Skipped: {', '.join(f'{v} {k}' for k, v in skipped.items()) or 'nothing'}."]
    (ROOT / "docs" / "news-backtest.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
