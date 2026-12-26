"""Which list each player is in on the Players page, and what the lists need from Valve's ranked matches (25 Dec 2026).

Tim: one database, three ways to look at it. A player can be in more than one.
  Pros       on a team in Valve's top 150, or 5+ ranked matches for one in the last 6 months, or 20+ ranked matches for any team
  Low tier   has a team career, and the team (or the last one) is outside the top 100, or isn't a pro by the rule above
  Prospects  only known from FACEIT
Someone we know from Liquipedia but not from the pro pool is in Low tier.

Reads what the build has already written (map/data.json, extra.json, careers.json, radar.json) and data/valve/vrs.json.gz, and
writes map/lists.json. No FACEIT figures go in, so it can be run by itself and committed: python scripts/build_lists.py

It also takes out a namesake's matches. Valve's lineups only have nicknames: the French "rain" on aAa played while the Norwegian
rain was on 100 Thieves, and the results of both ended up on one profile.
"""
from __future__ import annotations

import bisect
import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from accounts import own_word, plain
from build_results import load_vrs, team_key

ROOT = Path(__file__).resolve().parent.parent
PRO_RANK = 150       # Pros: the team is at least this high
PRO_MIN = 5          # ... or this many ranked matches in MONTHS for such a team
PRO_ANY = 20         # ... or this many for any team
LOW_RANK = 100        # Low tier: the team is below this
MONTHS = 6
OVERLAP = 21         # days on two teams at once before one of them is someone else's
MIXED = ["ru ua by kz uz kg md am az ge", "rs ba hr mk me si al xk bg", "dk se no fi", "us ca"]      # countries that often share teams
FOREIGN = 5          # ranked matches with a team from somewhere else before they can be another person's
MAYBE = 5            # ranked matches under a prospect's nickname before we ask whether it's them


def ranks(vrs):
    """(snapshot dates, for each: team key -> best rank)"""
    out = []
    for d in vrs["snapshots"]:
        r = {}
        for rank, _, team, _ in vrs["standings"][d]:
            k = team_key(team)
            r[k] = min(rank, r.get(k, 9999))
        out.append(r)
    return vrs["snapshots"], out


def kin(cc):
    return next((m for m in MIXED if cc and cc in m.split()), cc)


def same_team(a: str, b: str) -> bool:
    a, b = team_key(a), team_key(b)
    return a == b or min(len(a), len(b)) >= 4 and (a in b or b in a)


def namesakes(spells, career, own=lambda i: False) -> set[int]:
    """Indexes of the spells that are someone else's: on another team for weeks while playing for one Liquipedia has him on.
    own(index) = he does belong there: a national team, a mix with teammates."""
    on = [any(same_team(s[0], c[0]) for c in career) for s in spells]
    out = set()
    for i, s in enumerate(spells):
        if on[i] or own(i):
            continue
        for j, t in enumerate(spells):
            if j == i or not on[j] or t[3] <= s[3]:
                continue
            lo, hi = max(s[1], t[1]), min(s[2], t[2])
            if lo < hi and (date.fromisoformat(hi) - date.fromisoformat(lo)).days >= OVERLAP:
                out.add(i)
    return out


def strangers(n, spells, career, crew, land, accounts) -> tuple[set[int], str]:
    """Spells that belong to another person with the same nickname, and that person's FACEIT account (26 Dec 2026: nbl, an
    Argentine coach, had Enjoy's matches, played by a Russian nbl). Valve's lineups only have nicknames, so it takes all of this:
    Liquipedia doesn't have him on the team, everyone else we know there is from one other part of the world, nobody from his
    other teams was there, and exactly one account with the nickname is from that part of the world. Without the account it's
    usually a real move abroad (stadodo, CRUC1AL), so nothing is done."""
    odd = {}
    for i, t in enumerate(spells):
        lands = [kin(land[x]) for x in crew[i] if x in land]
        if any(same_team(t[0], c[0]) for c in career) or len(lands) < 3 or kin(n[1]) in lands:
            continue
        top, k = Counter(lands).most_common(1)[0]
        if k >= max(3, .75 * len(lands)):
            odd[i] = top
    for top in dict.fromkeys(odd.values()):
        its = {i for i, x in odd.items() if x == top}
        pids = [p for p, cc in accounts if kin(cc) == top]
        rest = set().union(*(crew[i] for i in range(len(spells)) if i not in its), set())
        if len(pids) == 1 and sum(spells[i][3] for i in its) >= FOREIGN and not any(crew[i] & rest for i in its):
            return its, pids[0]
    return set(), ""


