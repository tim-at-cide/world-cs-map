"""Keeps the pro pool up to date from Valve's own data (25 Dec 2026, Tim: "if we nail the tier 3 and
below playerpool will be very useful").

The pool came from two files made in Nov 2026 (data/complement/valve_*.json: Valve's top 150), so
nobody who came to a ranked team after that, and hardly anyone on a team below 150, was in it. On
25 Dec about half of the roster spots below 150 were held by someone who wasn't on Playerpool as a pro.

newcomers() reads data/valve/vrs.json.gz (refreshed every morning) and gives everyone who
  - is on a roster in Valve's newest standings, whatever the team's place, and
  - has played MIN_MATCHES+ ranked matches, the last within ACTIVE_DAYS, and
  - has a nickname nobody in the pool has,
in the same shape as the players from those files, so the rest of build_map.py treats them alike.
A nickname is one person here, as Valve gives nothing else to go by.

Who they are comes from Liquipedia: pages, rosters, and the transfer table, which names many players
who have no page and whose team stores no roster (all of Noir Verse, for example). transfer_people()
turns those rows into a person with stints. Without any of that the nationality is a guess from the
teammates (marked as one), or unknown.
"""
from __future__ import annotations

import bisect
import re
from collections import Counter, defaultdict
from datetime import date, timedelta

MIN_MATCHES = 3
ACTIVE_DAYS = 90
NOW_DAYS = 45            # last match this close to the newest data: on that team now
GAP_DAYS = 120           # a longer break between matches together is a new period
PAIR_DAYS = 4            # days with a ranked match together before two players count as having shared a team
PAIR_SPAN = 14           # and from the first to the last of them: as long as a shared roster has to be
PAIR_GAP = 60            # a longer break between those is a new time together
PAIR_NEAR = 31           # this close to a shared roster on Liquipedia: the same time together
STAFF = re.compile(r"coach|analyst|manager|owner|ceo|founder|director|staff|content|streamer|caster", re.I)
INACTIVE = re.compile(r"inactive|bench", re.I)
OUT = re.compile(r"retired", re.I)
MIX = re.compile(r"^ex-|^benched |^lfo\b", re.I)      # no organisation: the players are looking for one (LFO = looking for org)


def newcomers(vrs: dict, valve: dict) -> tuple[dict, dict]:
    """(players, links), both as load_complement() gives them. Nationality "xx" until who_they_are()."""
    have = {v["nick"].lower() for v in valve.values()}
    size = sorted({(v["tier"], v["r"]) for v in valve.values()})
    points = [p for p, _ in size]

    def radius(p):       # the dot's size for a team's points, as for the players already there
        i = min(max(bisect.bisect_left(points, p), 0), len(size) - 1)
        return size[i][1]

    newest = vrs["snapshots"][-1]
    listed = {n.lower() for *_, roster in vrs["standings"][newest] for n in roster} - have
    played = defaultdict(list)           # lower nickname -> [(day, team, spelling, lineup)]
    for day, team, _, won, lineup, _ in vrs["matches"]:
        for nick in lineup:
            if nick.lower() in listed:
                played[nick.lower()].append((day, team, nick, won, frozenset(x.lower() for x in lineup)))
    last = date.fromisoformat(max(m[0] for m in vrs["matches"]))
    active, now_from = (last - timedelta(days=ACTIVE_DAYS)).isoformat(), (last - timedelta(days=NOW_DAYS)).isoformat()

    best = {}                            # lower nickname -> (rank, points, team, month) at its best
    for snap in vrs["snapshots"]:
        for rank, pts, team, roster in vrs["standings"][snap]:
            for nick in roster:
                k = nick.lower()
                if k in listed and (k not in best or rank < best[k][0]):
                    best[k] = (rank, pts, team, snap[:7])

    players, key_of = {}, {v["nick"].lower(): k for k, v in valve.items()}
    shared = Counter(v["nick"].lower() for v in valve.values())
    for k, ms in sorted(played.items()):
        ms.sort(key=lambda m: m[0])
        if len(ms) < MIN_MATCHES or ms[-1][0] < active:
            continue
        rank, pts, team, month = best[k]
        now = ms[-1][1]
        first = next((b[0] for a, b in zip(reversed(ms[:-1]), reversed(ms)) if a[1] != now), ms[0][0])
        key_of[k] = f"vrs:{k}"
        players[key_of[k]] = {
            "nick": Counter(m[2] for m in ms).most_common(1)[0][0], "cc": "xx", "est": 0, "tier": pts, "best": rank,
            "bteam": team, "bdate": month, "status": "free" if MIX.match(now) else "signed",
            "now": f"Playing in mixes ({now})" if MIX.match(now) else now, "last": ms[-1][0], "m": len(ms),
            "r": radius(pts), "teams": {m[1] for m in ms} | {team}, "new": True, "team": now, "first_now": first,
        }

    # links from the matches played together, for pairs Liquipedia's rosters say nothing about
    together = defaultdict(lambda: defaultdict(set))
    for k in played:
        if f"vrs:{k}" in players:
            for day, team, _, _, lineup in played[k]:
                for mate in lineup:
                    if mate != k and shared[mate] <= 1 and mate in key_of:      # a shared nickname could be either
                        together[frozenset((key_of[k], key_of[mate]))][team].add(day)
    links = {}
    for pair, teams in sorted(together.items(), key=lambda x: sorted(x[0])):
        spells = []
        for team, days in teams.items():
            days = sorted(days)
            a = days[0]
            for x, y in zip(days, days[1:] + ["9999-12-31"]):
                if (date.fromisoformat(y) - date.fromisoformat(x)).days > GAP_DAYS:
                    spells.append((a, x, team, sum(a <= d <= x for d in days)))
                    a = y
        spells.sort()
        spells = [s for s in spells if s[3] >= 2]
        if not spells:
            continue
        links[pair] = {"n": sum(s[3] for s in spells), "teams": [[t, a[:7], b[:7], n] for a, b, t, n in spells],
                       "months": round(sum(max(1, (date.fromisoformat(b) - date.fromisoformat(a)).days) for a, b, *_ in spells) / 30.44, 1),
                       "periods": len(spells), "now": 1 if max(s[1] for s in spells) >= now_from else 0}
    return players, links


