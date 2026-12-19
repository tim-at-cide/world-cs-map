"""Transfer fees and rumours, for build_profiles.py.

Neither is in Liquipedia's data, so both are kept by hand in data/transfers/:
  fees.csv        one row per claim about a fee (official, reported, rumour or denied), with its source
  rumours.csv     moves that are talked about but haven't happened, with their source; also contract ends
                  that news or insiders mention (kind "contract", column "ends"), always low certainty
  outlets.csv     where claims are published, and how much to lean on them (tier)
  usd_per_eur.csv the ECB's monthly dollar rate, to show dollar fees in euros

Fees are matched to Liquipedia's transfers by player, teams and date, so a fee sits on the move it belongs to
(the market feed, the profile's career). Rumours are closed by the build when Liquipedia records the move.
Amounts are shown in euros; a dollar amount is converted at the rate of the month of the move.

Every claim and rumour gets a certainty the page shows next to it (certainty()), and "chk": whether Tim has
looked at the row (the checked column is y). Rows the daily task adds leave checked empty: "not checked".
"""
from __future__ import annotations

import csv
import json
import math
import re
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

STATUS_RANK = {"official": 0, "reported": 1, "rumour": 2, "denied": 3}
STAGES = {"rumour", "reported", "agreed", "denied", "dead"}
KINDS = {"buyout", "loan", "free", "undisclosed"}
RUMOUR_KINDS = {"move", "leave", "bench", "loan", "listed", "contract"}
ENDS = re.compile(r"\d{4}-\d{2}(-\d{2})?")
MATCH_DAYS = 45          # a fee row's date may be this far from Liquipedia's date for the move
STALE_DAYS = 60          # an open rumour older than this is "stale"
INACTIVE = re.compile(r"inactive", re.I)


def certainty(status: str, tier: int) -> str:
    """How far to trust a claim: high, medium or low.

    high: said by the team or the player (an official statement, or tier 1: their own channels)
    medium: reported by news with its own sources (tier 2)
    low: an insider's word, a site passing on insiders or social posts (tier 3 and 4), any rumour from those
    A denial keeps the certainty of whoever denied it.
    """
    if status == "official" or tier <= 1:
        return "high"
    if status in ("reported", "agreed", "denied") and tier <= 2:
        return "medium"
    return "low"


def checked(r: dict) -> bool:
    return (r.get("checked") or "").strip().lower() in ("y", "yes", "1", "x")


def read_rows(path: Path) -> list[dict]:
    """A hand-kept CSV: lines starting with # are notes."""
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        lines = [ln for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]
    return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(lines)]


def amount(s: str) -> float | None:
    """750k, 1.2M, 1,750,000 or 2000000 -> a number; None if empty or not a number."""
    s = (s or "").strip().replace(",", "").replace(" ", "").lower().lstrip("$€")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([km]?)", s)
    if not m:
        return None
    return float(m.group(1)) * {"": 1, "k": 1e3, "m": 1e6}[m.group(2)]


def day_of(s: str, parse_date) -> date | None:
    s = (s or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}", s):
        s += "-01"
    return parse_date(s)


def page_key(p: str) -> str:
    """Liquipedia page names: spaces and underscores are the same, the first letter is always upper case."""
    p = (p or "").strip().replace(" ", "_")
    return p[:1].upper() + p[1:]


class Money:
    def __init__(self, root: Path):
        self.rates = {r["month"]: float(r["usd_per_eur"]) for r in read_rows(root / "data" / "transfers" / "usd_per_eur.csv")
                      if r.get("month") and r.get("usd_per_eur")}
        self.months = sorted(self.rates)

    def eur(self, x: float | None, cur: str, when: date | None):
        """(euros, converted?) for an amount in EUR or USD; (None, False) when it can't be done."""
        if x is None:
            return None, False
        cur = cur.upper().rstrip("?")
        if cur == "EUR":
            return x, False
        if cur != "USD" or not self.months:
            return None, False
        m = when.strftime("%Y-%m") if when else self.months[-1]
        if m not in self.rates:
            m = self.months[-1] if m > self.months[-1] else self.months[0]
        return x / self.rates[m], True