def same_people(nodes, rows, league, key_of):
    """Accounts among the prospects that belong to someone we already have (26 Dec 2026: motya of Young TigeRES was also a
    prospect, motya- with China's flag, so the same player could be put in a lineup twice).

    same: FACEIT id -> [key, how], joined on the page.
      name   the only account with the nickname once signs are ignored, and the player's own country: 290 of 290 right among
             those whose account Liquipedia has
      team   the nickname is alike, and the account plays league matches on FACEIT for the player's team
    twin: FACEIT id -> [key, why], only said. A nickname with another flag was wrong 18 times of 18, so by itself it's never
    enough: name = and the flag says nothing or the nickname is no ordinary word; team = the only one on the player's FACEIT team
    we can't place, when the player is the only one there without an account."""
    P, teams = league.get("p") or {}, league.get("teams") or []
    own = {n[22][0]: i for i, n in enumerate(nodes) if len(n) > 22 and n[22]}
    acc = {r[9]: (r[10] or r[0], r[1], r[13]) for r in rows if r[9] and r[3] == "none"}
    side = lambda pid: v[8] if (v := P.get(pid)) and len(v) > 8 and v[8] >= 0 and teams[v[8]][0] else None
    by_name, all_names, people = defaultdict(list), Counter(), Counter(plain(n[0]) for n in nodes) + Counter(plain(r[0]) for r in rows if r[3] == "lp")
    for r in rows:
        if r[9]:
            for k in {plain(r[0]), plain(r[10] or r[0])}:
                all_names[k] += 1
    also = {r[9]: {plain(r[0]), plain(r[10] or r[0])} for r in rows if r[9] and r[3] == "none"}      # the name now and the one in the rankings (roxesz-, noviy_palec)
    for pid, names in also.items():
        for k in names:
            by_name[k].append(pid)
    here, squad, on = defaultdict(list), defaultdict(list), defaultdict(Counter)
    for pid in acc:
        if side(pid) is not None:
            here[side(pid)].append(pid)
    for i, n in enumerate(nodes):
        if n[7] in ("signed", "benched") and n[8]:
            squad[n[8]].append(i)
            if n[22] and side(n[22][0]) is not None:
                on[n[8]][side(n[22][0])] += 1
    same, twin = {}, {}
    for i, n in enumerate(nodes):
        if n[7] in ("staff", "retired"):
            continue
        k, has = plain(n[0]), bool(n[22])
        its = {t for t, c in on[n[8]].items() if c >= 2} | {t for t in here if same_team(teams[t][0], n[8])} if n[8] and n[7] in ("signed", "benched") else set()
        near = by_name.get(k, []) if len(k) >= 3 else []
        there = [p for p in near if side(p) in its]
        if not there and len(k) >= 4:        # xKacpersky and kacpersky
            there = [p for t in its for p in here[t] if any(SequenceMatcher(None, x, k).ratio() >= .8 or len(k) >= 5 and k in x for x in also[p])]
        if len(there) == 1:
            (twin if has else same)[there[0]] = [key_of(n), "team"]
            continue
        if has:
            continue
        home = [p for p in near if acc[p][1] == n[1]]
        if len(home) == 1 and all_names[k] == 1 and people[k] == 1 and n[18] in ("lp", "lookup"):
            same[home[0]] = [key_of(n), "name"]
            continue
        # someone who plays league matches for another team is someone else, when we know where the player's team plays
        near = [p for p in near if not (its and side(p) is not None)]
        if len(near) == 1 and all_names[k] == 1 and people[k] == 1 and (n[1] == "xx" or acc[near[0]][1] == "cn" and acc[near[0]][2] != "SEA" or own_word(acc[near[0]][0].strip("-_"))):
            twin[near[0]] = [key_of(n), "name"]
    for team, L in squad.items():
        lone = [i for i in L if not nodes[i][22] and key_of(nodes[i]) not in {v[0] for v in same.values()}]
        for t, c in on[team].items():
            left = [p for p in here[t] if p not in same]
            if c >= 3 and len(lone) == 1 and len(left) == 1 and left[0] not in twin:
                twin[left[0]] = [key_of(nodes[lone[0]]), "team"]
    return same, twin


def matches_of(spells, by_team, nicks):
    """[(day, team, opponent, won, opponent's rank)] of these spells, and the names used in the lineups."""
    out, used = [], set()
    for team, a, b, n, *_ in spells:
        ms = [m for m in by_team.get(team_key(team), []) if a <= m[0] <= b]
        # the name with exactly as many matches there as the spell: the player's own first, he may have changed it since
        c = Counter(x for m in ms for x in m[4])
        mine = next((x for x in nicks if c.get(x) == n), None) or next((x for x in nicks if c.get(x)), None)
        if not mine:
            # (dev1ce plays as device: the most alike of those with as many matches)
            like = max(((SequenceMatcher(None, x, nicks[0]).ratio(), x) for x, k in c.items() if k == n), default=(0, ""))
            mine = like[1] if like[0] >= 0.6 else None
        if mine:
            used.add((team_key(team), mine))
            out += [(m[0], team, m[1], m[2], m[3]) for m in ms if mine in m[4]]
    return sorted(out), used


