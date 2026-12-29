"""Which list each player is in on the Players page, and what the lists need from Valve's ranked matches (25 Dec 2026).

Tim: one database, three ways to look at it. A player can be in more than one.
  Pros       on a team in Valve's top 150, or 5+ ranked matches for one in the last 6 months, or 20+ ranked matches for any team
  Low tier   has a team career, and the team (or the last one) is outside the top 100, or isn't a pro by the rule above
  Prospects  only known from FACEIT
Someone we know from Liquipedia but not from the pro pool is in Low tier.

Reads what the build has already written (map/data.json, extra.json, careers.json, radar.json) and data/valve/vrs.json.gz, and
writes map/lists.json. No FACEIT figures go in, so it can be run by itself and committed: python scripts/build_lists.py
Also map/groups.json, the matches teammates have played together (Duos & trios), and map/prospects.json, the first of radar.json's prospects, which the page shows while the rest loads.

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

from accounts import PART, by_hand, own_word, plain
from build_results import load_vrs, team_key, team_results

ROOT = Path(__file__).resolve().parent.parent
PRO_RANK = 150       # Pros: the team is at least this high
PRO_MIN = 5          # ... or this many ranked matches in MONTHS for such a team
PRO_ANY = 20         # ... or this many for any team
LOW_RANK = 100        # Low tier: the team is below this
MONTHS = 6
OVERLAP = 21         # days on two teams at once before one of them is someone else's
MIXED = ["ru ua by kz uz kg md am az ge", "rs ba hr mk me si al xk bg", "dk se no fi", "us ca"]      # countries that often share teams
FOREIGN = 5          # ranked matches with a team from somewhere else before they can be another person's
ON_MAPS, ON_DAYS = 5, 90        # a prospect is on a team of ours: league maps in 180 days, and how lately
FIRST = 100          # prospects in map/prospects.json, which the page shows while radar.json loads: a phone's first page of the list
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


def same_people(nodes, rows, league, key_of, part_of=None, skip=()):
    """Accounts among the prospects that belong to someone we already have, and prospects who play for a team we have
    (26 Dec 2026: motya of Young TigeRES was also a prospect, motya- with China's flag, so the same player could be put in a
    lineup twice. Tim: "better to merge them: might be the same").

    same: FACEIT id -> [key, how]. Only for players without an account.
      league  the nickname is alike once signs are ignored, and the account plays league matches on FACEIT for the player's
              team: with a teammate we know, or with another one found the same way (petroWUR and f0rtuna of SNITKO are both on
              REVENIX). Proof enough. What the team is called there says little (Tim), who is on it says a lot
      name    the only account with the nickname, and nothing speaks against it; or the only one we can't place on the player's
              FACEIT team, when the player is the only one there without an account. Shown as not confirmed
    Never when the account plays in another part of the world than the player's country (kenny of KODEX, a Czech account), or when
    the player's team plays somewhere else on FACEIT.

    skip: keys of players who are never joined with anyone (they asked to be left out).

    on: FACEIT id -> team. Two or more players we have play league matches in the same FACEIT team: the prospect is on theirs."""
    P, teams, part_of = league.get("p") or {}, league.get("teams") or [], part_of or {}
    place = lambda v: [n for n in nodes if n[8] == v]
    acc = {r[9]: ({plain(r[0]), plain(r[10] or r[0])}, r[1], r[13]) for r in rows if r[9] and r[3] == "none"}      # both the name now and the one in the rankings
    raw = {r[9]: (r[0], r[10] or r[0]) for r in rows if r[9]}
    side = lambda pid: v[8] if (v := P.get(pid)) and len(v) > 8 and v[8] >= 0 else None
    by_name, count, here = defaultdict(list), Counter(), defaultdict(list)
    people = Counter(plain(n[0]) for n in nodes) + Counter(plain(r[0]) for r in rows if r[3] == "lp")
    for r in rows:
        if r[9]:
            for k in {plain(r[0]), plain(r[10] or r[0])}:
                count[k] += 1
    for pid, (names, *_) in acc.items():
        for k in names:
            by_name[k].append(pid)
        if side(pid) is not None:
            here[side(pid)].append(pid)
    playing = lambda n: n[7] in ("signed", "benched") and bool(n[8])
    of = {i: n[22][0] for i, n in enumerate(nodes) if n[22]}               # player -> account
    lone = [i for i, n in enumerate(nodes) if not n[22] and key_of(n) not in skip and n[7] not in ("staff", "retired") and len(plain(n[0])) >= 3]
    same, used = {}, set()

    def squads():
        on = defaultdict(Counter)                                          # team -> FACEIT team -> how many of ours
        for i, pid in of.items():
            if nodes[i][7] not in ("staff", "retired") and nodes[i][8] and side(pid) is not None:
                on[nodes[i][8]][side(pid)] += 1
        return on

    def join(i, pid, how):
        same[pid], of[i] = [key_of(nodes[i]), how], pid
        used.add(pid)

    # by who they play with, again and again until nothing more is found: everyone found makes the next one surer
    while True:
        on, new = squads(), []
        maybe = {i: [p for p in by_name[plain(nodes[i][0])] if p not in used] for i in lone if i not in of and nodes[i][8]}
        pairs = Counter((nodes[i][8], side(p)) for i, L in maybe.items() for p in L if side(p) is not None)
        for i, L in maybe.items():
            n, k = nodes[i], plain(nodes[i][0])
            there = [p for p in L if side(p) is not None and on[n[8]][side(p)] + pairs[(n[8], side(p))] >= 2]
            if not there and playing(n):
                own = {t for t, c in on[n[8]].items() if c >= 2} | {t for t in here if same_team(teams[t][0], n[8])}
                there = [p for p in L if side(p) in own]
                if not there:                                               # xKacpersky and kacpersky, Swem105 and Swem, MoleAra and Moroara
                    there = [p for t in own for p in here[t] if p not in used and any(SequenceMatcher(None, x, k).ratio() >= (.7 if len(k) >= 6 else .8) and len(k) >= 4 or len(k) >= 5 and k in x or x.startswith(k) for x in acc[p][0])]
            if len(there) == 1:
                new.append((i, there[0]))
        new = [(i, p) for i, p in new if sum(p == q for _, q in new) == 1]
        for i, p in new:
            join(i, p, "league")
        if not new:
            break
    # by the nickname alone
    on = squads()
    for i in lone:
        n, k = nodes[i], plain(nodes[i][0])
        L = [p for p in by_name[k] if p not in used]
        if i in of or len(L) != 1 or count[k] != 1 or people[k] != 1:
            continue
        home, there = part_of.get(n[1]), PART.get(acc[L[0]][2])
        known = {t for t, c in on[n[8]].items() if c >= 2} if n[8] else set()
        # another flag than the player's: a common nickname (Lewis, rulz) is somebody else then
        if n[1] not in ("xx", acc[L[0]][1]) and acc[L[0]][1] != "cn" and not any(own_word(x.strip("-_")) for x in raw[L[0]]):
            continue
        if n[1] != "xx" and acc[L[0]][1] != n[1] and home is not None and there is not None and home != there or known and side(L[0]) is not None and side(L[0]) not in known:
            continue
        join(i, L[0], "name")
    # the last one missing on both sides
    on = squads()
    for team in {nodes[i][8] for i in lone if i not in of and playing(nodes[i])}:
        miss = [i for i in lone if i not in of and playing(nodes[i]) and nodes[i][8] == team]
        for t, c in on[team].items():
            left = [p for p in here[t] if p not in used]
            if c >= 3 and len(miss) == 1 and len(left) == 1 and miss[0] not in of:
                join(miss[0], left[0], "name")

    # prospects on a team of ours
    on, mates, out = squads(), defaultdict(Counter), {}
    for team, c in on.items():
        for t, k in c.items():
            mates[t][team] = k
    newest = max((v[3] for v in P.values()), default="")
    for pid in acc:
        v, t = P.get(pid), side(pid)
        if pid in used or t is None or v[1] < ON_MAPS or not mates[t] or (date.fromisoformat(newest) - date.fromisoformat(min(v[3], teams[t][1]))).days > ON_DAYS:
            continue
        (team, k), *rest = mates[t].most_common(2)
        if k >= 2 and not (rest and rest[0][1] == k) and any(playing(n) for n in place(team)):
            out[pid] = team
    return same, out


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


def together(nodes, played, key_of, year, skip=(), names=None, table=(), before=()) -> dict:
    """Ranked matches that players who are on a team together now have played in the same lineup, for Duos & trios (29 Dec 2026).

    team -> [[keys], [[who, matches, matches in 12 months, won, against the top 30, won], ...]]. Each match is counted once, under
    everyone of them who played it: who is a number with bit i set for the i-th key. So a duo's matches are the rows with both bits
    set, a trio's those with all three. Whatever team it was for: they may have moved together.

    Third in each team: the rosters in Valve's newest table with three of them or more, [who, rank, points]: what a trio can take along.
    names: key -> the player's names in Valve's lineups; table: that table's rows [rank, points, team, roster].
    before: the rosters in the tables of the six months before. Valve lists the five who played the latest match, so someone a stand-in
    played for is missing there (apEX of Vitality, jL in the tables of November and December 2026): whoever was in an older roster that has three
    of today's five, and is on the team now and not benched, counts as one of them."""
    squads, out, names, playing = defaultdict(list), {}, names or {}, {key_of(n) for n in nodes if n[7] == "signed"}
    old = [{x.lower() for x in roster} for roster in before]
    rosters = [(rank, points, r, r.union(*(o for o in old if len(o & r) >= 3))) for rank, points, r in ((a, b, {x.lower() for x in c}) for a, b, _, c in table)]
    for n in nodes:
        if n[8] and n[7] in ("signed", "benched") and key_of(n) not in skip:
            squads[n[8]].append(key_of(n))
    for team, keys in squads.items():
        if len(keys) < 2:
            continue
        lineup = defaultdict(int)
        for i, k in enumerate(keys):
            for m, times in Counter((m[0], team_key(m[1]), *m[2:]) for m in played.get(k, [])).items():
                for j in range(times):       # the same teams, twice in a day, with the same result
                    lineup[(*m, j)] |= 1 << i
        rows = defaultdict(lambda: [0] * 5)
        for (day, _, _, won, rank, _), who in lineup.items():
            if who & (who - 1):              # two of them or more
                new, top = day >= year, day >= year and 0 < rank <= 30
                for i, x in enumerate((1, new, new and won, top, top and won)):
                    rows[who][i] += int(x)
        bits = lambda r, wide=frozenset(): sum(1 << i for i, k in enumerate(keys) if names.get(k, set()) & (wide if wide and k in playing else r))
        ranked = [[bits(r, wide), rank, points] for rank, points, r, wide in rosters if bits(r).bit_count() >= 3]
        out[team] = [keys, [[who, *r] for who, r in sorted(rows.items())], ranked]
    return out


