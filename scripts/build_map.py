#!/usr/bin/env python3
"""Build the World CS Map's data from Liquipedia, complemented where needed.

Sources, in order of trust
  1. Liquipedia (data/liquipedia/*.json.gz): who each player is, nationality, status,
     current team, roles, birth date, and every roster stint with dates. Links between
     players come from shared roster time on Liquipedia, over whole careers.
  2. Valve ranking data, via the earlier maps (data/complement/valve_*.json): team rank
     and points, ranked matches. Liquipedia has no rankings, so this only adds to it.
     Valve's match lists (data/valve/vrs.json.gz) add each player's team results: win
     rate, results against top-30 teams and team rank changes (build_results.py).
  3. Earlier nationality lookups (same files): only for players Liquipedia has no
     nationality for, or players with no Liquipedia page.

Players on the map: everyone in the Valve pro pool (on a Valve-ranked roster since
2024), plus active free agents: Liquipedia lists them as active, they have no team,
and they left a team in the last 12 months that a pro-pool player has played for,
plus everyone on the current Liquipedia roster of a team a Valve pro-pool player has
played for (academies and other teams that don't play Valve-ranked matches).

Each player also gets contract details (team since, loan, benched since, the chance of
leaving within 6 and 12 months, learned from Liquipedia roster history, and any publicly
reported contract end) and their FACEIT account, level and Elo when data/faceit/ exists
(scripts/fetch_faceit.py). See build_extras.py and contract_model.py.

Writes data/build/graph.json, then runs scripts/layout/layout.mjs to place countries
and players, which writes map/data.json. Also writes map/radar.json for the talent
radar tab. Review files go to data/build/.
"""
from __future__ import annotations

import csv
import gzip
import json
import math
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pycountry

from hltv import mark as mark_hltv
from build_extras import (EMPTY_CONTRACT, RADAR_MAX_AGE, add_reported, age_on, contract_info, elo_change,
                          add_consistency, add_kills, guess_roles, load_faceit, pack_contract, pack_detail, pack_form, pack_opponents, queue_for, pack_read, pack_samples, OPP_KEYS, SAMPLE_KEYS, profile_faceit, radar_flags, transfer_index,
                          womens_circuit)
from contract_model import Estimator, Roster, load_reported
import accounts
import valve_pool
from faceit_season import elo_is_old, listed, season_no, season_start
from build_fees import contract_rumours
from build_lists import build_lists, namesakes
from build_profiles import build_profiles, strict_team
from build_results import load_vrs, team_key, team_results

ROOT = Path(__file__).resolve().parent.parent
LP_DIR = ROOT / "data" / "liquipedia"
COMP_DIR = ROOT / "data" / "complement"
BUILD_DIR = ROOT / "data" / "build"
OUT = ROOT / "map" / "data.json"

FREE_AGENT_WINDOW = 365     # days since leaving a team, for active free agents
UPCOMING_MAX_ROSTER_DAYS = 365   # Up and coming: less than this much roster time in a whole career
UNCLEAR_ACTIVE_DAYS = 30            # a FACEIT match this recently puts a player with an unclear status in the Players list
MIN_OVERLAP_DAYS = 14       # shorter shared roster time doesn't make a link
STINT_GAP_DAYS = 31         # breaks shorter than this don't count as a new stint
RECENT_DAYS = 365
STAFF_ROLE = re.compile(r"coach|analyst|manager|psycholog|owner|ceo|founder|director|trainer|physio|staff|content|streamer|caster", re.I)
# Profile "teams" that are employers, not teams (casters, tournament organisers)
NOT_TEAMS = {"Maincast", "StarLadder", "ESL", "ESL_Gaming", "BLAST", "BLAST.tv", "PGL", "Perfect_World", "FACEIT", "HLTV.org", "Dust2.dk", "Esports_Charts"}


# ------------------------------------------------------------------ helpers

def load_gz(name: str) -> list[dict]:
    path = LP_DIR / f"{name}.json.gz"
    if not path.exists():
        sys.exit(f"Missing {path}. Run the full Liquipedia pull first.")
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def parse_date(s) -> date | None:
    if not s or not isinstance(s, str):
        return None
    s = s.strip()[:10].replace("??", "01")
    if s.startswith("0000"):
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        try:
            return datetime.strptime(s[:7], "%Y-%m").date()
        except ValueError:
            return None


def norm(s: str) -> str:
    """Comparable form of a nickname: lower case, accents and punctuation dropped."""
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", s.lower())


TEAM_NOISE = re.compile(r"\b(team|esports?|gaming|club|gg|org|academy|cs|cs2|csgo)\b")


def norm_team(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)", " ", s.replace("_", " "))
    s = TEAM_NOISE.sub(" ", s)
    return re.sub(r"[^a-z0-9]", "", s)


def team_name(page: str) -> str:
    return (page or "").replace("_", " ")


def month(d: date | None) -> str:
    return d.strftime("%Y-%m") if d else ""


def liquipedia_today() -> date:
    """The day the Liquipedia player and roster tables were last pulled."""
    state = json.loads((LP_DIR / "_state.json").read_text()) if (LP_DIR / "_state.json").exists() else {}
    finished = [state.get(t, {}).get("finished_at") for t in ("player", "squadplayer")]
    if not all(finished):
        sys.exit("The Liquipedia pull isn't finished yet (player and squadplayer tables needed).")
    return max(datetime.fromisoformat(f).date() for f in finished)


def read_stints(squad: list[dict], P: dict, today: date) -> dict[str, list[dict]]:
    """Liquipedia page -> roster stints (player and staff), from the squadplayer rows."""
    stints_by_player = defaultdict(list)
    for s in squad:
        link = (s.get("link") or "").replace(" ", "_")
        if not link:
            continue
        if link not in P:
            # links can use a redirect or different capitalisation
            alt = link[:1].upper() + link[1:]
            link = alt if alt in P else link
        start = parse_date(s.get("joindate"))
        leave = parse_date(s.get("leavedate"))
        inactive = parse_date(s.get("inactivedate"))
        status = (s.get("status") or "").lower()
        current = leave is None and status in ("active", "inactive", "")
        end = leave or (today if current else None)
        play_end = min(x for x in (end, inactive) if x) if (end or inactive) else None
        if link.lower().startswith(("wikipedia:", "w:")):
            continue
        kind = (s.get("type") or "player").lower()
        if kind == "player" and STAFF_ROLE.search(s.get("role") or ""):
            kind = "staff"
        ex = s.get("extradata") if isinstance(s.get("extradata"), dict) else {}
        # "2023-??-??" on the page: only the year is known, stored as 1 January
        rough = any("-??-??" in str(ex.get(k) or "") for k in ("joindatedisplay", "leavedatedisplay"))
        stints_by_player[link].append({
            "team": s["pagename"], "type": kind,
            "start": start, "end": end, "play_end": play_end, "status": status,
            "current": current, "benched": current and (status == "inactive" or inactive is not None),
            "role": s.get("role") or "", "id": s.get("id") or "",
            "inactive": inactive, "loanedto": ex.get("loanedto") or "",
            "leave": leave, "nat": s.get("nationality") or "", "rough": rough,
        })
    return stints_by_player


def profile_stints(stints_by_player: dict, P: dict, squad: list[dict], transfers: list[dict], today: date) -> list[str]:
    """Some team pages don't store their roster (e.g. WhiteBIT Academy), so their players
    have no current stint and the team is missing from careers, team search and team
    profiles. When an active player's profile names such a team as his team now, add an
    open stint on it, starting at his latest move there (transfer table, or the roster
    row that sent him there). A move within the team to "Inactive" benches him."""
    stored = {s["pagename"] for s in squad
              if s.get("pagename") and not parse_date(s.get("leavedate"))
              and (s.get("status") or "").lower() in ("active", "inactive", "")}
    key = lambda t: team_name(t).strip().lower()
    arrive, bench = defaultdict(list), defaultdict(list)    # (player, team) -> dates
    for t in transfers:
        if t.get("namespace", 0) != 0 or not t.get("player"):
            continue
        d = parse_date(t.get("date"))
        if not d or d > today:
            continue
        who, frm, to = t["player"].replace(" ", "_"), key(t.get("fromteam")), key(t.get("toteam"))
        if not to:
            continue
        if frm != to:
            arrive[(who, to)].append(d)
        elif re.search(r"inactive|bench", str(t.get("role2") or ""), re.I):
            bench[(who, to)].append(d)
    for s in squad:
        d = parse_date(s.get("leavedate"))
        if d and s.get("newteam") and s.get("link") and d <= today:
            arrive[(s["link"].replace(" ", "_"), key(s["newteam"]))].append(d)
    added = []
    for page, p in P.items():
        team = p.get("teampagename") or ""
        if (not team or team in NOT_TEAMS or team in stored
                or (p.get("status") or "").lower() != "active" or (p.get("type") or "").lower() != "player"):
            continue
        sts = stints_by_player.get(page, [])
        if any(s["current"] for s in sts):
            continue
        k = (page, key(team))
        start = max(arrive.get(k, []), default=None)
        if not start:
            continue    # no date for the move: leave him as the profile says, without a stint
        inactive = max((d for d in bench.get(k, []) if d >= start), default=None)
        stints_by_player[page].append({
            "team": team, "type": "player",
            "start": start, "end": today, "play_end": inactive or today,
            "status": "inactive" if inactive else "active",
            "current": True, "benched": inactive is not None,
            "role": "", "id": p.get("id") or page.split("_(")[0],
            "inactive": inactive, "loanedto": "", "leave": None,
            "nat": p.get("nationality") or "", "rough": False, "profile": True,
        })
        added.append(f"{page} → {team_name(team)} since {start}" + (f", benched {inactive}" if inactive else ""))
    return added


