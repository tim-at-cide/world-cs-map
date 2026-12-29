"""Team results with each player in the lineup, from Valve's ranked matches.

Valve's Regional Standings (data/valve/vrs.json.gz, from scripts/fetch_valve_matches.py) list
every ranked match with the five players who played it. These are team results, not
individual stats: they say how a team did with a player in the lineup, which also
depends on the other four.

Per player:
  - ranked matches and wins, over all the data and over the last 12 months
  - the same against top-30 teams: the opponent's global rank in the last Valve snapshot
    before the match
  - one row per spell on a team (a break of more than 120 days starts a new one): dates,
    matches, wins, record against top 30, and the team's global rank before the first
    match, after the last match (or now, if still there), and at best while the player
    was on the team's ranked roster (0 = not in the global standings; -1 for "before" when
    the spell started before Valve's first snapshot, Aug 2024)
  - per spell, the same team's record without the player: its ranked matches from 6 months
    before his first match to 6 months after his last (to the newest data if he's still
    there) in which he wasn't in the lineup. A rough with-or-without comparison: the other
    four change too, so it's a hint, not a measure of the player.
"""
from __future__ import annotations

import bisect
import gzip
import json
import re
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

TOP = 30
SPELL_GAP_DAYS = 120       # a longer break between matches for a team starts a new spell
CURRENT_DAYS = 45          # last match this close to the newest data: still on the team
WITHOUT_DAYS = 183         # the team's matches without the player: this far either side of the spell
RECENT_DAYS = 365


def team_key(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", s) or s


def load_vrs(root: Path) -> dict | None:
    path = root / "data" / "valve" / "vrs.json.gz"
    if not path.exists():
        return None
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def _rec(ms) -> list[int]:
    """[matches, wins, matches vs top 30, wins vs top 30]"""
    top = [m for m in ms if 0 < m[4] <= TOP]
    return [len(ms), sum(m[3] for m in ms), len(top), sum(m[3] for m in top)]


def team_results(vrs: dict, valve: dict, vmatch: dict, norm_team, on_team=None, lineups: list | None = None) -> tuple[dict, dict]:
    """Node index -> packed results, plus a summary of the data.

    valve: Valve player key -> {"nick", "teams"}; vmatch: Valve player key -> node index.
    A lineup nickname goes to the map player with that Valve nickname; when several
    players share it, to the one whose Valve teams include the team that played, and if
    that still leaves more than one, to the one on_team(node index, team, day) says was on
    that team's Liquipedia roster that day.
    lineups: a list to fill with who that gave for each match, [(day, team, {node indexes})].
    """
    by_nick = defaultdict(list)          # lower nick -> [(node index, {team keys})]
    for key, i in vmatch.items():
        v = valve.get(key)
        if v:
            by_nick[v["nick"].lower()].append((i, {norm_team(t) for t in v["teams"]}))

    snaps = vrs["snapshots"]
    ranks = []                           # per snapshot: team key -> [(rank, {lower nicks on that ranked roster})]
    for d in snaps:
        r = defaultdict(list)
        for rank, _, team, roster in vrs["standings"][d]:
            r[team_key(team)].append((rank, {n.lower() for n in roster}))
        ranks.append(r)

    by_team_all = defaultdict(list)      # team key -> [(day, won, {lower nicks in the lineup})]
    for day, team, opp, won, lineup, opp_rank in vrs["matches"]:
        by_team_all[team_key(team)].append((day, won, {x.lower() for x in lineup}))
    for v in by_team_all.values():
        v.sort(key=lambda m: m[0])

    per_node = defaultdict(list)         # node index -> [(day, team, opponent, won, opponent rank)]
    unmatched = ambiguous = 0
    for day, team, opp, won, lineup, opp_rank in vrs["matches"]:
        tk = norm_team(team)
        five = set()
        for nick in lineup:
            cands = by_nick.get(nick.lower(), [])
            if len({c[0] for c in cands}) > 1:
                cands = [c for c in cands if tk in c[1]] or cands
            if len({c[0] for c in cands}) > 1 and on_team:
                cands = [c for c in cands if on_team(c[0], team, day)]
            if len({c[0] for c in cands}) == 1:
                per_node[cands[0][0]].append((day, team, opp, won, opp_rank))
                five.add(cands[0][0])
            elif cands:
                ambiguous += 1
            else:
                unmatched += 1
        if lineups is not None and len(five) > 1:
            lineups.append((day, team, five))

    days = [m[0] for m in vrs["matches"]]
    first, last = min(days), max(days)
    newest = date.fromisoformat(last)
    cut = (newest - timedelta(days=RECENT_DAYS)).isoformat()
    cur_cut = (newest - timedelta(days=CURRENT_DAYS)).isoformat()

    def rank_at(si: int, tk: str, nicks=None, only_with=False):
        """The team's global rank in a snapshot. A team can be listed twice (an old roster
        still ranked): prefer the roster with the player on it."""
        xs = ranks[si].get(tk, []) if 0 <= si < len(ranks) else []
        mine = [x for x in xs if nicks and x[1] & nicks]
        xs = mine if (mine or only_with) else xs
        return min(x[0] for x in xs) if xs else 0

    out = {}
    for i, ms in per_node.items():
        ms.sort()
        # spells per team
        spells = []
        by_team = defaultdict(list)
        for m in ms:
            by_team[team_key(m[1])].append(m)
        for tk, lst in by_team.items():
            cur = [lst[0]]
            for m in lst[1:]:
                if (date.fromisoformat(m[0]) - date.fromisoformat(cur[-1][0])).days > SPELL_GAP_DAYS:
                    spells.append((tk, cur)); cur = []
                cur.append(m)
            spells.append((tk, cur))
        nicks = set()
        packed_spells = []
        for tk, lst in spells:
            a, b = lst[0][0], lst[-1][0]
            current = b >= cur_cut
            si_before = bisect.bisect_left(snaps, a) - 1          # last snapshot before the first match
            si_after = len(snaps) - 1 if current else min(bisect.bisect_left(snaps, b), len(snaps) - 1)
            if not nicks:
                nicks = {k for k, cands in by_nick.items() if any(c[0] == i for c in cands)}
            before = rank_at(si_before, tk) if si_before >= 0 else -1   # -1: before Valve's first snapshot
            after = rank_at(si_after, tk, nicks)
            # best rank while on the team's ranked roster
            best = 0
            for si in range(max(bisect.bisect_left(snaps, a), 0), si_after + 1):
                x = rank_at(si, tk, nicks, only_with=True)
                if x and (not best or x < best):
                    best = x
            # the same team without him, 6 months either side of the spell (and any match he sat out)
            w_lo = (date.fromisoformat(a) - timedelta(days=WITHOUT_DAYS)).isoformat()
            w_hi = last if current else (date.fromisoformat(b) + timedelta(days=WITHOUT_DAYS)).isoformat()
            wo = [m for m in by_team_all.get(tk, []) if w_lo <= m[0] <= w_hi and not (m[2] & nicks)]
            packed_spells.append([lst[-1][1], a, b] + _rec(lst) + [before, after, best, 1 if current else 0,
                                                                   [len(wo), sum(m[1] for m in wo)]])
        packed_spells.sort(key=lambda s: s[2], reverse=True)
        recent = [m for m in ms if m[0] >= cut]
        out[i] = _rec(ms) + _rec(recent) + [packed_spells]

    summary = {"from": first, "to": last, "snapshot": snaps[-1], "matches": len(vrs["matches"]),
               "players": len(out), "unmatched_nicks": unmatched, "ambiguous_nicks": ambiguous}
    return out, summary
