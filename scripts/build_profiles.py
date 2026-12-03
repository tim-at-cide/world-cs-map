"""Player profiles and the Market, for build_map.py.

Called at the end of build_map.py with what it has already worked out, so every map
build writes these files too. Only Liquipedia and Valve data goes in (no FACEIT), so
the files can also be rebuilt locally without touching map/data.json.

Writes
  map/extra.json    loaded with the map: per player the current team's Valve rank and a
                    copy of the contract estimate (contract_model.py: chance of leaving
                    within 6 / 12 months, warning signs, reported end), so the page has
                    it even while map/data.json is from an older build; and Valve's
                    region for each country (VRS)
  map/careers.json  loaded with the first profile: every Liquipedia roster stint, and
                    the team's Valve rank in each monthly table the player was on
  map/market.json   loaded with the Market tab: Liquipedia transfers of the last 120 days

Players are keyed like the page does: Liquipedia page, else "nickname|country".
"""
from __future__ import annotations

import gzip
import json
import re
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from build_extras import LOAN_ROLE, TEMP_ROLE

TRANSFER_DAYS = 120
# like build_map's norm_team, but academy and junior teams stay apart from the main team
NOISE = re.compile(r"\b(team|esports?|gaming|club|gg|org|cs|cs2|csgo)\b")


def strict_team(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)", " ", s.replace("_", " "))
    return re.sub(r"[^a-z0-9]", "", NOISE.sub(" ", s))


