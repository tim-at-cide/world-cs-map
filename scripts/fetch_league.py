#!/usr/bin/env python3
"""Leagues and team matches on FACEIT, kept apart from pugs (25 Dec 2026, Tim: "start with league stats").

A trial on 110 players showed that they are two different things: the same player has about 7 ADR less in leagues, and
the order between players hardly agrees (0.31). So they are counted by themselves, never averaged with pugs.

  league   ESEA seasons, ESL Challenger League cups, qualifiers and other team competitions: every match whose
           competition is a championship or a tournament
  pug      matchmaking, over the same months, only to compare with
  hub      FPL and other clubs: only how many

/players/{id}/games/cs2/stats gives 100 maps a call with a Competition Id on each. What an id is takes one call, once
(/matches/{id} of one of its matches). Per player only sums per competition are kept, never the matches, in
data/faceit/league.json.gz: that file lives in the Actions cache and is never committed (FACEIT's terms). What the page
shows is written to map/league.json. The next run only reads what has been played since.

Who first: pros and low tier (everyone on the map or on Liquipedia), then prospects by Elo, until MAX_REQUESTS or
MAX_MINUTES. Prints totals and the names of competitions, never players: the log is public.

  python scripts/fetch_league.py            needs FACEIT_API_KEY
  python scripts/fetch_league.py --build    only map/league.json, from what's been fetched (the workflow's mode "league rebuild")
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fetch_faceit import GAME, MULTI, BudgetSpent, Client, RateLimited, _int_env, load, num, save

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "map" / "league.json"
DAYS = 180                                        # how far back
SHOW = 10                                         # maps before any figure is shown; under 20 they're grey on the page
MAX_CALLS = _int_env("MAX_REQUESTS", 60000)
MAX_MINUTES = _int_env("MAX_MINUTES", 300)
SUMS = ("maps", "won", "rounds", "kills", "deaths", "multi", "hs")
# ESEA: "S59 EU Advanced Central - Regular Season". Highest first
ESEA = re.compile(r"^S\d+\s+(EU|NA|SA|OCE|AU|ASIA|AS|SEA|APAC|ME|CN)\w*\s+(Pro|Challenger|Advanced|Main|Intermediate|Entry|Open|Rookie)(?:\d+(?:-\d+)?)?\b", re.I)   # also "Open9-10", "Open10"
SEASON = re.compile(r"^S\d+\s+(EU|NA|SA|OCE|AU|ASIA|AS|SEA|APAC|ME|CN)\b", re.I)     # every ESEA match, the season finals too, which name no division
DIVS = ["Pro", "Challenger", "Advanced", "Main", "Intermediate", "Entry", "Open", "Rookie"]
# open to anyone at a low level, or not teams at all
CASUAL = re.compile(r"\d+\s*-\s*\d+\s*(lvl|level)|\b(lvl|level)s?\s*\d|amateur|normal competitive|beginner|1v1|2v2|wingman|aim ?map|^late night\b|\bdollars?\b|^(cs ?2 )?5 ?(x|v|vs) ?5\b", re.I)
ECL, QUALIFIER = re.compile(r"\bECL\b|challenger league", re.I), re.compile(r"qualif|\bLCQ\b|kvalifik|karsinta|\bquals?\b", re.I)


def kind(type_: str, name: str) -> str:
    t = (type_ or "").lower()
    if t == "matchmaking":
        return "pug"
    if t in ("championship", "tournament"):
        return "casual" if CASUAL.search(name or "") else "league"
    return "hub"


def division(name: str):
    """"S59 EU Advanced Central - Regular Season" -> ("EU", "Advanced"), None when it isn't ESEA."""
    m = ESEA.match((name or "").strip())
    return (m.group(1).upper(), m.group(2).capitalize()) if m else None


def sort_of(name: str) -> str:
    """What a league match is part of: ESEA, ECL (ESL Challenger League), Qualifiers or Cups."""
    n = (name or "").strip()
    return "ESEA" if SEASON.match(n) else "ECL" if ECL.search(n) else "Qualifiers" if QUALIFIER.search(n) else "Cups"


def when(s: dict) -> int:
    """The end of a match in ms."""
    v = num(s.get("Match Finished At")) or 0
    return int(v if v > 1e11 else v * 1000)


