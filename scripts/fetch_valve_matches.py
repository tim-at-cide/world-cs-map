#!/usr/bin/env python3
"""Valve's ranked matches with their lineups, into data/valve/vrs.json.gz.

(scripts/fetch_valve.py reads only the standings tables and regions, for team ranks.)

Valve publishes its Counter-Strike rankings on GitHub
(https://github.com/ValveSoftware/counter-strike_regional_standings). Every snapshot
(weekly or monthly since Aug 2024) has a global standings table and one details page per
ranked roster, listing that roster's ranked matches over the six months before the
snapshot: date, opponent, win or loss, and the five players who actually played.

This script reads a local clone of that repository and writes:
  - standings: per snapshot, [rank, points, team, [roster nicknames]]
  - matches:   every ranked team-match once, [date, team, opponent, won 1/0,
               [the five nicknames], opponent's global rank at the time or 0 if unranked]

The same match shows up in many snapshots (the six-month windows overlap) and sometimes
on two roster pages of the same team, and between snapshots teams get renamed (PERA,
ex-PERA) and so do players. So a match side is identified by its day, its result and its
lineup, where two lineups that share four of five nicknames count as the same side. Each
side is counted as often as it appears on the single page that lists it most, and the
names come from the latest snapshot that has it.

The opponent's rank is taken from the last snapshot before the match day. Matches from
before the first snapshot (Aug 2024) use the first snapshot, which Valve built from
those same months of results.

Usage:
  git clone --depth 1 https://github.com/ValveSoftware/counter-strike_regional_standings /tmp/vrs
  python scripts/fetch_valve_matches.py --repo /tmp/vrs
"""
from __future__ import annotations

import argparse
import bisect
import gzip
import json
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "valve" / "vrs.json.gz"
SOURCE = "https://github.com/ValveSoftware/counter-strike_regional_standings"

STANDINGS = re.compile(r"standings_global_(\d{4})_(\d{2})_(\d{2})\.md$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def team_key(s: str) -> str:
    """Team names as Valve writes them can differ in case and punctuation between pages."""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", s) or s


def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def roster(s: str) -> list[str]:
    return [x.strip() for x in s.split(",") if x.strip()]


def read_standings(path: Path) -> list[list]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        c = cells(line)
        if len(c) < 4 or not c[0].isdigit():
            continue
        # | Standing | Points | Team Name | Roster | [details](...) |
        rows.append([int(c[0]), int(c[1]) if c[1].lstrip("-").isdigit() else 0, c[2], roster(c[3])])
    return rows


def read_details(path: Path) -> tuple[str, list[list]]:
    """Team name and match rows [date, opponent, won, lineup] from one roster page."""
    team, out = "", []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("Team Name:"):
            team = line.split(":", 1)[1].replace("<br />", "").strip()
            continue
        if not line.startswith("|"):
            continue
        c = cells(line)
        # | Match Played | Match ID | Date | Opponent | W/L | Age Weight | Event Weight |
        # | Bounty Collected | Opponent Network | LAN Wins | H2H Adj. | Roster |
        # An opponent name with a "|" in it would add cells, so read from both ends.
        if len(c) < 12 or not DATE.match(c[2]):
            continue
        opp = "|".join(c[3:len(c) - 8]).strip()
        wl = c[-8].upper()
        if wl not in ("W", "L"):
            continue
        out.append([c[2], opp, 1 if wl == "W" else 0, roster(c[-1])])
    return team, out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True, help="local clone of ValveSoftware/counter-strike_regional_standings")
    args = ap.parse_args()
    live = Path(args.repo) / "live"
    if not live.is_dir():
        sys.exit(f"No live/ folder in {args.repo}")

    snaps = {}
    for path in live.glob("*/standings_global_*.md"):
        m = STANDINGS.search(path.name)
        if m:
            snaps[date(int(m[1]), int(m[2]), int(m[3])).isoformat()] = path
    if not snaps:
        sys.exit("No global standings found")
    snap_dates = sorted(snaps)

    standings = {d: read_standings(snaps[d]) for d in snap_dates}
    # opponent rank lookup: team key -> best rank in each snapshot
    best_rank = []
    for d in snap_dates:
        r = {}
        for rank, _, team, _ in standings[d]:
            k = team_key(team)
            r[k] = min(r.get(k, rank), rank)
        best_rank.append(r)

    pages = []                           # (snapshot index, team, rows), oldest first
    for si, d in enumerate(snap_dates):
        folder = snaps[d].parent / "details" / d.replace("-", "_")
        if not folder.is_dir():
            continue
        for page in sorted(folder.glob("*.md")):
            team, rows = read_details(page)
            if team and rows:
                pages.append((si, team, rows))

    # Group lineups into sides: same day and result, four or more nicknames in common.
    lineups = defaultdict(set)           # (day, won) -> lineups (frozensets of lowercase nicks)
    for _, _, rows in pages:
        for day, _, won, lineup in rows:
            lineups[(day, won)].add(frozenset(n.lower() for n in lineup))
    side_of = {}                         # (day, won, lineup) -> side id
    for (day, won), lus in lineups.items():
        lus = sorted(lus, key=sorted)
        parent = list(range(len(lus)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for a in range(len(lus)):
            for b in range(a + 1, len(lus)):
                if len(lus[a] & lus[b]) >= 4:
                    parent[find(a)] = find(b)
        for i, lu in enumerate(lus):
            side_of[(day, won, lu)] = (day, won, find(i))

    best = {}                            # side -> (count, snapshot index, [rows on that page])
    for si, team, rows in pages:
        per = defaultdict(list)
        for day, opp, won, lineup in rows:
            per[side_of[(day, won, frozenset(n.lower() for n in lineup))]].append([day, team, opp, won, lineup])
        for side, lst in per.items():
            cur = best.get(side)
            if not cur or (len(lst), si) >= (cur[0], cur[1]):
                best[side] = (len(lst), si, lst)

    matches = []
    for _, _, lst in best.values():
        for day, team, opp, won, lineup in lst:
            i = bisect.bisect_left(snap_dates, day) - 1     # last snapshot before the match day
            opp_rank = best_rank[max(i, 0)].get(team_key(opp), 0)
            matches.append([day, team, opp, won, lineup, opp_rank])
    pages = len(pages)
    matches.sort(key=lambda m: (m[0], team_key(m[1]), team_key(m[2]), m[3], [n.lower() for n in m[4]], m[2], m[1]))

    out = {
        "source": SOURCE,
        "snapshots": snap_dates,
        # per snapshot: [rank, points, team, [roster]]
        "standings": standings,
        # [date, team, opponent, won 1/0, [lineup], opponent's global rank before the match, 0 = unranked]
        "matches": matches,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    # mtime=0 keeps the file identical when Valve hasn't published anything new
    raw = json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with OUT.open("wb") as f, gzip.GzipFile(filename="", mode="wb", fileobj=f, compresslevel=9, mtime=0) as gz:
        gz.write(raw)
    days = [m[0] for m in matches]
    print(f"Valve standings: {len(snap_dates)} snapshots ({snap_dates[0]} to {snap_dates[-1]}), {pages:,} roster pages")
    print(f"Ranked team-matches: {len(matches):,} from {min(days)} to {max(days)} -> {OUT.relative_to(ROOT)} "
          f"({OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