# --------------------------------------------------------------- countries

COUNTRY_OVERRIDES = {
    "russia": "ru", "kosovo": "xk", "south korea": "kr", "korea": "kr", "north korea": "kp",
    "united states": "us", "usa": "us", "united kingdom": "gb", "england": "gb",
    "scotland": "gb", "wales": "gb", "northern ireland": "gb", "great britain": "gb",
    "czech republic": "cz", "czechia": "cz", "turkey": "tr", "turkiye": "tr",
    "taiwan": "tw", "chinese taipei": "tw", "hong kong": "hk", "macau": "mo", "macao": "mo",
    "vietnam": "vn", "iran": "ir", "syria": "sy", "moldova": "md", "bolivia": "bo",
    "venezuela": "ve", "tanzania": "tz", "laos": "la", "palestine": "ps",
    "north macedonia": "mk", "macedonia": "mk", "ivory coast": "ci", "cote d'ivoire": "ci",
    "bosnia and herzegovina": "ba", "bosnia": "ba", "brunei": "bn", "cape verde": "cv",
    "east timor": "tl", "democratic republic of the congo": "cd", "republic of the congo": "cg",
    "the netherlands": "nl", "netherlands": "nl", "uae": "ae", "united arab emirates": "ae",
}


class Countries:
    def __init__(self, known: dict[str, str]):
        self.names = dict(known)                       # cc -> display name
        self.by_name = {norm(v): k for k, v in known.items()}

    def code(self, name: str) -> str | None:
        if not name:
            return None
        key = name.strip().lower()
        cc = COUNTRY_OVERRIDES.get(key) or self.by_name.get(norm(name))
        if not cc:
            try:
                cc = pycountry.countries.lookup(name.strip()).alpha_2.lower()
            except LookupError:
                try:
                    cc = pycountry.countries.search_fuzzy(name.strip())[0].alpha_2.lower()
                except LookupError:
                    return None
        if cc not in self.names:
            self.names[cc] = name.strip()
        return cc


# ---------------------------------------------------------------- complement

def load_complement():
    """Valve-derived players from the earlier maps.

    valve_2022.json (lineups back to Feb 2022, updated 26 Nov 2026) is the base.
    valve_2024.json adds only players whose nickname valve_2022 doesn't have; where
    both list a player, the 2022 file's (later, corrected) values win. Players are
    keyed by file and position, because a few different players share a nickname
    and country.
    """
    files = sorted(COMP_DIR.glob("valve_*.json"))
    if not files:
        sys.exit(f"No complement files in {COMP_DIR}")
    countries: dict[str, str] = {}
    players: dict[str, dict] = {}
    edges: dict[frozenset, dict] = {}
    clusters: dict[str, dict] = {}
    seen_nicks: dict[tuple, str] = {}     # (nick, cc) -> key, from earlier files
    seen_plain: set[str] = set()
    for path in files:
        d = json.loads(path.read_text(encoding="utf-8"))
        for cc, name in d["countries"].items():
            countries.setdefault(cc, name)
        for c in d["clusters"]:
            clusters.setdefault(c["cc"], c)
        nodes = d["nodes"]
        teams_by_node = defaultdict(set)
        for e in d["edges"]:
            for t in e[10]:
                teams_by_node[e[0]].add(t[0]); teams_by_node[e[1]].add(t[0])
        keys = {}
        first = not players
        for i, a in enumerate(nodes):
            nick_l = a[0].lower()
            if not first:
                prior = seen_nicks.get((nick_l, a[1]))
                if prior:
                    keys[i] = prior
                    players[prior]["teams"] |= teams_by_node[i]
                    continue
                if nick_l in seen_plain:
                    continue      # same nickname, another country: the earlier file's value stands
            key = f"{path.stem}:{i}"
            keys[i] = key
            players[key] = {
                "nick": a[0], "cc": a[1], "est": a[2], "tier": a[3], "best": a[4],
                "bteam": a[5], "bdate": a[6], "status": a[7], "now": a[8], "last": a[9],
                "m": a[10], "r": a[13], "teams": set(teams_by_node[i]) | ({a[5], a[8]} - {""}),
            }
            seen_nicks[(nick_l, a[1])] = key
        seen_plain |= {a[0].lower() for a in nodes}
        for e in d["edges"]:
            ka, kb = keys.get(e[0]), keys.get(e[1])
            if ka and kb and ka != kb:
                edges.setdefault(frozenset((ka, kb)), {"n": e[4], "teams": e[10], "months": e[3],
                                                       "periods": e[5], "now": e[6]})
    return countries, players, edges, clusters


def team_from_lineups(nodes, res, newest, stints) -> int:
    """Where Liquipedia doesn't say what team someone is on (no page, or only rosters they've left), it's the team
    they've played three or more ranked matches for since, the last within valve_pool.ACTIVE_DAYS. Someone Liquipedia
    calls active without a team stays a free agent: many below the top play in mixes while they look for one, and
    others stand in (jL for Vitality, 25 Dec 2026). Only the last team is updated then, and only when Liquipedia
    doesn't keep that team's roster. (The two files the pool started from have a team too, but from Nov 2026.)"""
    n = 0
    since = (date.fromisoformat(newest) - timedelta(days=valve_pool.ACTIVE_DAYS)).isoformat()
    on = Counter(norm_team(s["team"]) for sts in stints.values() for s in sts if s["current"] and s["type"] == "player" and not s.get("moves"))
    kept = {t for t, k in on.items() if t and k >= 3}
    listed = lambda t: any(t == x or min(len(t), len(x)) > 3 and (t in x or x in t) for x in kept)
    for i, r in res.items():
        p, sp = nodes[i], max(r[8], key=lambda s: s[2])
        need = {"unknown": 3, "free": 10, "signed": 99999 if p["page"] else 3}.get(p["status"])
        if not need or sp[3] < need or sp[2] < since:
            continue
        # matches for a team often go on for some days after the announcement
        left = max((s["end"] for s in stints.get(p["page"], []) if s["end"] and s["type"] == "player"), default=None)
        if left and (date.fromisoformat(sp[2]) - left).days < 7:
            continue
        if valve_pool.MIX.match(sp[0]):
            new = ("free", f"Playing in mixes ({sp[0]})")
        elif p["status"] == "free":
            new = ("free", p["now"] if listed(norm_team(sp[0])) or p["now"].startswith("Playing in mixes") else f"Last: {sp[0]}")
        else:
            new = ("signed", sp[0])
        if (p["status"], p["now"]) != new:
            p["status"], p["now"] = new
            p["team_key"], n = norm_team(sp[0]), n + 1
    return n


# ------------------------------------------------------------------- build