def add(sums: dict, cid: str, s: dict) -> bool:
    """One map into the player's sums for its competition."""
    rounds, adr = num(s.get("Rounds")), num(s.get("ADR"))
    if not rounds or "5v5" not in str(s.get("Game Mode") or "5v5").lower():
        return False
    c = sums.setdefault(cid, {"s": [0] * len(SUMS), "a": {}, "d": ""})
    k = num(s.get("Kills")) or 0
    row = [1, int(str(s.get("Result")) == "1"), rounds, k, num(s.get("Deaths")) or 0, sum(num(s.get(x)) or 0 for x in MULTI), num(s.get("Headshots")) or 0]
    c["s"] = [a + b for a, b in zip(c["s"], row)]
    if adr is not None:
        a = str(round(adr))
        c["a"][a] = c["a"].get(a, 0) + 1
    c["d"] = max(c["d"], datetime.fromtimestamp(when(s) / 1000, timezone.utc).date().isoformat())
    return True


def sides(m: dict) -> dict:
    """/matches/{id} -> {FACEIT id: (team id, team name)} for everyone in it."""
    out = {}
    for t in ((m or {}).get("teams") or {}).values():
        if isinstance(t, dict) and t.get("faction_id"):
            for x in t.get("roster") or []:
                if isinstance(x, dict) and x.get("player_id"):
                    out[x["player_id"]] = (t["faction_id"], (t.get("name") or "").strip())
    return out


def total(cs: list) -> dict | None:
    """The figures over some competitions, with the typical ADR as everywhere else: the median map's."""
    if not cs:
        return None
    t = dict(zip(SUMS, (sum(x) for x in zip(*(c["s"] for c in cs)))))
    adr = Counter()
    for c in cs:
        for a, n in c["a"].items():
            adr[int(a)] += n
    half, seen, mid = sum(adr.values()) / 2, 0, None
    for a in sorted(adr):
        seen += adr[a]
        if seen >= half:
            mid = a
            break
    r = t["rounds"]
    return {"n": t["maps"], "wr": round(100 * t["won"] / t["maps"]), "adr": mid, "kd": round(t["kills"] / max(1, t["deaths"]), 2),
            "kr": round(t["kills"] / r, 2), "mk": round(100 * t["multi"] / r, 1)}


def who() -> list[str]:
    """FACEIT ids: pros and low tier first, then prospects by Elo."""
    rows = json.loads((ROOT / "map" / "radar.json").read_text(encoding="utf-8"))["rows"]
    nodes = json.loads((ROOT / "map" / "data.json").read_text(encoding="utf-8"))["nodes"]
    first = [n[22][0] for n in nodes if len(n) > 22 and n[22] and n[7] not in ("staff", "retired")] + [r[9] for r in rows if r[3] == "lp" and r[9]]
    then = sorted((r for r in rows if r[3] == "none" and r[9]), key=lambda r: (len(r) > 27 and r[27] == 1, -(r[11] or 0)))
    return list(dict.fromkeys(first + [r[9] for r in then]))


def build(lg: dict, now: datetime) -> dict:
    since = (now - timedelta(days=DAYS)).date().isoformat()
    comp, out = lg["comps"], {}
    fig = lambda t: [t["wr"], t["adr"], t["kd"], t["kr"], t["mk"]] if t and t["n"] >= SHOW else []
    for pid, p in lg["players"].items():
        by, rest = {}, Counter()
        for cid, c in p["c"].items():
            if cid == "pug":
                by.setdefault("pug", []).append(c)
            elif cid in comp and c["d"] >= since:
                k = kind(*comp[cid])
                by.setdefault(k, []).append(c)
                if k == "league" and sort_of(comp[cid][1]) != "ESEA":
                    rest[sort_of(comp[cid][1])] += c["s"][0]
        L = total(by.get("league"))
        if not L:
            continue
        # the highest ESEA division with at least 3 maps in it, or the only one
        divs = Counter()
        for cid, c in p["c"].items():
            d = division(comp[cid][1]) if cid in comp and c["d"] >= since else None
            if d:
                divs[d] += c["s"][0]
        real = [d for d, n in divs.items() if n >= 3] or list(divs)
        top = min(real, key=lambda d: (DIVS.index(d[1]), -divs[d]), default=None)
        g = total(by.get("pug"))
        # all team matches together, whatever the competition (Tim, 26 Dec 2026: "basically players who have played legit games"). The same
        # player's ADR in ESEA and in the rest differs by 0 in the middle (715 players with 20+ maps of each), so nothing is lost by it
        out[pid] = [f"{top[0]} {top[1]}" if top else "", L["n"], L["n"] - sum(rest.values()), max(c["d"] for c in by["league"]), fig(L), g["n"] if g else 0, fig(g)]
        out[pid] += [rest.most_common(), (p.get("t") or [""])[0]]
    return out