def given(lo, hi, plus, cur) -> str:
    """The amount as the source gave it, e.g. "$1–1.2M", "€2M", "$700k+"."""
    sym = {"EUR": "€", "USD": "$"}.get(cur.upper().rstrip("?"), "")

    def f(x):
        if x >= 1e6:
            return f"{x / 1e6:.2f}".rstrip("0").rstrip(".") + "M"
        return f"{x / 1e3:.0f}k" if x >= 1e3 else f"{x:.0f}"
    if lo is None:
        return ""
    if hi is not None and hi != lo:
        a, b = f(lo), f(hi)
        if a[-1] == b[-1] and a[-1] in "Mk":
            a = a[:-1]
        return f"{sym}{a}–{b}" + ("" if sym else f" {cur}")
    return f"{sym}{f(lo)}{'+' if plus else ''}" + ("" if sym else f" {cur}")


def build_fees(root: Path, today: date, transfers: list[dict], who_of, strict_team, parse_date, team_name) -> dict:
    """who_of(page) -> (key, nick, cc) for a map player, else None.

    Returns {"moves": {page: [move]}, "feed": {(page, date iso, team key): move}, "rumours": [rumour], "fees": [move]}
    where a move is the fee for one player's move with all its claims, as stored in careers.json and market.json.
    """
    d = root / "data" / "transfers"
    money = Money(root)
    tiers = {r["outlet"].lower(): int(r["tier"]) for r in read_rows(d / "outlets.csv") if r.get("outlet") and (r.get("tier") or "").isdigit()}
    problems: list[str] = []

    def same(a: str, b: str) -> bool:
        x, y = strict_team(a), strict_team(b)
        return bool(x and y) and (x == y or (len(x) >= 4 and len(y) >= 4 and (x in y or y in x)))

    # Liquipedia's transfers by player page
    tx = defaultdict(list)
    for t in transfers:
        if t.get("namespace", 0) != 0 or not t.get("player"):
            continue
        when = parse_date(t.get("date"))
        if when:
            tx[page_key(t["player"])].append((when, team_name(t.get("fromteam") or ""), team_name(t.get("toteam") or ""),
                                               t.get("role1") or "", t.get("role2") or ""))
    for v in tx.values():
        v.sort()

    def find_move(page: str, when: date | None, frm: str, to: str):
        """Liquipedia's (date, from, to) for this move: the arrival at `to`, else the departure from `from`."""
        rows = [r for r in tx.get(page, []) if when is None or abs((r[0] - when).days) <= MATCH_DAYS]
        arrive = [r for r in rows if to and same(r[2], to) and not same(r[1], r[2])]
        if arrive:
            return min(arrive, key=lambda r: (not same(r[1], frm) if frm else 0, abs((r[0] - when).days) if when else 0))
        leave = [r for r in rows if frm and same(r[1], frm) and not same(r[2], frm)]
        if leave:
            return min(leave, key=lambda r: abs((r[0] - when).days) if when else 0)
        return None

    # ---- fees: one move per player, team and date, with every claim about it
    moves: dict[tuple, dict] = {}
    for i, r in enumerate(read_rows(d / "fees.csv"), 1):
        where = f"fees.csv row {i} ({r.get('page')})"
        st, kind, cur = r.get("status", "").lower(), (r.get("kind") or "buyout").lower(), r.get("currency", "").upper()
        if st not in STATUS_RANK:
            problems.append(f"{where}: status must be official, reported, rumour or denied"); continue
        if kind not in KINDS:
            problems.append(f"{where}: kind must be buyout, loan, free or undisclosed"); continue
        if not r.get("source", "").startswith("http"):
            problems.append(f"{where}: needs a source link"); continue
        lo, hi_s = amount(r.get("low")), r.get("high", "")
        plus = hi_s == "+"
        hi = None if plus else amount(hi_s)
        if kind in ("buyout", "loan") and lo is None:
            problems.append(f"{where}: no amount (use kind undisclosed if the fee isn't known)"); continue
        if lo is not None and cur.rstrip("?") not in ("EUR", "USD"):
            problems.append(f"{where}: currency must be EUR, USD or USD?"); continue
        when = day_of(r.get("date"), parse_date)
        for page in [page_key(r.get("page"))] + [page_key(p) for p in (r.get("shared_with") or "").split()]:
            hit = find_move(page, when, r.get("from", ""), r.get("to", ""))
            if not hit:
                problems.append(f"{where}: no Liquipedia transfer for {page} near {r.get('date')} to {r.get('to')}")
            mdate, mfrom, mto = (hit[0], r.get("from") or hit[1], r.get("to") or hit[2]) if hit else (when, r.get("from", ""), r.get("to", ""))
            if hit:   # Liquipedia's names for the teams
                mfrom = hit[1] if hit[1] and same(hit[1], mfrom) else mfrom
                mto = hit[2] if hit[2] and same(hit[2], mto) else mto
            key = (page, strict_team(mto) or strict_team(mfrom), (mdate or today).strftime("%Y-%m"))
            mv = moves.setdefault(key, {"page": page, "d": mdate.isoformat() if mdate else "", "fr": mfrom, "to": mto,
                                        "k": kind, "lp": bool(hit), "sh": [], "c": []})
            others = [page_key(r.get("page"))] + [page_key(p) for p in (r.get("shared_with") or "").split()]
            mv["sh"] = sorted(set(mv["sh"]) | {p for p in others if p != page})
            e_lo, fx = money.eur(lo, cur, mdate)
            e_hi, _ = money.eur(hi, cur, mdate)
            mv["c"].append({"st": st, "lo": round(e_lo) if e_lo is not None else None, "hi": round(e_hi) if e_hi is not None else None,
                            "plus": plus, "amt": given(lo, hi, plus, cur), "fx": fx, "cq": cur.endswith("?"),
                            "who": r.get("who", ""), "out": r.get("outlet", ""), "tier": tiers.get(r.get("outlet", "").lower(), 3),
                            "said": r.get("said", ""), "src": r["source"], "note": r.get("note", ""),
                            "q": certainty(st, tiers.get(r.get("outlet", "").lower(), 3)), "chk": checked(r)})

    for mv in moves.values():
        mv["c"].sort(key=lambda c: c["said"], reverse=True)                  # newest first ...
        mv["c"].sort(key=lambda c: (STATUS_RANK[c["st"]], c["tier"]))         # ... within the same status and tier
        # the claim the page shows: the most trusted one that isn't a denial (None if all are denials)
        mv["b"] = next((j for j, c in enumerate(mv["c"]) if c["st"] != "denied"), None)
        who = who_of(mv["page"])
        mv["key"], mv["nick"], mv["cc"] = (who if who else ("", mv["page"].split("_(")[0].replace("_", " "), "xx"))
        mv["sh"] = [(who_of(p) or ("", p.split("_(")[0].replace("_", " "), ""))[1] for p in mv["sh"]]

    by_page = defaultdict(list)
    feed = {}
    for mv in sorted(moves.values(), key=lambda m: m["d"]):
        by_page[mv["page"]].append(mv)
        feed[(mv["page"], mv["d"], strict_team(mv["to"]) or strict_team(mv["fr"]))] = mv

    # ---- rumours
    rumours = []
    for i, r in enumerate(read_rows(d / "rumours.csv"), 1):
        where = f"rumours.csv row {i} ({r.get('page')})"
        stage, kind = r.get("stage", "").lower(), (r.get("kind") or "move").lower()
        said = parse_date(r.get("said"))
        if stage not in STAGES:
            problems.append(f"{where}: stage must be rumour, reported, agreed, denied or dead"); continue
        if kind not in RUMOUR_KINDS:
            problems.append(f"{where}: kind must be move, leave, bench, loan, listed or contract"); continue
        ends = r.get("ends", "")
        if kind == "contract" and not ENDS.fullmatch(ends):
            problems.append(f"{where}: a contract row needs ends as YYYY-MM or YYYY-MM-DD"); continue
        if kind == "contract" and not r.get("from"):
            problems.append(f"{where}: a contract row needs the team (from)"); continue
        if not said:
            problems.append(f"{where}: needs the date it was said"); continue
        if not r.get("source", "").startswith("http"):
            problems.append(f"{where}: needs a source link"); continue
        page, frm, to = page_key(r.get("page")), r.get("from", ""), r.get("to", "")
        since = said - timedelta(days=14)
        state, hd, went = ("open" if stage in ("rumour", "reported", "agreed") else stage), "", ""
        for (w, f, t, r1, r2) in tx.get(page, []):
            if w < since:
                continue
            if kind == "bench" and same(f, frm) and same(t, frm) and INACTIVE.search(r2) and not INACTIVE.search(r1):
                state, hd = "happened", w.isoformat(); break
            if kind in ("move", "loan") and to and same(t, to) and not same(f, t):
                state, hd = "happened", w.isoformat(); break
            if kind in ("leave", "listed", "contract") and same(f, frm) and not same(t, frm):
                state, hd, went = "happened", w.isoformat(), t; break
            if kind in ("move", "loan") and same(f, frm) and t and not same(t, frm) and not same(t, to) and state == "open":
                state, hd, went = "elsewhere", w.isoformat(), t; break
        if kind == "contract":
            # a contract end isn't a move: it stays open until he leaves the team or the date passes
            if state == "happened":
                state = "left"
            elif state == "open" and ends < today.isoformat()[:len(ends)]:
                state = "ended"
        elif state == "open" and (today - said).days > STALE_DAYS:
            state = "stale"
        lo, hi_s, cur = amount(r.get("low")), r.get("high", ""), r.get("currency", "").upper()
        plus = hi_s == "+"
        hi = None if plus else amount(hi_s)
        e_lo, fx = money.eur(lo, cur, said)
        e_hi, _ = money.eur(hi, cur, said)
        who = who_of(page)
        key, nick, cc = who if who else ("", page.split("_(")[0].replace("_", " "), "xx")
        rumours.append({"said": said.isoformat(), "key": key, "nick": nick, "cc": cc, "fr": frm, "to": to, "kind": kind,
                        "stage": stage, "state": state, "hd": hd, "went": went,
                        "lo": round(e_lo) if e_lo is not None else None, "hi": round(e_hi) if e_hi is not None else None,
                        "plus": plus, "amt": given(lo, hi, plus, cur) if lo is not None else "", "fx": fx,
                        "fk": (r.get("fee_kind") or "").lower(), "who": r.get("who", ""), "out": r.get("outlet", ""),
                        "tier": tiers.get(r.get("outlet", "").lower(), 3), "src": r["source"], "note": r.get("note", ""),
                        "ends": ends if kind == "contract" else "",
                        # contract ends from news or insiders are always low certainty (Tim, 8 Dec 2026);
                        # ends the team or player announced go in data/contracts/reported.csv instead
                        "q": "low" if kind == "contract" else certainty(stage, tiers.get(r.get("outlet", "").lower(), 3)),
                        "chk": checked(r)})
    rumours.sort(key=lambda x: x["said"], reverse=True)

    # ---- what has been said about a price without a move: prices.csv, and prices mentioned in rumours
    prices = defaultdict(list)
    for i, r in enumerate(read_rows(root / "data" / "transfers" / "prices.csv"), 1):
        said, lo, cur = day_of(r.get("said"), parse_date), amount(r.get("low")), r.get("currency", "").upper()
        kind, status, plus = r.get("kind", "").lower(), r.get("status", "").lower(), r.get("high") == "+"
        who = who_of(page_key(r.get("page")))
        if not (said and lo and r.get("team") and kind in ("offer", "asking", "worth") and status in ("reported", "rumour", "denied")
                and r.get("source", "").startswith("http")):
            problems.append(f"prices.csv row {i}: needs said, team, kind, low, status and a source link"); continue
        if not who:
            problems.append(f"prices.csv row {i}: {r.get('page')} isn't on the map"); continue
        hi = None if plus else amount(r.get("high"))
        e_lo, e_hi = money.eur(lo, cur, said)[0], money.eur(hi, cur, said)[0]
        if e_lo is None:
            problems.append(f"prices.csv row {i}: can't read the currency"); continue
        prices[who[0]].append({"said": said.isoformat(), "team": r["team"], "kind": kind, "lo": round(e_lo), "hi": round(e_hi) if e_hi else None,
                               "plus": plus, "amt": given(lo, hi, plus, cur), "who": r.get("who", ""), "out": r.get("outlet", ""),
                               "src": r["source"], "denied": status == "denied", "note": r.get("note", "")})
    for r in rumours:
        if r["key"] and r["lo"] and r["fk"] in ("offer", "asking"):
            # an offer in an open rumour hasn't been turned down, so it doesn't set the low end
            if r["fk"] == "offer" and r["state"] == "open":
                continue
            prices[r["key"]].append({"said": r["said"], "team": r["fr"], "kind": r["fk"], "lo": r["lo"], "hi": r["hi"], "plus": r["plus"],
                                     "amt": r["amt"], "who": r["who"], "out": r["out"], "src": r["src"], "denied": r["stage"] == "denied", "note": ""})

    for p in problems:
        print("  fees/rumours:", p)
    n_open = sum(x["state"] == "open" for x in rumours)
    print(f"Fees: {sum(len(m['c']) for m in moves.values())} claims on {len(moves)} moves "
          f"({sum(m['lp'] for m in moves.values())} matched to Liquipedia); rumours: {len(rumours)} ({n_open} open)"
          + (f"; {len(problems)} rows to check" if problems else ""))
    return {"moves": dict(by_page), "feed": feed, "rumours": rumours, "prices": dict(prices),
            "fees": sorted(moves.values(), key=lambda m: m["d"], reverse=True)}