def valve_only(hand, nodes, who, vrs, key_of):
    """Prospects a person has confirmed as someone in Valve's lineups who isn't on the map (29 Dec 2026: MaLLiC of TTG is -MaLLiC- on
    FACEIT): rows in data/accounts.csv with the page "valve:<nickname>". (results, same): FACEIT id -> (nickname, team results as in data.json, HLTV page),
    and FACEIT id -> [key, "hand"] once the player has come onto the map, so nobody is there twice.
    who: the accounts it can be about: not those Liquipedia has on a team, which goes first (Dis1 had none there since QUAZAR)."""
    results, same = {}, {}
    for page, row in hand.items():
        pid, nick = row["faceit_id"], page.removeprefix("valve:").lower()
        if not page.startswith("valve:") or pid not in who:
            continue
        there = [n for n in nodes if n[0].lower() == nick]
        if there:
            if len(there) == 1 and not there[0][22]:
                same[pid] = [key_of(there[0]), "hand"]
            continue
        res = team_results(vrs, {nick: {"nick": nick, "teams": set()}}, {nick: 0}, team_key)[0].get(0)
        if res:
            results[pid] = (nick, res, row["hltv"])
    return results, same


def without(root: Path, gone: set[str]) -> None:
    """Takes these FACEIT accounts out of the finished files."""
    for f in ("radar.json", "opponents.json", "samples.json"):
        path = root / "map" / f
        d = json.loads(path.read_text(encoding="utf-8"))
        d["rows"] = [r for r in d["rows"] if r[9] not in gone] if f == "radar.json" else {k: v for k, v in d["rows"].items() if k not in gone}
        path.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    path = root / "map" / "queue.json"
    if path.exists():
        d = json.loads(path.read_text(encoding="utf-8"))
        ids = [p for p in d["ids"] if p not in gone]
        at = {p: i for i, p in enumerate(ids)}
        d["rows"] = [[at[d["ids"][r[0]]], at[d["ids"][r[1]]], *r[2:]] for r in d["rows"] if d["ids"][r[0]] in at and d["ids"][r[1]] in at]
        path.write_text(json.dumps({**d, "ids": ids}, separators=(",", ":")), encoding="utf-8")