def write(lg: dict, now: datetime) -> None:
    out = build(lg, now)
    # the first night on a branch starts from nothing (a cache made on another branch can't be read): figures for half the players never replace a whole file
    had = json.loads(OUT.read_text(encoding="utf-8")).get("read", 0) if OUT.exists() else 0
    if len(lg["players"]) < .9 * had:
        print(f"Only {len(lg['players']):,} players read so far, {had:,} in map/league.json: the file is left as it is until the rest are in.")
        return
    ids = sorted({v[8] for v in out.values()} - {""})
    teams, at = [lg.get("teams", {}).get(t) or ["", ""] for t in ids], {t: i for i, t in enumerate(ids)}
    for v in out.values():
        v[8] = at.get(v[8], -1)
    OUT.write_text(json.dumps({"updated": now.date().isoformat(), "days": DAYS, "divs": DIVS, "read": len(lg["players"]), "teams": teams,
                               # highest ESEA division or "", maps, of them in ESEA, last day, [won %, ADR, K/D, K/R, multi-kill rounds per 100] ([] under
                               # SHOW maps), pugs, the same for pugs, the maps that aren't ESEA: [[ECL, Qualifiers or Cups, maps], ...],
                               # the team they last played ESEA for (else any team match): place in teams, -1 when not known. teams: [name, last day]
                               "p": out}, separators=(",", ":")), encoding="utf-8")
    n = lambda k: sum(v[1] >= k for v in out.values())
    print(f"Leagues: {len(lg['players']):,} players read, {len(out):,} with team matches in {DAYS} days, {n(10):,} with 10+ maps, {n(20):,} with 20+. "
          f"Divisions: {dict(Counter(v[0] or (v[7][0][0] if v[7] else 'ESEA finals') for v in out.values()).most_common(30))}")
    print(f"Teams: {sum(v[8] >= 0 for v in out.values()):,} players on {len(teams):,} FACEIT teams")