def main() -> None:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    today = liquipedia_today()

    comp_countries, valve, valve_edges, old_clusters = load_complement()
    C = Countries(comp_countries)

    lp_players = [p for p in load_gz("player") if p.get("namespace", 0) == 0]
    squad = [s for s in load_gz("squadplayer") if s.get("namespace", 0) == 0]
    print(f"Liquipedia: {len(lp_players):,} players, {len(squad):,} roster rows")

    P = {p["pagename"]: p for p in lp_players}
    P_ROSTER: dict[str, dict] = {}
    stints_by_player = read_stints(squad, P, today)
    transfers = load_gz("transfer") if (LP_DIR / "transfer.json.gz").exists() else []
    # who came to a team in Valve's standings since the two files the pool started from (valve_pool.py)
    VRS = load_vrs(ROOT)
    newcomers, new_links = valve_pool.newcomers(VRS, valve) if VRS else ({}, {})
    valve.update(newcomers)
    valve_edges.update({k: e for k, e in new_links.items() if k not in valve_edges})
    from_profiles = profile_stints(stints_by_player, P, squad, transfers, today)
    print(f"Open stints added from player profiles (team page stores no roster): {len(from_profiles)}")
    (BUILD_DIR / "profile_stints.txt").write_text("\n".join(sorted(from_profiles)) + "\n", encoding="utf-8")

    # Liquipedia only fills the player table for pages with the newer profile box.
    # Older and lower-tier players exist only in roster rows, which still carry the
    # nickname, real name and nationality, so they count as Liquipedia people too.
    roster_info = defaultdict(lambda: {"nats": [], "names": [], "ids": []})
    for s in squad:
        link = (s.get("link") or "").replace(" ", "_")
        if not link or link in P:
            continue
        info = roster_info[link]
        key = parse_date(s.get("leavedate")) or date.max
        if s.get("nationality"):
            info["nats"].append((key, s["nationality"]))
        if s.get("name"):
            info["names"].append((key, s["name"]))
        if s.get("id"):
            info["ids"].append((key, s["id"]))
    for link, info in roster_info.items():
        latest = lambda xs: max(xs)[1] if xs else ""
        P_ROSTER[link] = {"pagename": link, "id": latest(info["ids"]) or link.split("_(")[0],
                          "name": latest(info["names"]), "nationality": latest(info["nats"]),
                          "type": "player", "status": "", "roster_only": True}
    PEOPLE = {**P_ROSTER, **P}
    with gzip.open(COMP_DIR / "valve_standings.json.gz", "rt", encoding="utf-8") as fh:
        vpart = json.load(fh).get("regions") or {}       # country -> 0 Europe, 1 Americas, 2 Asia
    mates = valve_pool.mates_of(newcomers, VRS) if newcomers else {}
    also = valve_pool.same_teams(VRS, transfers, stints_by_player, norm, norm_team, team_name, parse_date) if VRS else {}
    print(f"Teams Valve and Liquipedia name differently: {len(also)}")
    for v in newcomers.values():
        v["lp_team"] = also.get(v["team"], "")
        v["teams"] |= {also[t] for t in v["teams"] if t in also}
    moved, by_moves, move_stints = valve_pool.transfer_people(newcomers, transfers, PEOPLE, norm, norm_team,
                                                              lambda t: t.replace(" ", "_"), parse_date, today,
                                                              mates, valve, C.code, vpart)
    PEOPLE.update(by_moves)
    stints_by_player.update(move_stints)
    print(f"Liquipedia people: {len(P):,} with a player row, {len(P_ROSTER):,} only in rosters")

    # ---- match Valve players to Liquipedia pages
    by_nick = defaultdict(set)
    for page, p in PEOPLE.items():
        for n in [p.get("id"), page.split("_(")[0]] + re.split(r"[,;/]", p.get("alternateid") or ""):
            if n and norm(n):
                by_nick[norm(n)].add(page)
    for page, sts in stints_by_player.items():
        for s in sts:
            if s["id"] and norm(s["id"]):
                by_nick[norm(s["id"])].add(page)

    def lp_cc(p):
        return C.code(p.get("nationality") or "")

    def team_hits(v, page):
        lp_teams = {norm_team(s["team"]) for s in stints_by_player.get(page, [])}
        vt = {norm_team(t) for t in v["teams"] if t}
        return len({t for t in vt if t and any(t == x or (len(t) > 3 and (t in x or x in t)) for x in lp_teams)})

    F = load_faceit(ROOT)     # data/faceit/, from scripts/fetch_faceit.py; None in local builds
    if newcomers:
        page_of = dict(moved)
        for key, v in newcomers.items():
            hits = [(team_hits(v, c), c) for c in by_nick.get(norm(v["nick"]), ()) if c in PEOPLE]
            if key not in page_of and hits and max(hits)[0]:
                page_of[key] = max(hits)[1]
        flags = defaultdict(set)
        for block in list((F or {}).get("rankings", {}).get("regions", {}).values()) + list((F or {}).get("rankings", {}).get("countries", {}).values()):
            for _, _, fnick, fcc, _, _ in block.get("items") or []:
                flags[fnick].add(fcc)
        who = valve_pool.who_they_are(newcomers, valve, mates, page_of, PEOPLE, C.code, {n: next(iter(c)) for n, c in flags.items() if len(c) == 1}, vpart)
        print(f"New in Valve's standings: {len(newcomers)} players; nationality " + ", ".join(f"{k} {n}" for k, n in who.items()))

    def plausible(v, page):
        """A match needs the same nationality or at least one shared team."""
        p = PEOPLE.get(page)
        return bool(p) and (lp_cc(p) == v["cc"] or team_hits(v, page) > 0)

    def candidate_score(v, page):
        p = PEOPLE.get(page)
        if not p:
            return -9
        sc = 0
        if lp_cc(p) == v["cc"]:
            sc += 3
        sc += 2 * team_hits(v, page)
        if v.get("new") and moved.get("vrs:" + v["nick"].lower()) == page:
            sc += 5         # Liquipedia's transfer table has this nickname joining or leaving the team
        if (p.get("status") or "").lower() == "active":
            sc += 1
        if any(s["end"] and s["end"].year >= 2022 for s in stints_by_player.get(page, [])):
            sc += 1
        if (p.get("type") or "").lower() == "player":
            sc += 1
        return sc

    # Score every (Valve player, Liquipedia page) pair, then assign the strongest
    # pairs first, so two players sharing a nickname each get their own page.
    match: dict[str, str | None] = {k: None for k in valve}
    options = []
    cands_of = {}
    # a page someone in the first pool could have isn't for a newcomer to take: then it's the same player renamed
    had = {c for v in valve.values() if not v.get("new") for c in by_nick.get(norm(v["nick"]), ()) if plausible(v, c)}
    for key, v in valve.items():
        cands = sorted(c for c in by_nick.get(norm(v["nick"]), set()) if c in PEOPLE)
        cands_of[key] = cands
        for c in cands:
            options.append((candidate_score(v, c) - (20 if v.get("new") and c in had else 0), 1 if lp_cc(PEOPLE[c]) == v["cc"] else 0, team_hits(v, c), v["tier"], key, c))
    # strongest first; ties go to the same nationality, then more shared teams, then
    # the higher-ranked Valve player, then names, so every build gives the same result
    options.sort(key=lambda o: (-o[0], -o[1], -o[2], -o[3], o[4], o[5]))
    used: dict[str, str] = {}
    for sc, _, _, _, key, page in options:
        if sc < 3 or match[key] or page in used or not plausible(valve[key], page):
            continue
        match[key] = page
        used[page] = key
    # The same player listed twice by Valve under two nicknames (a rename): Liquipedia
    # shows one person, so the second entry merges into the first. Two entries with
    # the same nickname were told apart by hand earlier, so those stay separate.
    alias: dict[str, str] = {}
    for key, v in valve.items():
        if match[key]:
            continue
        for c in sorted(cands_of[key], key=lambda c: (-candidate_score(v, c), c)):
            other = used.get(c)
            if other and (valve[other]["cc"] == v["cc"] or v.get("new") and team_hits(v, c)) and norm(valve[other]["nick"]) != norm(v["nick"]) and plausible(v, c):
                alias[key] = other
                break
    review = []
    for key, v in valve.items():
        cands = sorted(cands_of[key], key=lambda c: (-candidate_score(v, c), c))
        if key in alias:
            review.append([v["nick"], v["cc"], match[alias[key]], f"merged into {valve[alias[key]]['nick']} (renamed)", " | ".join(cands[:5])])
            continue
        if not cands:
            review.append([v["nick"], v["cc"], "", "no Liquipedia page with this nickname", ""])
        elif not match[key]:
            why = (f"page taken by {valve[used[cands[0]]]['nick']} ({valve[used[cands[0]]]['cc']})" if cands[0] in used
                   else "no shared team or nationality" if not plausible(v, cands[0])
                   else f"weak match (score {candidate_score(v, cands[0])})")
            review.append([v["nick"], v["cc"], cands[0], why, " | ".join(cands[:5])])
        elif len(cands) > 1 and candidate_score(v, cands[1]) == candidate_score(v, match[key]) and cands[1] != match[key]:
            review.append([v["nick"], v["cc"], match[key], "tie between pages; check", " | ".join(cands[:5])])

    matched = sum(1 for m in match.values() if m)
    print(f"Valve pro pool: {len(valve):,} players, {matched:,} matched to Liquipedia, {len(alias)} renamed duplicates merged")

    # ---- women's circuit: left out of the map and the radar for now (Tim, 1 Dec 2026)
    w_teams, w_players = womens_circuit(stints_by_player)
    (BUILD_DIR / "womens_teams.txt").write_text("\n".join(sorted(team_name(t) for t in w_teams)) + "\n", encoding="utf-8")

    # ---- pool: Valve pro pool + active free agents
    pool: dict[str, dict] = {}      # node id -> info
    # a women's team by name, unless a men's team has the same one (norm_team drops "Academy" and the like)
    w_names = {norm_team(team_name(t)) for t in w_teams} - {norm_team(team_name(s["team"])) for pg, sts in stints_by_player.items() if pg not in w_players for s in sts if s["current"]}
    w_out = 0
    for key, v in valve.items():
        if key in alias:
            continue
        if match[key] in w_players or v.get("new") and w_names & {norm_team(v["team"]), norm_team(v.get("lp_team") or v["team"])}:
            w_out += 1
            continue
        nid = match[key] or f"valve:{key}"
        pool[nid] = {"valve": dict(v), "page": match[key], "vkey": key}
    for key, target in alias.items():   # fold the renamed entry's Valve numbers into one player
        if match[target] not in pool:
            continue
        a, b = pool[match[target]]["valve"], valve[key]
        if b["best"] < a["best"]:
            a["best"], a["bteam"], a["bdate"] = b["best"], b["bteam"], b["bdate"]
        a["tier"], a["r"] = max(a["tier"], b["tier"]), max(a["r"], b["r"])
        a["m"] += b["m"]
        a["last"] = max(a["last"] or "", b["last"] or "")
    pro_teams = {s["team"] for nid, info in pool.items() if info["page"] and not info["valve"].get("new") for s in stints_by_player.get(info["page"], [])}

    added = 0
    for page, p in P.items():
        if page in pool or page in w_players or (p.get("type") or "").lower() != "player":
            continue
        if (p.get("status") or "").lower() != "active":
            continue
        sts = [s for s in stints_by_player.get(page, []) if s["type"] == "player"]
        if not sts or any(s["current"] for s in sts):
            continue
        last = max((s for s in sts if s["end"]), key=lambda s: s["end"], default=None)
        if not last or (today - last["end"]).days > FREE_AGENT_WINDOW or last["team"] not in pro_teams:
            continue
        pool[page] = {"valve": None, "page": page}
        added += 1
    print(f"Active free agents added: {added:,}")

    # players on a team's current Liquipedia roster, when a Valve pro-pool player has played
    # for that team (Tim, 14 Dec 2026: academies like Vitality Academy were missing because
    # they don't play Valve-ranked matches). Only teams from the Valve pool, so it doesn't snowball.
    on_roster = 0
    for page, sts in stints_by_player.items():
        if page in pool or page in w_players:
            continue
        p = PEOPLE.get(page) or {}
        if (p.get("type") or "player").lower() != "player":
            continue
        if not any(s["current"] and s["type"] == "player" and s["team"] in pro_teams and s["team"] not in w_teams for s in sts):
            continue
        pool[page] = {"valve": None, "page": page}
        on_roster += 1
    print(f"Players on the current roster of a pro-pool team added: {on_roster:,}")
    print(f"Women's circuit left out: {len(w_teams)} teams, {len(w_players):,} players ({w_out} were in the Valve pool); teams in data/build/womens_teams.txt")

    # ---- contracts: learned from every stint on a pro team since 2019 (contract_model.py)
    # the newcomers' teams now count too, or their teammates couldn't be seen
    new_teams = {s["team"] for info in pool.values() if info["page"] and (info["valve"] or {}).get("new")
                 for s in stints_by_player.get(info["page"], []) if s["current"] and s["type"] == "player"}
    est = Estimator(Roster(stints_by_player, P, (pro_teams | new_teams) - w_teams, today), today)
    print(f"Contract estimates learned from {est.n['stints']:,} stints on pro teams, {est.n['player_months']:,} player-months, {est.n['moves']:,} moves")
    reported = load_reported(ROOT / "data" / "contracts" / "reported.csv")
    rumoured_ends = contract_rumours(ROOT / "data" / "transfers" / "rumours.csv")   # low confidence
    late_reported: list[str] = []
    tmpl = {}     # team template -> team page, to name the team a player is loaned to
    for s in squad:
        if s.get("teamtemplate") and s.get("pagename"):
            tmpl.setdefault(s["teamtemplate"].lower(), s["pagename"])
    for s in squad:
        if s.get("newteamtemplate") and s.get("newteam"):
            tmpl.setdefault(s["newteamtemplate"].lower(), s["newteam"])
    tidx = transfer_index(transfers, norm, norm_team, parse_date)

    # ---- FACEIT (data/faceit/, from scripts/fetch_faceit.py)
    hand = accounts.by_hand(ROOT)      # data/accounts.csv
    # players who asked to be left out (data/faceit/exclude.txt): no FACEIT numbers on the map and no row on the talent
    # radar, for any account known to be theirs. The build log is public, so it never says who
    asked = accounts.asked_out(ROOT)
    fc_names = defaultdict(set)
    if F:
        for x, a in F["players"].items():
            fc_names[x].add(a.get("nick") or "")
        for block in list(F["rankings"].get("regions", {}).values()) + list(F["rankings"].get("countries", {}).values()):
            for _, x, fnick, *_ in block.get("items") or []:
                fc_names[x].add(fnick)
    out_pids, out_keys = accounts.left_out(asked, fc_names, {x: a.get("steam") or "" for x, a in F["players"].items()} if F else {},
                                           {page: profile_faceit(p) for page, p in P.items()}, F["links"] if F else {}, hand)

    def is_out(pid="", key=""):
        return bool(pid) and pid.lower() in out_pids or bool(key) and key.removeprefix("nick:").lower() in out_keys

    print("FACEIT data: " + (f"{len(F['players']):,} accounts, {sum(len(b.get('items') or []) for b in list(F['rankings'].get('regions', {}).values()) + list(F['rankings'].get('countries', {}).values())):,} ranking rows" if F else "none yet"))

    # Elo from before the season started can't be compared with today's (faceit_season.py)
    fc_start = season_start(F["rankings"], today) if F else ""
    fc_listed = listed(F["rankings"], fc_start) if F else set()

    def old_elo(pid: str):
        fp = (F["players"].get(pid) if F else None) or {}
        return elo_is_old(pid, fp.get("elo"), fp.get("region") or "", fp.get("t") or "", F["rankings"], F["ranks"], fc_start, fc_listed) if F and pid else None

    def faceit_of(key: str, page: str | None):
        """[FACEIT id, FACEIT nickname, Elo, level, how linked, 1 if the Elo is last season's] or []"""
        if not F and not page:
            return []
        pid, how = "", ""
        if key in hand and hand[key]["faceit_id"]:
            pid, how = hand[key]["faceit_id"], "hand"
        if not pid and page and page in P:
            pid = profile_faceit(P[page])[0]
            how = "liquipedia" if pid else ""
        if not pid and F:
            lk = F["links"].get(key) or {}
            pid, how = lk.get("pid") or "", lk.get("how") or ""
        if not pid:
            return []
        fp = (F["players"].get(pid) if F else None) or {}
        if is_out(pid, key):
            return []
        if how == "name" and (fp.get("lvl") or 0) < 8:
            return []      # a nickname match on a low-level account is most likely someone else
        return [pid, fp.get("nick") or "", fp.get("elo"), fp.get("lvl"), how] + ([1] if old_elo(pid) else [])

    def node_key(n):       # as pKey on the page
        return n["page"] or f"{n['nick']}|{n['cc']}"

    # ---- nodes
    nodes = []
    index = {}
    src_count = defaultdict(int)
    for nid, info in pool.items():
        v, page = info["valve"], info["page"]
        p = PEOPLE.get(page) if page else None
        sts = stints_by_player.get(page, []) if page else []
        cur_player = [s for s in sts if s["current"] and s["type"] == "player"]
        cur_staff = [s for s in sts if s["current"] and s["type"] != "player"]

        if p:
            nick = p.get("id") or page
            cc = lp_cc(p)
            nat_src = "lp"
            if not cc and v:
                cc, nat_src = v["cc"], ("est" if v["est"] else "lookup")
            elif not cc:
                cc, nat_src = "xx", "none"
            others = [C.code(p.get(k) or "") for k in ("nationality2", "nationality3")]
            others = [o for o in others if o and o != cc]
            active = [s for s in cur_player if not s["benched"]]
            if active:
                status, now = "signed", team_name(active[0]["team"])
            elif cur_player:
                status, now = "benched", team_name(cur_player[0]["team"])
            elif cur_staff:
                status, now = "staff", team_name(cur_staff[0]["team"])
            elif (p.get("teampagename") and p["teampagename"] not in NOT_TEAMS
                  and (p.get("status") or "").lower() == "active" and (p.get("type") or "").lower() == "player"):
                # the team's page doesn't store its roster, but the player's profile names the team
                status, now = "signed", team_name(p["teampagename"])
            elif p.get("roster_only"):
                # no player row, so Liquipedia doesn't say active or retired: Valve decides
                status = "free" if v and v["status"] == "free" else "unknown"
                last = max((s for s in sts if s["end"] and s["type"] == "player"), key=lambda s: s["end"], default=None)
                now = f"Last: {team_name(last['team'])}" if last else ""
            elif (p.get("status") or "").lower() == "active":
                status, now = "free", ""
                last = max((s for s in sts if s["end"] and s["type"] == "player"), key=lambda s: s["end"], default=None)
                if last:
                    now = f"Last: {team_name(last['team'])}"
            elif (p.get("status") or "").lower() in ("inactive", "retired"):
                status, now = "retired", ""
            else:
                status, now = "unknown", ""
            ex = p.get("extradata") or {}
            roles = []
            if isinstance(ex, dict):
                rs = ex.get("roles")
                if isinstance(rs, dict):
                    roles = [str(x) for _, x in sorted(rs.items())]
                elif ex.get("role"):
                    roles = [ex.get("role")] + ([ex["role2"]] if ex.get("role2") else [])
            name = p.get("name") or ""
            birth = parse_date(p.get("birthdate"))
            earnings = int(float(p.get("earnings") or 0))
        else:
            nick, cc = v["nick"], v["cc"]
            nat_src = "est" if v["est"] else "none" if cc == "xx" else "lookup"
            others, roles, name, birth, earnings = [], [], "", None, 0
            status = {"signed": "signed", "free": "free"}.get(v["status"], "unknown")
            now = v["now"]
        contract = dict(EMPTY_CONTRACT)
        if p:
            contract = contract_info(page, sts, status, est, tmpl, team_name, tidx,
                                     {norm(page.split("_(")[0]), norm(nick)}, norm_team)
            if contract["kind"] == "loan" and contract["team"] and status == "signed":
                now = team_name(contract["team"])     # where a loaned player actually plays
            add_reported(contract, reported.get(page, []), team_name, norm_team, today, late_reported,
                         rumoured_ends.get(page[:1].upper() + page[1:], []))
        if p and v and nat_src == "lp" and cc != v["cc"]:
            review.append([v["nick"], v["cc"], page, f"nationality differs: Liquipedia {cc}, earlier lookup {v['cc']} (Liquipedia used)", ""])
        src_count[nat_src] += 1
        index[nid] = len(nodes)
        nodes.append({
            "id": nid, "nick": nick, "cc": cc, "est": 1 if nat_src == "est" else 0,
            "tier": v["tier"] if v else 0, "best": v["best"] if v else 999,
            "bteam": v["bteam"] if v else "", "bdate": v["bdate"] if v else "",
            "status": status, "now": now, "last": v["last"] if v else "", "m": v["m"] if v else 0,
            "r": v["r"] if v else 2.4,
            "page": page or "", "vnick": v["nick"] if v else "", "name": name, "birth": birth.isoformat() if birth else "",
            "roles": ", ".join(roles), "natsrc": nat_src, "cc2": ",".join(others), "earn": earnings,
            "team_key": norm_team(now.replace("Last: ", "")) if now else "",
            "contract": pack_contract(contract, team_name),
            "faceit": faceit_of(page or f"nick:{nick}|{cc}", page),
        })

    # ---- edges from shared Liquipedia roster time
    by_team = defaultdict(list)          # team page -> [(node index, stint)]
    for nid, info in pool.items():
        if not info["page"]:
            continue
        for s in stints_by_player.get(info["page"], []):
            if s["type"] == "player" and s["start"] and s["play_end"] and s["play_end"] > s["start"]:
                by_team[s["team"]].append((index[nid], s))

    pair_spans = defaultdict(list)       # (i, j) -> [(team, start, end, now)]
    for team, members in by_team.items():
        for x in range(len(members)):
            i, si = members[x]
            for y in range(x + 1, len(members)):
                j, sj = members[y]
                if i == j:
                    continue
                a, b = max(si["start"], sj["start"]), min(si["play_end"], sj["play_end"])
                if (b - a).days < MIN_OVERLAP_DAYS:
                    continue
                now = si["current"] and sj["current"] and not si["benched"] and not sj["benched"]
                pair_spans[(min(i, j), max(i, j))].append((team, a, b, now))

    vmatch = {}   # Valve player key -> node index, to attach ranked match counts
    for nid, info in pool.items():
        if info["valve"]:
            vmatch[info["vkey"]] = index[nid]
    for key, target in alias.items():
        if target in vmatch:
            vmatch[key] = vmatch[target]

    # ---- team results with each player in the lineup (Valve ranked matches)
    vrs_summary = None
    rostered, from_lineups = {}, {}      # (i, j) -> {team: ranked matches}, for times together only Valve's lineups know
    if VRS:
        node_page = {index[nid]: info["page"] for nid, info in pool.items() if info["page"]}

        def on_team(i, team, day):   # was this player on that team's Liquipedia roster that day?
            d, tk = date.fromisoformat(day), norm_team(team)
            return any(norm_team(s["team"]) == tk and s["start"] and s["start"] <= d + timedelta(days=14)
                       and (s["current"] or (s["end"] and s["end"] >= d - timedelta(days=14)))
                       for s in stints_by_player.get(node_page.get(i), []))
        lineups = []
        res, vrs_summary = team_results(VRS, valve, vmatch, norm_team, on_team, lineups)
        for i, r in res.items():
            nodes[i]["res"] = r
            nodes[i]["m"] = r[0]                               # fresher than the earlier maps' count
            nodes[i]["last"] = max(sp[2] for sp in r[8])
        print(f"Team now from Valve's lineups: {team_from_lineups(nodes, res, vrs_summary['to'], stints_by_player)} players")
        print(f"Team results: {len(res):,} map players with Valve ranked matches ({vrs_summary['from']} to {vrs_summary['to']}, "
              f"snapshot {vrs_summary['snapshot']}); lineup names not on the map {vrs_summary['unmatched_nicks']:,}, "
              f"ambiguous {vrs_summary['ambiguous_nicks']:,}")
        # times together Liquipedia has no shared roster for. Someone else's matches under the same nickname don't count
        lp_name = defaultdict(set)
        for t in by_team:
            lp_name[strict_team(team_name(t))].add(t)
        on_page = lambda i: {s["team"] for s in stints_by_player.get(node_page.get(i), [])}
        theirs = {}
        for i, r in res.items():
            odd = namesakes(r[8], [(team_name(s["team"]),) for s in stints_by_player.get(node_page.get(i), [])])
            theirs[i] = [(team_key(r[8][k][0]), r[8][k][1], r[8][k][2]) for k in odd]
        not_them = lambda i, team, day: any(k == team_key(team) and a <= day <= b for k, a, b in theirs.get(i, ()))
        known = {frozenset((vmatch[a], vmatch[b])) for a, b in map(tuple, valve_edges) if a in vmatch and b in vmatch}
        still = date.fromisoformat(vrs_summary["to"]) - timedelta(days=valve_pool.NOW_DAYS)
        rostered.update({pair: [(a, b) for _, a, b, _ in sp] for pair, sp in pair_spans.items()})
        for (i, j), times in valve_pool.played_together(lineups, rostered, not_them).items():
            if (i, j) not in rostered and frozenset((i, j)) in known and not (nodes[i]["page"] and nodes[j]["page"]):
                continue       # has a link from Valve already, below
            for team, a, b, n in times:
                now = b >= still and nodes[i]["status"] == nodes[j]["status"] == "signed" and nodes[i]["now"] == nodes[j]["now"]
                # the team's name on Liquipedia, when one of them has been there or only one team is called that
                pages = lp_name.get(strict_team(team), set())
                pages = pages & (on_page(i) | on_page(j)) or {p for p in pages if len(pages) == 1 and "(" not in p}
                page = min(pages) if pages else team
                pair_spans[i, j].append((page, a, b, now))
                from_lineups.setdefault((i, j), Counter())[page] += n
    else:
        print("No data/valve/vrs.json.gz (scripts/fetch_valve_matches.py), so no team results")

    vkey = {v: k for k, v in vmatch.items()}
    edges = []
    for (i, j), raw in pair_spans.items():
        # one row per continuous period on each team
        per_team = defaultdict(list)
        for team, a, b, now in raw:
            per_team[team].append([a, b, now])
        spans = []
        for team, lst in per_team.items():
            lst.sort(key=lambda x: x[0])
            m = []
            for a, b, now in lst:
                if m and (a - m[-1][1]).days <= STINT_GAP_DAYS:
                    m[-1][1] = max(m[-1][1], b); m[-1][2] = m[-1][2] or now
                else:
                    m.append([a, b, now])
            spans += [(team, a, b, now) for a, b, now in m]
        spans.sort(key=lambda s: s[1])
        merged = []
        for team, a, b, now in spans:
            if merged and (a - merged[-1][1]).days <= STINT_GAP_DAYS:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        days = sum((b - a).days for a, b in merged)
        months = round(days / 30.44, 1)
        periods = len(merged)
        now = any(s[3] for s in spans)
        recent = any((today - s[2]).days <= RECENT_DAYS for s in spans)
        p0 = round(54 * (1 - math.exp(-months / 13.6)), 1)
        p1 = 8 * max(0, min(periods - 1, 3))
        p2 = 10 if now else 5 if recent else 0
        score = round(p0 + p1 + p2)
        ve = None
        if i in vkey and j in vkey:
            ve = valve_edges.get(frozenset((vkey[i], vkey[j])))
        vt = {norm_team(t[0]): t[3] for t in ve["teams"]} if ve else {}
        seen = from_lineups.get((i, j), {})
        for t, n in seen.items():
            vt[norm_team(t)] = max(n, vt.get(norm_team(t)) or 0)
        teams = []
        for team, a, b, _ in spans:
            nt = norm_team(team)
            mcount = vt.get(nt) or next((c for k, c in vt.items() if k and nt and (k in nt or nt in k)), None)
            teams.append([team_name(team), month(a), month(b), mcount])
        edges.append([i, j, score, months, max(ve["n"] if ve else 0, sum(seen.values())), periods, 1 if now else 0, p0, p1, p2, teams])

    # Valve links only where Liquipedia can't speak for the pair (a player has no page)
    lp_pairs = set(pair_spans)
    extra = 0
    for key, ve in valve_edges.items():
        ka, kb = sorted(key)
        ia, ib = vmatch.get(ka), vmatch.get(kb)
        if ia is None or ib is None:
            continue
        if nodes[ia]["page"] and nodes[ib]["page"]:
            continue
        pair = (min(ia, ib), max(ia, ib))
        if pair in lp_pairs:
            continue
        months, periods, now = ve["months"], max(1, ve["periods"]), ve["now"]
        p0 = round(54 * (1 - math.exp(-months / 13.6)), 1)
        p1 = 8 * max(0, min(periods - 1, 3))
        p2 = 10 if now else 0
        edges.append([pair[0], pair[1], round(p0 + p1 + p2), months, ve["n"], periods, now, p0, p1, p2, ve["teams"]])
        extra += 1
    n_rep = sum(1 for n in nodes if n["contract"][12])
    print(f"Reported contract ends shown: {n_rep}" + (f"; passed but still on the team: {'; '.join(late_reported)}" if late_reported else ""))
    print(f"Links: {len(edges) - extra:,} from Liquipedia rosters, {extra:,} from Valve lineups (players without a Liquipedia page); "
          f"{sum(1 for p in from_lineups if p not in rostered):,} of the first only and {sum(1 for p in from_lineups if p in rostered):,} partly from Valve's lineups")

    # ---- coaches for the team builder: anyone with a coaching role on a pro-pool team
    # in the last three years, and which map players they coached (months together)
    COACH_ROLE = re.compile(r"coach", re.I)
    NOT_HEAD = re.compile(r"assistant|strategic|mental|performance|physical|positional", re.I)
    cutoff = today - timedelta(days=3 * 365)
    coaches = []
    for page, sts in stints_by_player.items():
        cs = [s for s in sts if COACH_ROLE.search(s["role"] or "") and not NOT_HEAD.search(s["role"] or "")
              and s["team"] in pro_teams and s["start"] and (s["current"] or (s["end"] and s["end"] >= cutoff))]
        if not cs:
            continue
        p = PEOPLE.get(page, {})
        cc = lp_cc(p) if p else None
        if not cc:
            continue
        nick = p.get("id") or max(cs, key=lambda s: s["start"])["id"] or page.split("_(")[0]
        cur = [s for s in cs if s["current"]]
        last = max(cs, key=lambda s: s["end"] or today)
        worked = defaultdict(float)
        for c in cs:
            c_end = c["end"] or today
            for j, ps in by_team.get(c["team"], []):
                a, b = max(c["start"], ps["start"]), min(c_end, ps["play_end"])
                if (b - a).days >= MIN_OVERLAP_DAYS:
                    worked[j] += (b - a).days / 30.44
        coaches.append([nick.replace("_", " "), cc, page if page in P or page in P_ROSTER else "", p.get("name") or "",
                        team_name(cur[0]["team"]) if cur else "", team_name(last["team"]),
                        sorted([[j, round(m, 1)] for j, m in worked.items()], key=lambda x: -x[1])])
    coaches.sort(key=lambda c: (c[4] == "", c[0].lower()))
    print(f"Coaches for the team builder: {len(coaches)} ({sum(1 for c in coaches if c[4])} with a team now)")

    regions = defaultdict(lambda: defaultdict(int))
    for p in P.values():
        cc = lp_cc(p)
        if cc and p.get("region"):
            regions[cc][p["region"]] += 1

    # ---- talent radar: young Liquipedia players plus the top of FACEIT's rankings
    def lp_now(page):
        """(status, team text) for any Liquipedia person, as for map players."""
        p = PEOPLE.get(page, {})
        sts = stints_by_player.get(page, [])
        cur = [s for s in sts if s["current"] and s["type"] == "player"]
        act = [s for s in cur if not s["benched"]]
        if act:
            return "signed", team_name(act[0]["team"])
        if cur:
            return "benched", team_name(cur[0]["team"])
        staff = [s for s in sts if s["current"] and s["type"] != "player"]
        if staff:
            return "staff", team_name(staff[0]["team"])
        last = max((s for s in sts if s["end"] and s["type"] == "player"), key=lambda s: s["end"], default=None)
        last_t = f"Last: {team_name(last['team'])}" if last else ""
        st = (p.get("status") or "").lower()
        if st == "active":
            return "free", last_t
        if st in ("inactive", "retired", "passed away"):
            return "retired", last_t
        return "unknown", last_t

    def lp_roles(page):
        ex = (P.get(page) or {}).get("extradata") or {}
        if isinstance(ex, dict):
            rs = ex.get("roles")
            if isinstance(rs, dict):
                return ", ".join(str(x) for _, x in sorted(rs.items()))
            if ex.get("role"):
                return ", ".join([ex["role"]] + ([ex["role2"]] if ex.get("role2") else []))
        return ""

    node_of_page = {n["page"]: i for i, n in enumerate(nodes) if n["page"]}
    page_of_pid, page_of_steam = {}, {}
    for page, p in P.items():
        fid, steam = profile_faceit(p)
        if fid:
            page_of_pid.setdefault(fid, page)
        for sid in steam:
            page_of_steam.setdefault(sid, page)
    pid_how = {}
    if F:
        for key, lk in F["links"].items():
            if lk.get("pid") and not key.startswith("nick:") and key in PEOPLE:
                page_of_pid.setdefault(lk["pid"], key)
                pid_how[lk["pid"]] = lk.get("how") or ""
    by_lp_nick = defaultdict(list)          # for FACEIT accounts with no link: same nickname and country
    for page, p in PEOPLE.items():
        for n_ in {p.get("id") or "", page.split("_(")[0]}:
            if norm(n_):
                by_lp_nick[(norm(n_), lp_cc(p) or "")].append(page)

    region_pos, country_pos, ranked = {}, {}, {}
    if F:
        for region, block in (F["rankings"].get("regions") or {}).items():
            for pos, pid, fnick, fcc, elo, lvl in block.get("items") or []:
                region_pos.setdefault(pid, (region, pos))
                ranked.setdefault(pid, (fnick, fcc, elo, lvl))
        for fcc_key, block in (F["rankings"].get("countries") or {}).items():
            for pos, pid, fnick, fcc, elo, lvl in block.get("items") or []:
                country_pos.setdefault(pid, pos)
                if pid not in region_pos and block.get("region"):
                    region_pos[pid] = (block["region"], None)
                ranked.setdefault(pid, (fnick, fcc, elo, lvl))

    rows, seen_pid, seen_page = [], set(), set()
    opponents = {}   # FACEIT id -> the stats against strong opponents (pack_opponents)

    def sane_kd(v):
        # FACEIT's all-time K/D is an average of each match's K/D, so one broken match can
        # blow it up (GHOST showed 7.92 over 5,577 matches on 18 Dec 2026, the next highest
        # was under 3). Anything above 4 is left out rather than shown.
        return v if v is not None and 0 < v <= 4 else None

    def faceit_cols(pid):
        if not pid or not F:
            return ["", "", None, None, "", None, None, None, None, None, None, "", None, ""]
        fp = F["players"].get(pid) or {}
        dt = F["details"].get(pid) or {}
        reg = region_pos.get(pid) or (fp.get("region") or "", None)
        rk = F["ranks"].get(pid) or {}
        if reg[1] is None and (rk.get("t") or "") > fc_start:
            reg = (reg[0], rk.get("pos"))
        rk = ranked.get(pid) or ("", "", None, None)
        elo = fp.get("elo") if fp.get("elo") is not None else rk[2]
        return [pid, fp.get("nick") or rk[0], elo, fp.get("lvl") if fp.get("lvl") is not None else rk[3],
                reg[0], reg[1], country_pos.get(pid), dt.get("m"), sane_kd(dt.get("kd")), dt.get("hs"), dt.get("wr"),
                dt.get("last") or "", elo_change(F["elo"].get(pid) or [], today, start=fc_start), fp.get("since") or ""]

    def roster_days(page):
        """Days on player rosters over a whole career (stand-ins and benches count)."""
        return sum(((s["end"] or today) - s["start"]).days for s in stints_by_player.get(page, [])
                   if s["type"] == "player" and s["start"])

    def add_row(nick, cc, age, cat, ni, page, status, team, roles, pid, how):
        # Up and coming is for players who have barely played in a team (Tim, 14 Dec 2026):
        # Liquipedia players outside the pool with a year or more on rosters are left out
        if cat == "lp" and page and roster_days(page) >= UPCOMING_MAX_ROSTER_DAYS:
            return
        if is_out(pid, page):
            return
        if page and page in w_players:
            return
        rows.append([nick, cc, age, cat, ni, page or "", status, team, roles] + faceit_cols(pid) + [how]
                    + [pack_form(F["form"].get(pid)) if F and pid else []])
        rows[-1] += [[], pack_detail(F["detail"].get(pid)) if F and pid else [],
                     1 if old_elo(pid) else 0, []]   # 25 flags (filled later), 26 detail, 27 last season's Elo, 28 opponents
        vs = pack_opponents(F["detail"].get(pid), fc_start) if F and pid else []
        if vs:
            opponents[pid] = vs
            rows[-1][28] = [vs[0][2], vs[0][1]]
        if pid:
            seen_pid.add(pid)
        if page:
            seen_page.add(page)

    # the account someone on Liquipedia plays on, by the Steam ID on their profile (accounts.by_steam)
    plays_on = {}
    if F:
        def last_match(pid):
            return (F["form"].get(pid) or {}).get("last") or (F["details"].get(pid) or {}).get("last") or ""
        own = {page: fid for page, p in P.items() if (fid := profile_faceit(p)[0])}
        for key, lk in F["links"].items():
            if lk.get("pid") and key in P:
                own.setdefault(key, lk["pid"])
        plays_on, by_sid, second = accounts.by_steam({pid: a[2] for pid, a in ranked.items()}, F["players"], page_of_steam, own, last_match, hand)
        plays_on = {page: pid for page, pid in plays_on.items() if not is_out(pid, page)}
        moved = 0
        for page, pid in plays_on.items():
            i = node_of_page.get(page)
            if i is not None:
                fnick, _, elo, lvl = ranked[pid]
                fp = F["players"][pid]
                nodes[i]["faceit"] = [pid, fp.get("nick") or fnick, fp["elo"] if fp.get("elo") is not None else elo,
                                      fp["lvl"] if fp.get("lvl") is not None else lvl, "steam"] + ([1] if old_elo(pid) else [])
                moved += 1
        known = sum(bool((F["players"].get(pid) or {}).get("steam")) for pid in ranked)
        print(f"Steam IDs: known for {known:,} of {len(ranked):,} ranked accounts, {by_sid:,} belong to someone on Liquipedia. "
              f"{len(plays_on)} get an account they didn't have or play on now ({moved} of them on the map), {second} are a second account and stay out")

    # pros without an account whose nickname one of the ranked accounts has
    if F:
        ranked_as = {pid: (a[0], a[1], a[2], a[3], (region_pos.get(pid) or ("",))[0]) for pid, a in ranked.items()}
        taken = {n["faceit"][0] for n in nodes if n["faceit"]} | set(page_of_pid)
        nicks = defaultdict(set)
        for page, p in PEOPLE.items():
            for x in (p.get("id") or "", page.split("_(")[0]):
                nicks[x.lower()].add(page)
        for n in nodes:
            nicks[n["nick"].lower()].add(n["page"] or n["id"])
        got = accounts.by_nickname([(i, n["nick"], n["cc"] if n["natsrc"] in ("lp", "lookup") else "", vpart.get(n["cc"], (pool[n["id"]]["valve"] or {}).get("part")))
                                    for i, n in enumerate(nodes)
                                    if not n["faceit"] and n["status"] in ("signed", "benched", "free") or not n["faceit"] and n["last"] >= (today - timedelta(days=180)).isoformat()],
                                   ranked_as, taken, {k: len(v) for k, v in nicks.items()}, vpart)
        for i, pid in got.items():
            fnick, fcc, elo, lvl, _ = ranked_as[pid]
            if is_out(pid, node_key(nodes[i])):
                out_pids.add(pid.lower())      # most likely theirs: not on the profile, and not a prospect without a name either
            else:
                nodes[i]["faceit"] = [pid, fnick, elo, lvl, "name"] + ([1] if old_elo(pid) else [])
        print(f"FACEIT accounts found by nickname in the rankings: {len(got)}")
        # the same with signs ignored (-wazak), for those whose teammates are from the account's country
        taken |= set(got.values())
        bare, lands = defaultdict(set), defaultdict(list)
        for k, v in nicks.items():
            bare[accounts.plain(k)] |= v
        known = lambda n: n["natsrc"] in ("lp", "lookup")
        on_team = lambda n: n["now"] if n["status"] in ("signed", "benched") else ""
        for n in nodes:
            if on_team(n) and known(n):
                lands[on_team(n)].append(n["cc"])
        got = accounts.by_teammates([(i, n["nick"], n["cc"] if known(n) else "", on_team(n)) for i, n in enumerate(nodes) if not n["faceit"] and on_team(n)],
                                    ranked_as, taken, {k: len(v) for k, v in bare.items()}, lands)
        for i, pid in got.items():
            fnick, fcc, elo, lvl, _ = ranked_as[pid]
            if is_out(pid, node_key(nodes[i])):
                out_pids.add(pid.lower())      # most likely theirs: not on the profile, and not a prospect without a name either
            else:
                nodes[i]["faceit"] = [pid, fnick, elo, lvl, "name"] + ([1] if old_elo(pid) else [])
        print(f"FACEIT accounts found by nickname and the teammates' country: {len(got)}")

    # unclear status, but still playing: they're in the Players list like the active ones (Tim, 25 Dec 2026)
    if F:
        for n in nodes:
            last = (F["details"].get(n["faceit"][0]) or {}).get("last") or "" if n["faceit"] else ""
            if n["status"] == "unknown" and last >= (today - timedelta(days=UNCLEAR_ACTIVE_DAYS)).isoformat():
                n["faceit_last"] = last
        print(f"Status unclear but active on FACEIT: {sum('faceit_last' in n for n in nodes)}")

    # 1. map players who are young or have FACEIT numbers
    for i, n in enumerate(nodes):
        age = age_on(n["birth"], today)
        pid = n["faceit"][0] if n["faceit"] else ""
        has_elo = bool(n["faceit"]) and n["faceit"][2] is not None
        if (age is not None and age <= RADAR_MAX_AGE) or has_elo or (pid and pid in ranked):
            add_row(n["nick"], n["cc"], age, "pool", i, n["page"], n["status"], n["now"], n["roles"], pid,
                    n["faceit"][4] if n["faceit"] else "")
    # 2. young active Liquipedia players outside the pool
    for page, p in P.items():
        if page in seen_page or (p.get("type") or "").lower() != "player" or (p.get("status") or "").lower() != "active":
            continue
        age = age_on(p.get("birthdate") or "", today)
        if age is None or age > RADAR_MAX_AGE:
            continue
        st, team = lp_now(page)
        fid = profile_faceit(p)[0]
        pid = plays_on.get(page) or fid or next((k for k, v in page_of_pid.items() if v == page), "")
        add_row(p.get("id") or page, lp_cc(p) or "xx", age, "lp", -1, page, st, team, lp_roles(page), pid,
                "steam" if page in plays_on else "liquipedia" if fid else pid_how.get(pid, ""))
    # 3. the top of FACEIT's rankings that isn't in yet
    for pid, (fnick, fcc, elo, lvl) in ranked.items():
        if pid in seen_pid:
            continue
        fp = (F["players"].get(pid) or {}) if F else {}
        page = page_of_pid.get(pid) or page_of_steam.get(fp.get("steam") or "")
        how = "liquipedia" if pid in page_of_pid and not pid_how.get(pid) else pid_how.get(pid) or ("steam" if page else "")
        if not page:
            cands = sorted(set(by_lp_nick.get((norm(fnick), fcc), [])))
            if len(cands) == 1:
                page, how = cands[0], "name"
        if page and page in seen_page:
            continue
        if page and page in node_of_page:
            i = node_of_page[page]
            n = nodes[i]
            add_row(n["nick"], n["cc"], age_on(n["birth"], today), "pool", i, page, n["status"], n["now"], n["roles"], pid, how)
        elif page:
            pp = PEOPLE.get(page, {})
            st, team = lp_now(page)
            add_row(pp.get("id") or page.split("_(")[0], lp_cc(pp) or fcc or "xx", age_on(pp.get("birthdate") or "", today),
                    "lp", -1, page, st, team, lp_roles(page), pid, how)
        else:
            add_row(fnick, fcc or "xx", None, "none", -1, "", "", "", "", pid, "")
    # only FACEIT level 10 players are worth scouting here (Tim, 1 Dec 2026)
    rows = [r for r in rows if r[12] == 10]
    radar_flags(rows, today)
    add_consistency(rows)
    add_kills(rows, F["form"] if F else {})
    guess_roles(rows)
    print(f"HLTV link: {mark_hltv(rows, {x for n in nodes for x in (n['nick'], n['page'])}):,} talents")
    for r in rows:
        r.append(pack_read(F["form"].get(r[9]), F["detail"].get(r[9])) if F and r[9] else [])
    radar_cc = {}
    for r in rows:
        cc = r[1]
        if cc and cc not in radar_cc:
            name = C.names.get(cc)
            if not name:
                try:
                    name = pycountry.countries.get(alpha_2=cc.upper()).name
                except (AttributeError, LookupError, KeyError):
                    name = cc.upper()
            radar_cc[cc] = name
    samples = {r[9]: s for r in rows if F and r[9] and (s := pack_samples(F["form"].get(r[9])))}
    had = ROOT / "map" / "queue.json"
    queue = queue_for(F["pairs"] if F else {}, {r[9] for r in rows if r[9]}, json.loads(had.read_text(encoding="utf-8")) if had.exists() else None)
    radar = {
        "queue": len(queue["rows"]),     # how many duos there are in queue.json: 0 hides them on the page
        "updated": today.strftime("%-d %b %Y"),
        "faceit_updated": (F["state"].get("finished_at") or "")[:10] if F else "",
        # when the FACEIT season started, its number, and how far down each region's ranking was read
        "season": [fc_start, season_no(fc_start)],
        # how many matches the form figures (field 24) are from, as fetched for most of them
        "window": Counter((F["form"].get(r[9]) or {}).get("w", 100) for r in rows if r[24]).most_common(1)[0][0] if F and any(r[24] for r in rows) else 0,
        # the other numbers of matches there are figures for, in samples.json
        "samples": sorted({int(k) for v in samples.values() for k in v}),
        "countries": dict(sorted(radar_cc.items())),
        # 0 nick, 1 cc, 2 age, 3 where (pool / lp / none), 4 map index or -1, 5 Liquipedia page,
        # 6 status, 7 team now or "Last: team", 8 roles, 9 FACEIT id, 10 FACEIT nickname, 11 Elo,
        # 12 level, 13 FACEIT region, 14 region rank, 15 country rank, 16 matches, 17 K/D,
        # 18 headshot %, 19 win %, 20 last match, 21 Elo change over 30 days, 22 FACEIT since,
        # 23 how the FACEIT account was linked, 24 form from the last "window" FACEIT 5v5 matches
        # [matches, in the last 30 days, win %, ADR median, ADR worst 10%, ADR best 10%,
        # ADR in losses, ADR last 20 minus before, kills per round, multi-kill rounds per 100,
        # headshot %, maps played 5+ times, K/D, swing between matches (cv), consistency 0-100
        # (share of talents who swing more), kills per match] or [] (under 20 such matches), 25 flags
        # ("new" = FACEIT account under 6 months old and not on Liquipedia), 26 from single
        # matches (up to the last 50, highest Elo first) [maps, rounds, opening duels per 100 rounds,
        # opening duels won %, clutches (1v1 + 1v2) won %, clutches, utility damage per round,
        # enemies flashed per round, flashes that blinded %, sniper share of kills %, role guess]
        # or [], 27 1 = the Elo is from an earlier season: the player isn't ranked in this one yet,
        # 28 [the opponents' average Elo, over how many matches this season] or [] (under 10 such matches),
        # 29 the nickname to look for on HLTV, or "" (scripts/hltv.py)
        # 30 the days the form and Impact were read (pack_read), or []
        "rows": rows,
    }
    # the same stats against strong opponents only, loaded after the list itself
    (ROOT / "map" / "opponents.json").write_text(json.dumps({"keys": OPP_KEYS, "rows": {r[9]: opponents[r[9]] for r in rows if r[9] in opponents}},
                                                           separators=(",", ":")), encoding="utf-8")
    # and from another number of matches, loaded when one is chosen
    (ROOT / "map" / "samples.json").write_text(json.dumps({"keys": SAMPLE_KEYS, "rows": samples}, separators=(",", ":")), encoding="utf-8")
    # who queues together often, for Duos & trios
    (ROOT / "map" / "queue.json").write_text(json.dumps(queue, separators=(",", ":")), encoding="utf-8")
    (ROOT / "map" / "radar.json").write_text(json.dumps(radar, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    cats = Counter(r[3] for r in rows)
    print(f"Talent radar (Up and coming): {len(rows):,} players ({cats['pool']} in the pro pool, {cats['lp']} on Liquipedia outside it, {cats['none']} FACEIT accounts not on Liquipedia)")
    linked = sum(1 for n in nodes if n["faceit"])
    with (BUILD_DIR / "faceit_review.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["nick", "country", "liquipedia_page", "faceit_link"])     # no FACEIT data: this file is public
        for n in sorted(nodes, key=lambda n: (bool(n["faceit"]), n["cc"], n["nick"].lower())):
            if not n["faceit"] or n["faceit"][4] in ("name", "nickname"):
                w.writerow([n["nick"], n["cc"], n["page"], n["faceit"][4] if n["faceit"] else "not linked"])
    print(f"FACEIT accounts linked for {linked:,} of {len(nodes):,} map players (review: data/build/faceit_review.csv)")

    # profiles (careers, team ranks, contract estimates for the page) and the Market: Liquipedia and Valve only
    build_profiles(ROOT, today, nodes, stints_by_player, transfers, PEOPLE, C.code,
                   norm, norm_team, team_name, parse_date)

    graph = {
        "updated": today.strftime("%-d %b %Y"),
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "lastdata": today.isoformat(),
        "countries": {cc: C.names[cc] for cc in sorted({n["cc"] for n in nodes} | {c[1] for c in coaches}) if cc in C.names}
                     | ({"xx": "Country not known"} if any(n["cc"] == "xx" for n in nodes) else {}),
        "old_clusters": old_clusters,
        "nodes": nodes,
        "edges": edges,
        "coaches": coaches,
        "regions": {cc: max(r.items(), key=lambda kv: kv[1])[0] for cc, r in regions.items()},
        "valve": vrs_summary,
        "stats": {"players": len(nodes), "matched": matched, "renamed_merged": len(alias), "valve_pool": len(valve),
                  "free_agents_added": added, "on_roster_added": on_roster, "natsrc": dict(src_count),
                  "links_lp": len(edges) - extra, "links_valve": extra, "faceit_linked": linked,
                  "contracts": est.n},
    }
    (BUILD_DIR / "graph.json").write_text(json.dumps(graph, ensure_ascii=False, default=str), encoding="utf-8")

    with (BUILD_DIR / "match_review.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["valve_nick", "valve_country", "liquipedia_page", "issue", "candidates"])
        w.writerows(review)
    with (BUILD_DIR / "players.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["nick", "liquipedia_page", "country", "nationality_source", "status", "team", "roles", "birthdate", "valve_best_rank"])
        for n in sorted(nodes, key=lambda n: (n["cc"], n["nick"].lower())):
            w.writerow([n["nick"], n["page"], n["cc"], n["natsrc"], n["status"], n["now"], n["roles"], n["birth"], n["best"] if n["best"] < 999 else ""])
    print(f"Review: {len(review)} rows in data/build/match_review.csv")

    subprocess.run(["node", str(ROOT / "scripts" / "layout" / "layout.mjs"), str(BUILD_DIR / "graph.json"), str(OUT)], check=True)
    build_lists(ROOT, {node_key(n) for n in nodes if is_out(key=node_key(n))})      # which list each player is in; reads the finished files


if __name__ == "__main__":
    main()