def played_together(lineups: list, rostered: dict, skip=lambda i, team, day: False) -> dict:
    """(i, j) -> [(team, first day, last day, matches)]: the times two players were in the same ranked lineup and Liquipedia
    has no roster with both (29 Dec 2026: ayano and Kurama had 149 ranked matches together and no link). Many teams below the
    top store no roster there, and loans and stand-ins are often missing.

    lineups: [(day, team, {players})]; rostered: (i, j) -> [(first day, last day)] from Liquipedia, as dates. A time within
    PAIR_NEAR days of one of those is the same one, so it isn't counted again. skip(player, team, day) = a namesake's match."""
    days = defaultdict(set)
    for day, team, five in lineups:
        if team.lower() == "undefined":        # Valve's file has some matches without a team name
            continue
        five = sorted(i for i in five if not skip(i, team, day))
        for x, i in enumerate(five):
            for j in five[x + 1:]:
                days[i, j, team].add(day)
    out = defaultdict(list)
    near = timedelta(days=PAIR_NEAR)
    for (i, j, team), ds in sorted(days.items()):
        ds = [date.fromisoformat(d) for d in sorted(ds)]
        start = 0
        for k in range(len(ds)):
            if k + 1 < len(ds) and (ds[k + 1] - ds[k]).days <= PAIR_GAP:
                continue
            a, b, n = ds[start], ds[k], k + 1 - start
            start = k + 1
            if n >= PAIR_DAYS and (b - a).days >= PAIR_SPAN and not any(a <= y + near and b >= x - near for x, y in rostered.get((i, j), ())):
                out[i, j].append((team, a, b, n))
    return out


def same_teams(vrs: dict, transfers: list[dict], stints: dict, norm, norm_team, team_name, parse_date) -> dict:
    """Valve's team name -> Liquipedia's, where they write it differently (Y27 is Young27, WBT WhiteBIT; Tim's example
    was seberya, 25 Dec 2026): three or more of the lineup in the newest standings are on that team on Liquipedia,
    by its roster or by their latest move."""
    latest = {}                          # Liquipedia player -> their latest move
    for t in transfers:
        d = parse_date(t.get("date"))
        if t.get("player") and d and (t["player"] not in latest or d >= latest[t["player"]][0]):
            latest[t["player"]] = (d, t)
    joined = defaultdict(set)            # nickname -> Liquipedia teams
    for player, (_, t) in latest.items():
        if t.get("toteam") and not OUT.search(t.get("role2") or ""):
            ex = t.get("extradata") if isinstance(t.get("extradata"), dict) else {}
            for n in {norm(ex.get("displayname") or ""), norm(player.split(" (")[0])} - {""}:
                joined[n].add(t["toteam"])
    for sts in stints.values():
        for s in sts:
            if s["current"] and s["type"] == "player" and s["id"]:
                joined[norm(s["id"])].add(team_name(s["team"]))
    out = {}
    for _, _, team, roster in vrs["standings"][vrs["snapshots"][-1]]:
        if MIX.match(team):
            continue
        votes = Counter(t for n in roster for t in joined.get(norm(n), ()))
        if votes:
            top = votes.most_common(2)
            if top[0][1] >= 3 and (len(top) == 1 or top[0][1] > top[1][1]) and norm_team(top[0][0]) != norm_team(team):
                out[team] = top[0][0]
    return out


