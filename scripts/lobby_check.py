#!/usr/bin/env python3
"""How strong are the lobbies pros get on FACEIT, before and after FACEIT changed its matchmaking for top players?
FACEIT said on 30 Dec 2026 that it had, not from which day, so this shows every day and several places to split.

Run by hand: Fetch FACEIT data, mode "lobbies". Reads the last matches of the pros with the highest Elo whose account is
confirmed, each match once, and the Elo everyone in those matches has now (FACEIT doesn't give the Elo they had then).
Only averages are printed and nothing is saved. A player's figures show from MIN_N matches on each side."""
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from statistics import mean, median

import fetch_faceit as F

TOP = F._int_env("LOBBY_TOP", 70)
SINCE = os.environ.get("LOBBY_SINCE") or "2026-12-20"
SPLITS = (os.environ.get("LOBBY_SPLITS") or "2026-12-28T00,2026-12-29T00,2026-12-29T18,2026-12-30T00").split(",")
MIN_N = 5
CET = timezone(timedelta(hours=1))
SURE = ("liquipedia", "steam", "hand")


def when(v) -> float | None:
    """Seconds, from milliseconds, seconds or a date in text."""
    try:
        t = float(v)
        return t / 1000 if t > 1e12 else t
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def at(text: str) -> float:
    return datetime.fromisoformat(text if "T" in text else text + "T00").replace(tzinfo=CET).timestamp()


def who(rows: list, top: int) -> dict:
    """{FACEIT id: nickname} of the pros with the highest Elo this season, confirmed accounts only."""
    pros = [r for r in rows if r[3] == "pool" and r[9] and r[11] and r[23] in SURE and not (len(r) > 27 and r[27])
            and (r[20] or "") >= SINCE]
    return {r[9]: r[0] for r in sorted(pros, key=lambda r: -r[11])[:top]}


def read(client, people: dict) -> tuple[list, dict]:
    """([(player, time, match, won, kills, deaths, ADR)], {match: the match}); stops cleanly when FACEIT says so."""
    played, matches = [], {}
    try:
        for pid in people:
            o = client.get(f"/players/{pid}/games/{F.GAME}/stats", {"offset": 0, "limit": 100})
            for it in (o or {}).get("items") or []:
                s = it.get("stats") or {}
                t = when(s.get("Match Finished At") or s.get("Created At"))
                if t and t >= at(SINCE) and s.get("Match Id"):
                    played.append((pid, t, s["Match Id"], str(s.get("Result")) == "1", F.num(s.get("Kills")) or 0,
                                   F.num(s.get("Deaths")) or 0, F.num(s.get("ADR"))))
        # the newest first, so that a run that stops early has both sides of the change
        for mid in dict.fromkeys(p[2] for p in sorted(played, key=lambda p: -p[1])):
            matches[mid] = client.get(f"/matches/{mid}") or {}
    except (F.BudgetSpent, F.RateLimited) as e:
        print(f"Stopped early: {type(e).__name__}")
    return played, matches


def lobby_elos(client, matches: dict) -> dict:
    elo = {}
    ids = dict.fromkeys(pl["player_id"] for m in matches.values() for t in (m.get("teams") or {}).values()
                        for pl in t.get("roster") or [] if pl.get("player_id"))
    try:
        for pid in ids:
            p = F.parse_player(client.get(f"/players/{pid}"))
            if p and p["elo"]:
                elo[pid] = p["elo"]
    except (F.BudgetSpent, F.RateLimited) as e:
        print(f"Stopped early: {type(e).__name__}, {len(elo)} of {len(ids)} players' Elo")
    return elo


def table(played: list, matches: dict, elo: dict) -> list:
    """One row per player and matchmaking match."""
    out = []
    for pid, t, mid, won, k, d, adr in played:
        m = matches.get(mid) or {}
        if m.get("competition_type") != "matchmaking":
            continue
        own, opp = F.match_ratings(m, {pid}).get(pid, (None, None))
        five = [elo.get(pl.get("player_id")) for x in (m.get("teams") or {}).values() for pl in x.get("roster") or []]
        full = len(five) == 10 and all(five)
        out.append({"p": pid, "t": t, "m": mid, "won": won, "k": k, "d": d, "adr": adr, "own": own, "opp": opp,
                    "low": min(five) if full else None, "gap": max(five) - min(five) if full else None,
                    "q": m.get("competition_name") or ""})
    return out


def line(rows: list) -> dict:
    av = lambda key, f=mean: round(f([r[key] for r in rows if r[key] is not None])) if any(r[key] is not None for r in rows) else None
    d = sum(r["d"] for r in rows)
    return {"n": len(rows), "opp": av("opp"), "own": av("own"), "low": av("low", median), "gap": av("gap", median),
            "win": round(100 * mean(r["won"] for r in rows)), "kd": round(sum(r["k"] for r in rows) / d, 2) if d else None, "adr": av("adr")}


def report(rows: list, people: dict) -> dict:
    """Per day over everyone, each match once; then before and after each split, for everyone and per player."""
    once, days = {r["m"]: r for r in rows}, defaultdict(list)
    for r in once.values():
        days[datetime.fromtimestamp(r["t"], CET).strftime("%Y-%m-%d")].append(r)
    out = {"days": {d: {k: v for k, v in line(x).items() if k in ("n", "opp", "own", "low", "gap")} for d, x in sorted(days.items())},
           "queues": dict(Counter(r["q"] for r in once.values()).most_common(8)), "splits": {}}
    for s in SPLITS:
        cut, got = at(s), {}
        for pid, nick in people.items():
            a, b = [r for r in rows if r["p"] == pid and r["t"] < cut], [r for r in rows if r["p"] == pid and r["t"] >= cut]
            if min(len(a), len(b)) >= MIN_N:
                got[nick] = [line(a), line(b)]
        a, b = [r for r in rows if r["t"] < cut], [r for r in rows if r["t"] >= cut]
        out["splits"][s] = {"all": [line(a) if a else None, line(b) if b else None], "players": got}
    return out


def main() -> None:
    key = os.environ.get("FACEIT_API_KEY", "").strip()
    if not key:
        sys.exit("FACEIT_API_KEY is not set.")
    client = F.Client(key, F.MAX_REQUESTS)
    people = who(json.loads((F.ROOT / "map" / "radar.json").read_text(encoding="utf-8"))["rows"], TOP)
    played, matches = read(client, people)
    elo = lobby_elos(client, matches)
    rows = table(played, matches, elo)
    rep = report(rows, people)
    print(f"{len(people)} players, {len(played)} matches played, {len(rows)} in matchmaking, {client.calls} calls, errors {dict(client.errors)}")
    for d, x in rep["days"].items():
        print("day", d, json.dumps(x))
    print("queues", json.dumps(rep["queues"], ensure_ascii=False))
    for s, x in rep["splits"].items():
        print("split", s, "all", json.dumps(x["all"]))
        for nick, ab in x["players"].items():
            print("split", s, nick, json.dumps(ab, ensure_ascii=False))


if __name__ == "__main__":
    main()