def load_valve(root: Path):
    f = root / "data" / "complement" / "valve_standings.json.gz"
    if not f.exists():
        return None
    with gzip.open(f, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def ym(d) -> str:
    return d.strftime("%Y-%m") if d else ""


def key_of(n: dict) -> str:
    return n["page"] or f"{n['nick']}|{n['cc']}"


def build_profiles(root: Path, today: date, nodes: list[dict], stints_by_player: dict, transfers: list[dict],
                   people: dict, country_code, norm, norm_team, team_name, parse_date, vrs_top: int = 150) -> None:
    V = load_valve(root)
    snaps = V["snapshots"] if V else {}
    dates = sorted(snaps)
    latest = dates[-1] if dates else ""
    keys = [key_of(n) for n in nodes]

    # ---- the team's Valve rank in every monthly table a player was on
    by_name = defaultdict(set)
    for i, n in enumerate(nodes):
        for x in {n["nick"], n.get("vnick") or "", (n["page"] or "").split("_(")[0]}:
            if norm(x):
                by_name[norm(x)].add(i)

    def on_team(i: int, team: str, when: date) -> bool:
        nt = strict_team(team)
        for s in stints_by_player.get(nodes[i]["page"], []) if nodes[i]["page"] else []:
            if s["type"] != "player" or not s["start"]:
                continue
            st = strict_team(s["team"])
            same = st == nt or (len(nt) >= 5 and len(st) >= 5 and (nt in st or st in nt))
            if same and s["start"] - timedelta(days=45) <= when <= (s["end"] or today) + timedelta(days=45):
                return True
        return False

    series = defaultdict(dict)       # node index -> {YYYY-MM: (rank, team)}
    for d in dates:
        when = date.fromisoformat(d)
        for rank, _pts, team, roster in snaps[d]:
            for nick in roster:
                cands = sorted(by_name.get(norm(nick), ()))
                if len(cands) > 1:
                    cands = [i for i in cands if on_team(i, team, when)] or [i for i in cands if norm(nodes[i].get("vnick") or "") == norm(nick)]
                if len(cands) == 1:
                    series[cands[0]][d[:7]] = (rank, team)

    # ---- the current team's rank in Valve's latest table, by team name
    team_rank = {}
    for rank, _pts, team, _roster in snaps.get(latest, []):
        team_rank.setdefault(strict_team(team), (rank, team))

    def rank_of(name: str):
        """(rank, Valve's name) of a team in Valve's latest table, by name; or None."""
        nt = strict_team(name)
        if not nt:
            return None
        if nt in team_rank:
            return team_rank[nt]
        hits = {v for k, v in team_rank.items() if len(nt) >= 5 and len(k) >= 5 and (nt in k or k in nt)}
        return hits.pop() if len(hits) == 1 else None

    def current_rank(i: int, n: dict):
        if n["status"] not in ("signed", "benched"):
            return None
        names = {n["now"]}
        c = n["contract"]
        if c and c[1] == "loan" and c[5]:
            names.add(c[5])
        for name in names:
            hit = rank_of(name)
            if hit:
                return hit
        last = series[i].get(latest[:7]) if latest else None
        return last

    # ---- per player: the current team's rank, and the contract estimate from data.json's
    # contract field ([9] 6-month %, [10] 12-month %, [11] signs, [12] reported end, [13] source,
    # [3] month by which it's even odds they've left)
    extra, n_rank = {}, 0
    for i, n in enumerate(nodes):
        c = n["contract"] or []
        cr = current_rank(i, n)
        n_rank += cr is not None
        get = lambda k: c[k] if len(c) > k else None
        row = [cr[0] if cr else None, cr[1] if cr else "", get(9), get(10), get(11) or "", get(12) or "", get(13) or "", get(3) or ""]
        if any(v not in (None, "") for v in row):
            extra[keys[i]] = row

    vrs = (V or {}).get("regions") or {}
    out = {
        "updated": today.strftime("%-d %b %Y"),
        "vrs_date": latest,
        # Valve's region for each country: 0 Europe, 1 Americas, 2 Asia, -1 Africa (counted
        # toward the lowest-priority region on the roster)
        "vrs": dict(sorted(vrs.items())),
        # key -> [current team's Valve rank, Valve's team name, % chance of leaving within 6
        # months, within 12 months, warning signs, reported contract end, its source, month by
        # which it's even odds they've left]
        "p": extra,
    }
    (root / "map" / "extra.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # ---- careers
    careers = {}
    for i, n in enumerate(nodes):
        sts = []
        for s in sorted(stints_by_player.get(n["page"], []) if n["page"] else [], key=lambda s: (s["start"] or date.min, s["team"])):
            if not s["start"]:
                continue
            if s["end"] and not s["current"] and (s["end"] - s["start"]).days < 7:
                continue
            flag = "loan" if (s.get("loanedto") or LOAN_ROLE.search(s["role"] or "")) else "temp" if TEMP_ROLE.search(s["role"] or "") else ""
            # [team, from, to ("" = now), "p" player / "s" staff, role, benched from, loan or temp]
            sts.append([team_name(s["team"]), ym(s["start"]), "" if s["current"] else ym(s["end"]),
                        "p" if s["type"] == "player" else "s", s["role"] or "",
                        ym(s["inactive"]) if s.get("inactive") and s["inactive"] >= s["start"] else "", flag])
        ser = series.get(i) or {}
        teams = sorted({t for _, t in ser.values()})
        tix = {t: k for k, t in enumerate(teams)}
        if sts or ser:
            careers[keys[i]] = {"s": sts, "t": teams, "r": [[m, r, tix[t]] for m, (r, t) in sorted(ser.items())]}
    (root / "map" / "careers.json").write_text(json.dumps({"updated": out["updated"], "vrs_date": latest, "p": careers},
                                                          ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # ---- the Market: recent transfers of map players or into and out of Valve top-150 teams
    top = {strict_team(t) for r, _p, t, _ro in snaps.get(latest, []) if r <= vrs_top}
    node_of = {}
    for i, n in enumerate(nodes):
        if n["page"]:
            node_of[n["page"]] = i
            node_of.setdefault(norm(n["page"].split("_(")[0]), i)
    cutoff = today - timedelta(days=TRANSFER_DAYS)
    feed = []
    for t in transfers:
        if t.get("namespace", 0) != 0 or not t.get("player"):
            continue
        d = parse_date(t.get("date"))
        if not d or d < cutoff or d > today + timedelta(days=1):
            continue
        page = t["player"].replace(" ", "_")
        i = node_of.get(page)
        if i is None:
            i = node_of.get(norm(page.split("_(")[0])) if page not in people else None
        frm, to = team_name(t.get("fromteam") or ""), team_name(t.get("toteam") or "")
        big = strict_team(frm) in top or strict_team(to) in top
        if i is None and not big:
            continue
        ex = t.get("extradata") if isinstance(t.get("extradata"), dict) else {}
        ref = t.get("reference") if isinstance(t.get("reference"), dict) else {}
        url = next((v for k, v in sorted(ref.items()) if not k.endswith("type") and isinstance(v, str) and v.startswith("http")), "")
        nick = ex.get("displayname") or (nodes[i]["nick"] if i is not None else page.split("_(")[0].replace("_", " "))
        cc = nodes[i]["cc"] if i is not None else (country_code(t.get("nationality") or "") or "xx")
        rf, rt = rank_of(frm), rank_of(to)
        feed.append([d.isoformat(), keys[i] if i is not None else "", nick, cc, frm, to,
                     t.get("role1") or "", t.get("role2") or "", url, rf[0] if rf else None, rt[0] if rt else None])
    feed.sort(key=lambda r: (r[0], r[4], r[5], r[2].lower()), reverse=True)
    market = {"updated": out["updated"], "since": cutoff.isoformat(), "vrs_date": latest,
              # [date, player key or "", nickname, country, from team, to team, role at the old
              # team, role at the new team, source link, Valve rank of the old team, of the new team]
              "transfers": feed}
    (root / "map" / "market.json").write_text(json.dumps(market, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Profiles: {len(careers):,} careers, current team rank for {n_rank:,}; Market: {len(feed):,} transfers since {cutoff}")