def build_lists(root: Path = ROOT, left_out: set[str] = frozenset()) -> dict:
    """left_out: keys of the players on the map who asked to be left out."""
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
    key_of = lambda n: n[14] or f"{n[0]}|{n[1]}"
    if left_out:                         # an account that would be joined with one of them leaves the prospects instead
        gone = {pid for pid, v in same_people(nodes, rows, league, key_of, extra.get("vrs") or {})[0].items() if v[0] in left_out}
        if gone:
            without(root, gone)
            rows = [r for r in rows if r[9] not in gone]
    who = {r[9]: [r[0], r[1]] for r in rows if r[9]}
    named = defaultdict(list)                # plain nickname -> prospects' accounts
    for r in rows:
        if r[3] == "none" and r[9]:
            named[plain(r[10] or r[0])].append((r[9], r[1]))

    def placed(spells, ms):
        """[team, its rank now, 1 = still there, the lists as in p] for someone who isn't on the map, from their ranked matches."""
        hy = [m for m in ms if m[0] >= half]
        top = sum(min(at(m[1], m[0]), now(m[1]) or 9999) <= PRO_RANK for m in hy)
        team = max(spells, key=lambda t: t[2])
        r, on = now(team[0]), (newest - date.fromisoformat(team[2])).days <= 90
        best = min((m for m in ms if m[0] >= year and m[3] and m[4] > 0), key=lambda m: (m[4], m[0]), default=None)
        pro = bool(on and r and r <= PRO_RANK) or top >= PRO_MIN or len(hy) >= PRO_ANY
        return [team[0], (r or 0) if on else 0, 1 if on else 0,
                [pro + 2 * (not pro or not (r and r <= LOW_RANK)), len(hy), top, 0 if on else r or 0] + ([best[2], best[4], best[0]] if best else [])]

    p, fix, split, taken, mates, count, played, called = {}, {}, {}, set(), defaultdict(Counter), Counter(), {}, {}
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
        played[key], called[key] = ms, {n[0].lower()} | {x for _, x in used}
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
            split[pid] = [key, *placed(gs, gm), rec(gm) + rec([m for m in gm if m[0] >= year]) + [gs]] + who[pid]      # nickname and country too: Pros opens before the FACEIT data is in
            kept = [t for i, t in enumerate(spells) if i not in drop]
            c = careers.get(key) or {}
            best = min(((x[1], c["t"][x[2]], x[0]) for x in c.get("r") or [] if any(same_team(c["t"][x[2]], t[0]) for t in kept)), default=None)
            last_t = max(kept, key=lambda t: t[2], default=None)
            fix[key] += [[last_t[0] if last_t else "", last_t[2] if last_t else "", list(best) if best else [0, "", ""]]]
        if status not in ("staff", "retired"):
            count["pros"] += pro; count["low tier"] += low; count["both"] += pro and low

    by_valve, by_us = valve_only(by_hand(root), nodes, {r[9] for r in rows if r[9] and r[6] not in ("signed", "benched")}, vrs, key_of)
    for pid, (nick, res, hltv) in by_valve.items():      # no namesake to take them from
        ms, used = matches_of(res[8], by_team, [nick])
        taken |= used
        split[pid] = ["", *placed(res[8], ms), res] + who[pid] + [hltv]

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
    same, theirs = same_people(nodes, rows, league, key_of, extra.get("vrs") or {}, left_out)
    same = {k: v for k, v in same.items() if k not in split and v[0] not in {x[0] for x in by_us.values()}} | by_us
    on, taken_by = {}, {v[0] for v in same.values()}
    for pid, team in theirs.items():
        # the team's players whose account we don't know: it may well be one of them under another name (B8 Academy: three and three)
        lone = [n[0] for n in nodes if n[8] == team and n[7] in ("signed", "benched") and not n[22] and (n[14] or f"{n[0]}|{n[1]}") not in taken_by]
        if pid not in split:
            r = now(team)
            on[pid] = [team, r or 0, [(1 if r and r <= PRO_RANK else 0) + (2 if not (r and r <= LOW_RANK) else 0), 0, 0, 0], *who[pid], lone]
    maybe = {k: v for k, v in maybe.items() if k not in same and k not in split and k not in on}
    out = {"to": newest.isoformat(), "rules": [PRO_RANK, PRO_MIN, PRO_ANY, LOW_RANK, MONTHS], "p": p, "fix": fix, "maybe": maybe, "split": split, "same": same, "on": on}
    (root / "map" / "lists.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (root / "map" / "groups.json").write_text(json.dumps({"to": newest.isoformat(), "t": together(nodes, played, key_of, year, left_out, called, vrs["standings"][snaps[-1]], [r[3] for s in snaps[:-1] if s >= half for r in vrs["standings"][s]]), "table": snaps[-1]}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    first = first_prospects(read("radar.json"), league, out, {n[14] or f"{n[0]}|{n[1]}" for n in nodes if n[22]})
    if first:                            # none in a build without FACEIT: keep what we had
        (root / "map" / "prospects.json").write_text(json.dumps(first, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Player lists: {count['pros']:,} pros, {count['low tier']:,} low tier ({count['both']:,} in both), {count['prospects']:,} prospects, "
          f"{count['maybe']} of them with a nickname from ranked matches. {len(fix)} players had a namesake's matches, "
          f"{len(split)} of them given to the other person. {len(same)} prospects are someone we have ({sum(v[1] == 'league' for v in same.values())} proven by who they play with), {len(on)} are on a team we have")
    return out


def first_prospects(radar: dict, league: dict, lists: dict, linked: set[str]) -> dict | None:
    """The top of Prospects as it opens, for map/prospects.json: radar.json with only its FIRST highest by Elo, how many there are in all (n),
    and their part of league.json. `linked` = players on the map with a FACEIT account of their own. None without FACEIT data."""
    theirs = lambda pid: pid in lists["split"] or pid in lists["on"] or pid in lists["same"] and lists["same"][pid][0] not in linked
    L = [r for r in radar["rows"] if r[3] == "none" and r[9] and not theirs(r[9])]
    if not L:
        return None
    now = lambda r: r[11] if r[11] is not None and not (len(r) > 27 and r[27] == 1) else -1      # last season's Elo goes last, as on the page
    top = sorted(L, key=lambda r: (-now(r), r[0].lower()))[:FIRST]
    ids = {r[9] for r in top}
    return {"n": len(L), "league": {"divs": league.get("divs", []), "p": {k: v for k, v in league.get("p", {}).items() if k in ids}}, "rows": top}


if __name__ == "__main__":
    build_lists()