def mates_of(players: dict, vrs: dict) -> dict:
    """Valve key -> the four they've played most with on their present team (lower nicknames)."""
    c = defaultdict(Counter)
    for _, team, _, _, lineup, _ in vrs["matches"]:
        low = [n.lower() for n in lineup]
        for n in low:
            v = players.get("vrs:" + n)
            if v and team == v["team"]:
                c["vrs:" + n].update(x for x in low if x != n)
    return {k: [x for x, _ in sorted(m.items(), key=lambda x: (-x[1], x[0]))[:4]] for k, m in c.items()}


def transfer_people(players: dict, transfers: list[dict], people: dict, norm, norm_team, team_page, parse_date, today: date,
                    mates: dict | None = None, valve: dict | None = None, code=lambda x: "", part_of: dict | None = None):
    """Finds the newcomers in Liquipedia's transfer table: same nickname, moving to or from a team they've
    played ranked matches for. Or, when the table doesn't have that move: the only person on Liquipedia with the
    nickname, with the nationality of a teammate (or from the same part of the world, after a move in the last
    18 months). Gives (Valve key -> page, page -> person without a page, page -> stints)."""
    mates, part_of = mates or {}, part_of or {}
    rows, by_nick = defaultdict(list), defaultdict(set)
    for t in transfers:
        d = parse_date(t.get("date"))
        if t.get("namespace", 0) != 0 or not t.get("player") or not d or d > today:
            continue
        page = t["player"].replace(" ", "_")
        page = page[:1].upper() + page[1:]
        rows[page].append((d, t))
        ex = t.get("extradata") if isinstance(t.get("extradata"), dict) else {}
        for n in {norm(ex.get("displayname") or ""), norm(page.split("_(")[0])} - {""}:
            by_nick[n].add(page)
    for page, p in people.items():
        for n in {norm(p.get("id") or ""), norm(page.split("_(")[0])} - {""}:
            by_nick[n].add(page)

    def nation(page):
        return code((people.get(page) or {}).get("nationality") or next((t["nationality"] for _, t in sorted(rows[page], key=lambda x: x[0], reverse=True) if t.get("nationality")), ""))

    by_team = {}
    for key, v in players.items():
        teams = {norm_team(t) for t in v["teams"]} - {""}
        hits = Counter()
        for page in by_nick.get(norm(v["nick"]), ()):
            hits[page] = sum(1 for _, t in rows[page] for k in ("fromteam", "toteam") if t.get(k) and norm_team(t[k]) in teams)
        top = [p for p, n in hits.items() if n and n == max(hits.values())]
        if len(top) == 1:
            by_team[key] = top[0]
    # nobody else has the nickname: does the nationality fit the teammates'?
    only = {k: next(iter(ps)) for k, v in players.items() if k not in by_team and len(ps := by_nick.get(norm(v["nick"]), ())) == 1}
    cc_of = {v["nick"].lower(): v["cc"] for v in (valve or {}).values() if v["cc"] not in ("", "xx")}
    cc_of.update({players[k]["nick"].lower(): nation(p) for k, p in {**only, **by_team}.items() if nation(p)})
    fits = {}
    for key, page in only.items():
        cc, four = nation(page), [cc_of[m] for m in mates.get(key, ()) if m in cc_of]
        if not cc or not four:
            continue
        parts = Counter(part_of.get(c) for c in four)
        recent = any((today - d).days <= 550 for d, _ in rows[page])
        if cc in four or len(players[key]["nick"]) > 3 and recent and part_of.get(cc) == parts.most_common(1)[0][0] is not None:
            fits[key] = page
    found, new, stints = {}, {}, {}
    for key, page in {**by_team, **fits}.items():
        v = players[key]
        # two people can share a page name while neither has a page (Mero, a Norwegian in old rosters and a Russian on
        # Young27): the nationality is this one's, the rosters aren't
        if key in by_team and (people.get(page) or {}).get("roster_only"):
            its = {code(t.get("nationality") or "") for _, t in rows[page] if norm_team(t.get("toteam") or "") in {norm_team(x) for x in v["teams"]}} - {"", None}
            if its and nation(page) not in its:
                v["cc"] = sorted(its)[0]
                continue
        if page in found.values():
            continue
        found[key] = page
        if page in people:
            continue
        moves = sorted(rows[page], key=lambda x: (x[0], x[1].get("extradata", {}).get("sortindex") or 0) if isinstance(x[1].get("extradata"), dict) else (x[0], 0))
        nat = next((t["nationality"] for _, t in reversed(moves) if t.get("nationality")), "")
        out, cur = [], None

        def close(day):
            if cur:
                cur.update(end=day, leave=day, play_end=min(day, cur["inactive"] or day), current=False, benched=False, status="former")

        for d, t in moves:
            frm, to, role = t.get("fromteam") or "", t.get("toteam") or "", t.get("role2") or ""
            if to and to == frm and cur and cur["team"] == team_page(to):
                if INACTIVE.search(role):
                    cur.update(inactive=d, play_end=d, benched=True, status="inactive")
                elif cur["inactive"]:
                    cur.update(inactive=None, play_end=today, benched=False, status="active")
                continue
            close(d)
            cur = None
            if to and not OUT.search(role):
                bench = bool(INACTIVE.search(role))
                cur = {"team": team_page(to), "type": "staff" if STAFF.search(role) else "player", "start": d, "end": today,
                       "play_end": d if bench else today, "status": "inactive" if bench else "active", "current": True, "benched": bench,
                       "role": "" if bench else role, "id": v["nick"], "inactive": d if bench else None, "loanedto": "", "leave": None,
                       "nat": nat, "rough": False, "moves": True}
                out.append(cur)
        # The table can lack the last move. Valve's lineups show where they've gone since.
        if cur and cur["type"] == "player" and v["status"] == "signed" and norm_team(cur["team"]) not in {norm_team(v["team"]), norm_team(v.get("lp_team") or v["team"])} and (today - cur["start"]).days > NOW_DAYS:
            close(max(cur["start"], min(today, date.fromisoformat(v["first_now"]))))
        new[page] = {"pagename": page, "id": v["nick"], "name": "", "nationality": nat, "type": "player", "status": "", "roster_only": True}
        stints[page] = out
    return found, new, stints