def contract_rumours(path: Path) -> dict[str, list[dict]]:
    """Liquipedia page -> contract ends mentioned in rumours.csv (kind contract), for the contract info
    (build_extras.add_reported). Each row: team, ends, source, said, stage; the newest per team wins, and a
    denial or "dead" row as the newest drops it. Shown with low confidence."""
    out = defaultdict(list)
    for r in read_rows(path):
        if (r.get("kind") or "").lower() != "contract" or not ENDS.fullmatch(r.get("ends", "")):
            continue
        if not r.get("source", "").startswith("http") or not r.get("from") or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", r.get("said", "")):
            continue
        out[page_key(r.get("page"))].append({"page": page_key(r.get("page")), "team": r["from"], "ends": r["ends"],
                                             "source": r["source"], "said": r["said"],
                                             "stage": (r.get("stage") or "").lower(), "conf": "low"})
    return out


# ---- the news layer: open rumours raise the contract estimate's chance of leaving (scripts/news_backtest.py)
NEWS_GROUP = {"move": "move", "leave": "leave", "bench": "leave", "listed": "listed"}


def news_layer(root: Path, rumours: list[dict], base: dict, teams_of, strict_team) -> dict:
    """key -> [6-month %, 12-month %, kind (move/leave/listed), certainty, said, who, outlet, source] for players
    with an open rumour from their current team. base: key -> (6-month %, 12-month %) from the contract estimate;
    teams_of(key) -> the team names he plays for now (loan team and parent team). The shift per kind comes from
    data/transfers/news_shifts.json: tested on past news for certainty high and medium; low certainty gets the
    smaller shift written there. Several rumours: the one that raises the 6-month chance most counts."""
    f = root / "data" / "transfers" / "news_shifts.json"
    if not f.exists():
        return {}
    sh = json.loads(f.read_text(encoding="utf-8"))
    sig = lambda z: 1 / (1 + math.exp(-z))
    logit = lambda p: math.log(min(max(p, 1e-3), 1 - 1e-3) / (1 - min(max(p, 1e-3), 1 - 1e-3)))

    def same(a: str, b: str) -> bool:
        x, y = strict_team(a), strict_team(b)
        return bool(x and y) and (x == y or (len(x) >= 4 and len(y) >= 4 and (x in y or y in x)))
    out = {}
    for r in rumours:
        g = NEWS_GROUP.get(r["kind"])
        if not g or r["state"] != "open" or r["stage"] not in ("rumour", "reported", "agreed") or not r["key"]:
            continue
        b = base.get(r["key"])
        if not b or b[0] is None or b[1] is None or not any(same(r["fr"], t) for t in teams_of(r["key"])):
            continue
        tab = sh["low"] if r["q"] == "low" else sh["shift"]
        p6 = round(100 * sig(logit(b[0] / 100) + tab["p6"][g]))
        p12 = max(p6, round(100 * sig(logit(b[1] / 100) + tab["p12"][g])))
        if p6 <= b[0]:
            continue
        if r["key"] not in out or p6 > out[r["key"]][0]:
            out[r["key"]] = [p6, p12, g, r["q"], r["said"], r["who"], r["out"], r["src"]]
    return out