def main() -> None:
    now = datetime.now(timezone.utc)
    lg = load("league", {"players": {}, "comps": {}})
    if "--build" in sys.argv:
        if not lg["players"]:
            sys.exit("No league data in the cache, so map/league.json is left as it is.")
        names(lg)
        return write(lg, now)
    key = os.environ.get("FACEIT_API_KEY", "").strip()
    if not key:
        sys.exit("FACEIT_API_KEY is not set.")
    client, began = Client(key, MAX_CALLS), time.monotonic()
    ids, S0, NOW = who(), int((now - timedelta(days=DAYS)).timestamp() * 1000), int(now.timestamp() * 1000)
    lg["players"] = {p: v for p, v in lg["players"].items() if p in set(ids)}        # who has left the site is forgotten
    order = sorted(ids, key=lambda p: p in lg["players"])                             # those never read first, in who()'s order
    count, told, why = Counter(), 0, "everyone is read"
    TM, whole, fresh = lg.setdefault("teams", {}), set(ids), (now - timedelta(days=90)).date().isoformat()
    # which match says most about someone's team: an ESEA one from the last 90 days, else the newest. t: [team id, day, ESEA]
    weight = lambda t: (bool(t[2]) and t[1] >= fresh, t[1]) if t else (False, "")

    def side(m, day, esea):
        """Notes the team of everyone we have in a match."""
        for pid, (tid, name) in sides(m).items():
            p = lg["players"].get(pid)
            if p is not None and pid in whole and weight(p.get("t")) < weight([tid, day, esea]):
                p["t"] = [tid, day, esea]
            if name and TM.get(tid, ["", ""])[1] <= day:
                TM[tid] = [name, day]

    def best(rows):
        """The match among these that says most about the player's team: [match id, day, ESEA]."""
        L = []
        for s in rows:
            a = lg["comps"].get(s.get("Competition Id") or "")
            if a and kind(*a) == "league" and s.get("Match Id"):
                L.append([s["Match Id"], datetime.fromtimestamp(when(s) / 1000, timezone.utc).date().isoformat(), int(sort_of(a[1]) == "ESEA")])
        return max(L, key=weight, default=None)

    def about(cid, mid):
        if cid not in lg["comps"]:
            m = client.get(f"/matches/{mid}") or {}
            count["competitions looked up"] += 1
            if not m.get("competition_type"):
                count["competitions without an answer"] += 1
                return None
            lg["comps"][cid] = [m["competition_type"], m.get("competition_name") or ""]
        return lg["comps"][cid]

    try:
        for i, pid in enumerate(order):
            if time.monotonic() - began > MAX_MINUTES * 60:
                why = "out of time"
                break
            old = lg["players"].get(pid) or {"to": S0, "c": {}}
            rows, to, errors = {}, NOW, sum(client.errors.values())
            for _ in range(15):                                                       # newest first, 100 maps at a time
                it = (client.get(f"/players/{pid}/games/{GAME}/stats", {"offset": 0, "limit": 100, "from": old["to"], "to": to}) or {}).get("items") or []
                low = to
                for x in it:
                    s = x.get("stats") or {}
                    t = when(s)
                    if t:
                        low = min(low, t)
                    if t > old["to"]:
                        rows[(s.get("Match Id"), str(s.get("Match Round")), s.get("Map"))] = s
                if len(it) < 100 or low >= to:
                    break
                to = low - 1
            if sum(client.errors.values()) > errors and not rows:
                count["no answer"] += 1
                continue                                                              # tried again next time
            c = {k: v for k, v in old["c"].items() if v["d"] >= (now - timedelta(days=DAYS)).date().isoformat()}
            for (mid, *_), s in rows.items():
                cid = s.get("Competition Id") or ""
                a = about(cid, mid) if cid else None
                if a:
                    add(c, "pug" if kind(*a) == "pug" else cid, s) and count.update([kind(*a)])
                else:
                    count["maps of an unknown competition"] += 1
            p = lg["players"][pid] = {"to": max([when(s) for s in rows.values()] + [old["to"]]), "c": c, "t": old.get("t"), "m": old.get("m"), "no": old.get("no")}
            b = best(rows.values())
            if b and max(weight(old.get("t")), weight(old.get("m"))) < weight(b):
                p["m"], p["no"] = b, 0
            count["players"] += 1
            if count["players"] - told >= 500:
                told = count["players"]
                save("league", lg)
                print(f"  {told:,} players, {client.calls:,} calls, {round((time.monotonic() - began) / 60)} minutes", flush=True)
        # which team: one match says it for everyone in it. Those read before 26 Dec 2026 have no match noted: find their newest one first
        for pid in ids:
            p = lg["players"].get(pid)
            if time.monotonic() - began > MAX_MINUTES * 60:
                why = "out of time"
                break
            if not p or p.get("no") or p.get("t") and not p.get("m"):
                continue
            b = p.get("m")
            if not b:
                days = [(sort_of(lg["comps"][cid][1]) == "ESEA", c["d"]) for cid, c in p["c"].items() if cid in lg["comps"] and kind(*lg["comps"][cid]) == "league"]
                if not days:
                    continue
                d = datetime.fromisoformat(max(days)[1]).replace(tzinfo=timezone.utc)
                ms = lambda t: int(t.timestamp() * 1000)
                it = (client.get(f"/players/{pid}/games/{GAME}/stats", {"offset": 0, "limit": 100, "from": ms(d - timedelta(days=1)), "to": ms(d + timedelta(days=2))}) or {}).get("items") or []
                b = best([x.get("stats") or {} for x in it])
                count["looked for a team match"] += 1
            if b and weight(p.get("t")) < weight(b):
                side(client.get(f"/matches/{b[0]}"), *b[1:])
                count["matches read for the teams"] += 1
            p["m"], p["no"] = None, int(not p.get("t"))                               # not asked for again until there's a new match
    except BudgetSpent:
        why = "the calls are used up"
    except RateLimited:
        why = "FACEIT says too many requests"
    save("league", lg)
    print(f"Stopped: {why}. {client.calls:,} calls, errors {dict(client.errors)}. {dict(count)}")
    names(lg)
    write(lg, now)


def names(lg: dict) -> None:
    """Which competitions there are, so the sorting can be checked: names of cups, not of people."""
    maps, ppl = Counter(), Counter()
    for p in lg["players"].values():
        for cid, c in p["c"].items():
            if cid in lg["comps"]:
                t, n = lg["comps"][cid]
                maps[(kind(t, n), n)] += c["s"][0]
                ppl[(kind(t, n), n)] += 1
    for k in ("league", "casual", "hub"):
        L = sorted((x for x in maps if x[0] == k), key=lambda x: -maps[x])
        print(f"\n{k}: {len(L)} competitions, {sum(maps[x] for x in L):,} maps")
        if k == "league":
            by = Counter()
            for x in L:
                by[sort_of(x[1])] += maps[x]
            print(f"  {dict(by)}")
        for x in L[:500 if k == "league" else 60]:
            print(f"  {maps[x]:6} maps {ppl[x]:5} players  {x[1][:90]}{'  = ' + (' '.join(division(x[1]) or ()) or sort_of(x[1])) if k == 'league' else ''}")


if __name__ == "__main__":
    main()