def who_they_are(players: dict, valve: dict, mates: dict, page_of: dict, people: dict, code, flags: dict, part_of: dict) -> Counter:
    """Fills in the nationality: Liquipedia's; the flag of the one FACEIT account with the nickname, when a teammate
    has it too (many fly a flag that isn't theirs, so not without that); else, marked as a guess, the one at least
    three of the four they play with have. Also "part", the part of the world their team plays in."""
    cc_of = defaultdict(set)
    for v in valve.values():
        if v["cc"] not in ("", "xx"):
            cc_of[v["nick"].lower()].add(v["cc"])
    known = {n: next(iter(c)) for n, c in cc_of.items() if len(c) == 1}
    out = Counter()
    for key, v in players.items():
        cc = code((people.get(page_of.get(key)) or {}).get("nationality") or "")
        if cc:
            v["cc"] = cc
        if v["cc"] != "xx":
            known[v["nick"].lower()] = v["cc"]
            out["Liquipedia"] += 1
    for key, v in players.items():
        four = Counter(known[x] for x in mates.get(key, ()) if x in known)
        parts = Counter(part_of[c] for c in four.elements() if c in part_of)
        v["part"] = part_of.get(v["cc"], parts.most_common(1)[0][0] if parts else None)
        if v["cc"] != "xx":
            continue
        flag = flags.get(v["nick"], "")
        if flag and four[flag]:
            v["cc"] = flag
            out["FACEIT"] += 1
        elif four and four.most_common(1)[0][1] >= 3:
            v["cc"], v["est"] = four.most_common(1)[0][0], 1
            out["guess"] += 1
        else:
            out["unknown"] += 1
    return out