def build_lists(root: Path = ROOT) -> dict:
    read = lambda f: json.loads((root / "map" / f).read_text(encoding="utf-8"))
    nodes, extra, careers, rows = read("data.json")["nodes"], read("extra.json"), read("careers.json")["p"], read("radar.json")["rows"]
    vrs = load_vrs(root)
    snaps, rk = ranks(vrs)
    at = lambda team, day: rk[max(bisect.bisect_right(snaps, day) - 1, 0)].get(team_key(team), 9999)
    now = lambda team: rk[-1].get(team_key(team))
    by_team = defaultdict(list)
    for day, team, opp, won, lineup, opp_rank in vrs["matches"]:
        by_team[team_key(team)].append((day, opp, won, opp_rank, {x.lower() for x in lineup}))
    newest = date.fromisoformat(max(m[0] for m in vrs["matches"]))
    half, year = (newest - timedelta(days=183)).isoformat(), (newest - timedelta(days=365)).isoformat()

    nick_n = Counter(n[0].lower() for n in nodes)
    land = {n[0].lower(): n[1] for n in nodes if nick_n[n[0].lower()] == 1 and n[1] != "xx"}      # nickname -> country

    league = read("league.json") if (root / "map" / "league.json").exists() else {}
    who = {r[9]: [r[0], r[1]] for r in rows if r[9]}
    named = defaultdict(list)                # plain nickname -> prospects' accounts
    for r in rows:
        if r[3] == "none" and r[9]:
            named[plain(r[10] or r[0])].append((r[9], r[1]))
    p, fix, split, taken, mates, count = {}, {}, {}, set(), defaultdict(Counter), Counter()
    for n in nodes:
        key = n[14] or f"{n[0]}|{n[1]}"
        res, status, rank = n[23] or [], n[7], (extra["p"].get(key) or [None])[0]
        spells = res[8] if len(res) > 8 else []
        nicks = [n[0].lower(), key.replace("_", " ").lower()]
        crew = [{x for m in by_team.get(team_key(t[0]), []) if t[1] <= m[0] <= t[2] for x in m[4]} - set(nicks) for t in spells]
        stints = (careers.get(key) or {}).get("s") or []
        sure = [any(same_team(t[0], c[0]) for c in stints) for t in spells]
        # someone from a team we know he was on is there too, or someone who plays with his countrymen
        own = lambda i: any(crew[i] & crew[j] for j in range(len(spells)) if j != i and sure[j]) or any(kin(land.get(x)) == kin(n[1]) for x in crew[i])
        drop = namesakes(spells, stints, own)
        its, pid = strangers(n, spells, stints, crew, land, named[plain(n[0])]) if n[14] and n[18] == "lp" else (set(), "")
        drop |= its
        ms, used = matches_of([s for i, s in enumerate(spells) if i not in drop], by_team, nicks)
        taken |= used
        for team, _ in used:
            mates[team][n[1]] += 1
        if drop:                             # the profile's totals without them: [the first eight numbers, which spells to leave out, those teams]
            gone = matches_of([spells[i] for i in drop], by_team, nicks)[0]
            rec = lambda L: [len(L), sum(m[3] for m in L), sum(0 < m[4] <= 30 for m in L), sum(m[3] for m in L if 0 < m[4] <= 30)]
            fix[key] = [[a - b for a, b in zip(res[:8], rec(gone) + rec([m for m in gone if m[0] >= year]))], sorted(drop), sorted({spells[i][0] for i in drop} - {t[0] for i, t in enumerate(spells) if i not in drop})]
        six = [m for m in ms if m[0] >= half]
        # a team that changed its name (ENCE, ex-ENCE) counts with its rank now when that's better
        top = sum(min(at(m[1], m[0]), now(m[1]) or 9999) <= PRO_RANK for m in six)
        last = now(ms[-1][1]) if ms and not rank else None
        pro = bool(rank and rank <= PRO_RANK) or top >= PRO_MIN or len(six) >= PRO_ANY
        level = rank or last
        low = not pro or not (level and level <= LOW_RANK)
        best = min((m for m in ms if m[0] >= year and m[3] and m[4] > 0), key=lambda m: (m[4], [-int(x) for x in m[0].split("-")]), default=None)
        p[key] = [pro + 2 * low, len(six), top, last or 0] + ([best[2], best[4], best[0]] if best else [])
        if pid:                              # the other person gets them: team, rank now, matches; and what's left here
            gs = [spells[i] for i in sorted(its)]
            gm = matches_of(gs, by_team, nicks)[0]
            hy = [m for m in gm if m[0] >= half]
            gt = sum(min(at(m[1], m[0]), now(m[1]) or 9999) <= PRO_RANK for m in hy)
            team = max(gs, key=lambda t: t[2])
            r, on = now(team[0]), (newest - date.fromisoformat(team[2])).days <= 90
            gb = min((m for m in gm if m[0] >= year and m[3] and m[4] > 0), key=lambda m: (m[4], m[0]), default=None)
            gp = bool(on and r and r <= PRO_RANK) or gt >= PRO_MIN or len(hy) >= PRO_ANY
            split[pid] = [key, team[0], (r or 0) if on else 0, 1 if on else 0,
                          [gp + 2 * (not gp or not (r and r <= LOW_RANK)), len(hy), gt, 0 if on else r or 0] + ([gb[2], gb[4], gb[0]] if gb else []),
                          rec(gm) + rec([m for m in gm if m[0] >= year]) + [gs]] + who[pid]      # nickname and country too: Pros opens before the FACEIT data is in
            kept = [t for i, t in enumerate(spells) if i not in drop]
            c = careers.get(key) or {}
            best = min(((x[1], c["t"][x[2]], x[0]) for x in c.get("r") or [] if any(same_team(c["t"][x[2]], t[0]) for t in kept)), default=None)
            last_t = max(kept, key=lambda t: t[2], default=None)
            fix[key] += [[last_t[0] if last_t else "", last_t[2] if last_t else "", list(best) if best else [0, "", ""]]]
        if status not in ("staff", "retired"):
            count["pros"] += pro; count["low tier"] += low; count["both"] += pro and low

    # Prospects whose nickname has played ranked matches that aren't anyone's we know: probably the same person, but a
    # nickname is no proof, so they're only listed for someone to look at, never joined
    known = Counter(n[0].lower() for n in nodes) + Counter(r[0].lower() for r in rows if r[3] == "lp")
    names = Counter((r[10] or r[0]).lower() for r in rows if r[3] == "none")
    seen = defaultdict(list)
    for day, team, opp, won, lineup, _ in vrs["matches"]:
        if day >= year:
            for x in lineup:
                if (team_key(team), x.lower()) not in taken:
                    seen[x.lower()].append((day, team, x))
    maybe = {}
    for r in rows:
        nick = (r[10] or r[0]) if r[3] == "none" else ""
        ms = seen.get(nick.lower(), [])
        if len(ms) < MAYBE or known[nick.lower()] or names[nick.lower()] > 1:
            continue
        team, times = Counter(m[1] for m in ms).most_common(1)[0]
        home = mates[team_key(team)][r[1]] >= 2
        if times >= MAYBE and (home or own_word(nick) and any(m[2] == nick for m in ms)):
            maybe[r[9]] = [team, times, max(m[0] for m in ms if m[1] == team), 1 if home else 0]
            count["maybe"] += 1
    old = root / "map" / "lists.json"
    if not any(r[3] == "none" for r in rows) and old.exists():      # a build without FACEIT, on someone's own computer: keep what we had
        maybe = json.loads(old.read_text(encoding="utf-8")).get("maybe", {})
    count["low tier"] += sum(r[3] == "lp" for r in rows)
    count["prospects"] = sum(r[3] == "none" for r in rows)
    same, twin = same_people(nodes, rows, league, lambda n: n[14] or f"{n[0]}|{n[1]}")
    same, twin = ({k: v for k, v in d.items() if k not in split} for d in (same, twin))
    maybe = {k: v for k, v in maybe.items() if k not in same and k not in split}
    out = {"to": newest.isoformat(), "rules": [PRO_RANK, PRO_MIN, PRO_ANY, LOW_RANK, MONTHS], "p": p, "fix": fix, "maybe": maybe, "split": split, "same": same, "twin": twin}
    (root / "map" / "lists.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Player lists: {count['pros']:,} pros, {count['low tier']:,} low tier ({count['both']:,} in both), {count['prospects']:,} prospects, "
          f"{count['maybe']} of them with a nickname from ranked matches. {len(fix)} players had a namesake's matches, "
          f"{len(split)} of them given to the other person. {len(same)} prospects are someone we have ({sum(v[1] == 'team' for v in same.values())} by their FACEIT team), {len(twin)} might be")
    return out


if __name__ == "__main__":
    build_lists()
