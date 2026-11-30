#!/usr/bin/env python3
"""Build the World CS Map's data from Liquipedia, complemented where needed.

Sources, in order of trust
  1. Liquipedia (data/liquipedia/*.json.gz): who each player is, nationality, status,
     current team, roles, birth date, and every roster stint with dates. Links between
     players come from shared roster time on Liquipedia, over whole careers.
  2. Valve ranking data, via the earlier maps (data/complement/valve_*.json): team rank
     and points, ranked matches. Liquipedia has no rankings, so this only adds to it.
  3. Earlier nationality lookups (same files): only for players Liquipedia has no
     nationality for, or players with no Liquipedia page.

Players on the map: everyone in the Valve pro pool (on a Valve-ranked roster since
2024), plus active free agents: Liquipedia lists them as active, they have no team,
and they left a team in the last 12 months that a pro-pool player has played for.

Writes data/build/graph.json, then runs scripts/layout/layout.mjs to place countries
and players, which writes map/data.json. Review files go to data/build/.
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
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import pycountry

ROOT = Path(__file__).resolve().parent.parent
LP_DIR = ROOT / "data" / "liquipedia"
COMP_DIR = ROOT / "data" / "complement"
BUILD_DIR = ROOT / "data" / "build"
OUT = ROOT / "map" / "data.json"

FREE_AGENT_WINDOW = 365     # days since leaving a team, for active free agents
MIN_OVERLAP_DAYS = 14       # shorter shared roster time doesn't make a link
STINT_GAP_DAYS = 31         # breaks shorter than this don't count as a new stint
RECENT_DAYS = 365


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


# ------------------------------------------------------------------- build

def main() -> None:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    state = json.loads((LP_DIR / "_state.json").read_text()) if (LP_DIR / "_state.json").exists() else {}
    finished = [state.get(t, {}).get("finished_at") for t in ("player", "squadplayer")]
    if not all(finished):
        sys.exit("The Liquipedia pull isn't finished yet (player and squadplayer tables needed).")
    today = max(datetime.fromisoformat(f).date() for f in finished)

    comp_countries, valve, valve_edges, old_clusters = load_complement()
    C = Countries(comp_countries)

    lp_players = [p for p in load_gz("player") if p.get("namespace", 0) == 0]
    squad = [s for s in load_gz("squadplayer") if s.get("namespace", 0) == 0]
    print(f"Liquipedia: {len(lp_players):,} players, {len(squad):,} roster rows")

    P = {p["pagename"]: p for p in lp_players}
    stints_by_player = defaultdict(list)    # page -> stints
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
        stints_by_player[link].append({
            "team": s["pagename"], "type": (s.get("type") or "player").lower(),
            "start": start, "end": end, "play_end": play_end, "status": status,
            "current": current, "benched": current and (status == "inactive" or inactive is not None),
            "role": s.get("role") or "", "id": s.get("id") or "",
        })

    # ---- match Valve players to Liquipedia pages
    by_nick = defaultdict(set)
    for page, p in P.items():
        for n in [p.get("id"), page.split("_(")[0]] + re.split(r"[,;/]", p.get("alternateid") or ""):
            if n and norm(n):
                by_nick[norm(n)].add(page)
    for page, sts in stints_by_player.items():
        for s in sts:
            if s["id"] and norm(s["id"]):
                by_nick[norm(s["id"])].add(page)

    def lp_cc(p):
        return C.code(p.get("nationality") or "")

    def candidate_score(v, page):
        p = P.get(page)
        if not p:
            return -9
        sc = 0
        if lp_cc(p) == v["cc"]:
            sc += 3
        lp_teams = {norm_team(s["team"]) for s in stints_by_player.get(page, [])}
        vt = {norm_team(t) for t in v["teams"] if t}
        sc += 2 * len({t for t in vt if t and any(t == x or (len(t) > 3 and (t in x or x in t)) for x in lp_teams)})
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
    for key, v in valve.items():
        cands = [c for c in by_nick.get(norm(v["nick"]), set()) if c in P]
        cands_of[key] = cands
        for c in cands:
            options.append((candidate_score(v, c), -v["tier"], key, c))
    options.sort(key=lambda o: (-o[0], o[1]))
    used: dict[str, str] = {}
    for sc, _, key, page in options:
        if sc < 3 or match[key] or page in used:
            continue
        match[key] = page
        used[page] = key
    review = []
    for key, v in valve.items():
        cands = sorted(cands_of[key], key=lambda c: -candidate_score(v, c))
        if not cands:
            review.append([v["nick"], v["cc"], "", "no Liquipedia page with this nickname", ""])
        elif not match[key]:
            why = f"page taken by {valve[used[cands[0]]]['nick']} ({valve[used[cands[0]]]['cc']})" if cands[0] in used else f"weak match (score {candidate_score(v, cands[0])})"
            review.append([v["nick"], v["cc"], cands[0], why, " | ".join(cands[:5])])
        elif len(cands) > 1 and candidate_score(v, cands[1]) == candidate_score(v, match[key]) and cands[1] != match[key]:
            review.append([v["nick"], v["cc"], match[key], "tie between pages; check", " | ".join(cands[:5])])

    matched = sum(1 for m in match.values() if m)
    print(f"Valve pro pool: {len(valve):,} players, {matched:,} matched to Liquipedia")

    # ---- pool: Valve pro pool + active free agents
    pool: dict[str, dict] = {}      # node id -> info
    for key, v in valve.items():
        nid = match[key] or f"valve:{key}"
        pool[nid] = {"valve": v, "page": match[key], "vkey": key}
    pro_teams = {s["team"] for nid, info in pool.items() if info["page"] for s in stints_by_player.get(info["page"], [])}

    added = 0
    for page, p in P.items():
        if page in pool or (p.get("type") or "").lower() != "player":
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

    # ---- nodes
    nodes = []
    index = {}
    src_count = defaultdict(int)
    for nid, info in pool.items():
        v, page = info["valve"], info["page"]
        p = P.get(page) if page else None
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
            nat_src = "est" if v["est"] else "lookup"
            others, roles, name, birth, earnings = [], [], "", None, 0
            status = {"signed": "signed", "free": "free"}.get(v["status"], "unknown")
            now = v["now"]
        src_count[nat_src] += 1
        index[nid] = len(nodes)
        nodes.append({
            "id": nid, "nick": nick, "cc": cc, "est": 1 if nat_src == "est" else 0,
            "tier": v["tier"] if v else 0, "best": v["best"] if v else 999,
            "bteam": v["bteam"] if v else "", "bdate": v["bdate"] if v else "",
            "status": status, "now": now, "last": v["last"] if v else "", "m": v["m"] if v else 0,
            "r": v["r"] if v else 2.4,
            "page": page or "", "name": name, "birth": birth.isoformat() if birth else "",
            "roles": ", ".join(roles), "natsrc": nat_src, "cc2": ",".join(others), "earn": earnings,
            "team_key": norm_team(now.replace("Last: ", "")) if now else "",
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
        p1 = 8 * min(periods - 1, 3)
        p2 = 10 if now else 5 if recent else 0
        score = round(p0 + p1 + p2)
        ve = None
        if i in vkey and j in vkey:
            ve = valve_edges.get(frozenset((vkey[i], vkey[j])))
        vt = {norm_team(t[0]): t[3] for t in ve["teams"]} if ve else {}
        teams = []
        for team, a, b, _ in spans:
            nt = norm_team(team)
            mcount = vt.get(nt) or next((c for k, c in vt.items() if k and nt and (k in nt or nt in k)), None)
            teams.append([team_name(team), month(a), month(b), mcount])
        edges.append([i, j, score, months, ve["n"] if ve else 0, periods, 1 if now else 0, p0, p1, p2, teams])

    # Valve links only where Liquipedia can't speak for the pair (a player has no page)
    lp_pairs = set(pair_spans)
    extra = 0
    for key, ve in valve_edges.items():
        ka, kb = tuple(key)
        ia, ib = vmatch.get(ka), vmatch.get(kb)
        if ia is None or ib is None:
            continue
        if nodes[ia]["page"] and nodes[ib]["page"]:
            continue
        pair = (min(ia, ib), max(ia, ib))
        if pair in lp_pairs:
            continue
        months, periods, now = ve["months"], ve["periods"], ve["now"]
        p0 = round(54 * (1 - math.exp(-months / 13.6)), 1)
        p1 = 8 * min(periods - 1, 3)
        p2 = 10 if now else 0
        edges.append([pair[0], pair[1], round(p0 + p1 + p2), months, ve["n"], periods, now, p0, p1, p2, ve["teams"]])
        extra += 1
    print(f"Links: {len(edges) - extra:,} from Liquipedia rosters, {extra:,} from Valve lineups (players without a Liquipedia page)")

    graph = {
        "updated": today.strftime("%-d %b %Y"),
        "lastdata": today.isoformat(),
        "countries": {cc: C.names[cc] for cc in sorted({n["cc"] for n in nodes}) if cc in C.names},
        "old_clusters": old_clusters,
        "nodes": nodes,
        "edges": edges,
        "stats": {"players": len(nodes), "matched": matched, "valve_pool": len(valve),
                  "free_agents_added": added, "natsrc": dict(src_count),
                  "links_lp": len(edges) - extra, "links_valve": extra},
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
    print(f"Review: {len(review)} Valve players need a look (data/build/match_review.csv)")

    subprocess.run(["node", str(ROOT / "scripts" / "layout" / "layout.mjs"), str(BUILD_DIR / "graph.json"), str(OUT)], check=True)


if __name__ == "__main__":
    main()
