"""Contract estimates, FACEIT links and the talent radar, for build_map.py.

Contracts
  Real contract dates in Counter-Strike aren't public. What is public: when a player
  joined (Liquipedia rosters), loans and benchings, and the transfer announcement.
  The chance of leaving within 6 and 12 months, and when, comes from
  contract_model.py, learned from Liquipedia roster history and checked against what
  really happened (scripts/contract_backtest.py, docs/contract-backtest.md).
  Contract ends that a team or player announced publicly come from
  data/contracts/reported.csv, kept by hand.

FACEIT
  data/faceit/ comes from scripts/fetch_faceit.py. A map player's FACEIT account is
  the one linked on their Liquipedia profile, else one found by Steam ID, else an
  exact nickname match in the same country (marked "name").

Talent radar (map/radar.json)
  Young players (23 or under) from Liquipedia, in the pro pool or not, plus the top
  of FACEIT's rankings per region and country. FACEIT accounts are matched to
  Liquipedia where possible; the rest show as "not on Liquipedia".
"""
from __future__ import annotations

import gzip
from bisect import bisect_left, bisect_right
import json
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

LOAN_ROLE = re.compile(r"loan", re.I)
TEMP_ROLE = re.compile(r"stand-?in|trial|substitute|backup", re.I)
STAFF_ROLE = re.compile(r"coach|analyst|manager|psycholog|owner|ceo|founder|director|trainer|physio|staff|content|streamer|caster", re.I)
RADAR_MAX_AGE = 23
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
STEAM = re.compile(r"/profiles/(\d{17})")


# ----------------------------------------------------------------- contracts

def transfer_index(transfers: list[dict], norm, norm_team, parse_date):
    """player -> [(date, from team, to team, first source link)]"""
    idx = defaultdict(list)
    for t in transfers:
        if t.get("namespace", 0) != 0 or not t.get("player"):
            continue
        d = parse_date(t.get("date"))
        if not d:
            continue
        ref = t.get("reference") if isinstance(t.get("reference"), dict) else {}
        url = next((v for k, v in sorted(ref.items()) if not k.endswith("type") and isinstance(v, str) and v.startswith("http")), "")
        idx[norm(t["player"].replace(" ", "_").split("_(")[0])].append(
            (d, norm_team(t.get("fromteam") or ""), norm_team(t.get("toteam") or ""), url))
    return idx


def find_source(tidx, keys, when: date | None, team: str, side: str, norm_team) -> str:
    """Source link of the transfer that moved the player to (or away from) team."""
    if not when:
        return ""
    nt = norm_team(team)
    best = None
    for k in keys:
        for d, frm, to, url in tidx.get(k, []):
            hit = to if side == "to" else frm
            if url and nt and hit and (hit == nt or nt in hit or hit in nt) and abs((d - when).days) <= 45:
                if not best or abs((d - when).days) < abs((best[0] - when).days):
                    best = (d, url)
    return best[1] if best else ""


EMPTY_CONTRACT = {"since": "", "kind": "", "lo": "", "mid": "", "hi": "", "from": "", "to": "", "bench": "", "src": "",
                  "team": "", "p6": None, "p12": None, "flags": [], "rep": "", "rep_src": "", "rep_q": ""}


def contract_info(page: str, sts, status: str, est, tmpl: dict, team_name, tidx, keys, norm_team):
    """Team since, loan, benched since, transfer source, and the estimate from
    contract_model.Estimator: chance of leaving within 6 / 12 months, the months by
    which it's 25/50/75% likely they've left, and the warning signs. kind: signed, loan, benched, trial, free, or "" when nothing is known."""
    cur = [s for s in sts if s["current"] and s["type"] == "player"]
    out = dict(EMPTY_CONTRACT)
    if not cur:
        if status == "free":
            last = max((s for s in sts if s["end"] and s["type"] == "player"), key=lambda s: s["end"], default=None)
            if last:
                out.update(since=last["end"].isoformat(), kind="free", team=last["team"],
                           src=find_source(tidx, keys, last["end"], last["team"], "from", norm_team))
        return out
    parent = next((s for s in cur if s.get("loanedto")), None)
    playing = [s for s in cur if s is not parent]
    pick = lambda xs: sorted(xs, key=lambda s: (s["benched"], -(s["start"] or date.min).toordinal()))[0]
    if parent:
        out["from"] = team_name(parent["team"])
        out["to"] = team_name(tmpl.get(parent["loanedto"].lower(), parent["loanedto"]))
        s = pick(playing) if playing else parent
        out.update(kind="loan", since=s["start"].isoformat() if s["start"] and playing else "", team=s["team"] if playing else "")
        if playing and s["start"]:
            out.update(est.estimate(page, s, loan=True))
            out["src"] = find_source(tidx, keys, s["start"], s["team"], "to", norm_team)
        return out
    s = pick(cur)
    out.update(since=s["start"].isoformat() if s["start"] else "", team=s["team"],
               src=find_source(tidx, keys, s["start"], s["team"], "to", norm_team))
    if LOAN_ROLE.search(s["role"] or ""):
        out["kind"] = "loan"
        if s["start"]:
            out.update(est.estimate(page, s, loan=True))
    elif TEMP_ROLE.search(s["role"] or ""):
        out["kind"] = "trial"
    elif s["benched"]:
        out["kind"] = "benched"
        ina = s.get("inactive")
        out["bench"] = ina.isoformat() if ina else ""
        if s["start"]:
            out.update(est.estimate(page, s if ina else dict(s, inactive=est.today - timedelta(days=1))))
    else:
        out["kind"] = "signed"
        if s["start"]:
            out.update(est.estimate(page, s))
    return out


def add_reported(c: dict, rows: list[dict], team_name, norm_team, today: date, late: list, rumoured: list | None = None):
    """A contract end for the team the player is on now: one the team or player announced
    (data/contracts/reported.csv) first; otherwise the newest one mentioned in news or by insiders
    (rumours.csv, kind contract; build_fees.contract_rumours), marked low confidence (rep_q "low")."""
    if not c["team"] or c["kind"] in ("free", ""):
        return
    nt = norm_team(c["team"])
    on_team = lambda rs: [r for r in rs or [] if norm_team(r.get("team") or "") and
                          (norm_team(r["team"]) == nt or norm_team(r["team"]) in nt or nt in norm_team(r["team"]))]
    mine, q = on_team(rows), ""
    if mine:
        r = max(mine, key=lambda r: r["ends"])
    else:
        heard = sorted(on_team(rumoured), key=lambda r: r["said"])
        if not heard or heard[-1]["stage"] in ("denied", "dead"):
            return
        r, q = heard[-1], "low"
    if r["ends"] < today.isoformat()[:len(r["ends"])]:
        late.append(f"{r['page']} ({team_name(c['team'])}): {'rumoured' if q else 'reported'} end {r['ends']} has passed")
        return
    c["rep"], c["rep_src"], c["rep_q"] = r["ends"], r.get("source") or "", q


def pack_contract(c: dict, team_name) -> list:
    """0 since, 1 kind, 2-4 months by which it's 25/50/75% likely they've left, 5 loan from,
    6 loan to, 7 benched since, 8 source, 9 chance of leaving within 6 months (%),
    10 within 12 months (%), 11 warning signs, 12 reported end, 13 its source, 14 its confidence
    ("" announced by the team or player, "low" from news or insiders)"""
    return [c["since"], c["kind"], c["lo"], c["mid"], c["hi"], c["from"], c["to"], c["bench"], c["src"],
            c["p6"], c["p12"], ",".join(c["flags"]), c["rep"], c["rep_src"], c.get("rep_q", "")]


# -------------------------------------------------------------------- FACEIT

def load_faceit(root: Path):
    d = root / "data" / "faceit"
    if not (d / "players.json.gz").exists() and not (d / "rankings.json.gz").exists():
        return None
    out = {}
    for name in ("links", "players", "rankings", "details", "elo", "form"):
        f = d / f"{name}.json.gz"
        out[name] = json.load(gzip.open(f, "rt", encoding="utf-8")) if f.exists() else {}
    st = d / "_state.json"
    out["state"] = json.loads(st.read_text()) if st.exists() else {}
    return out


def profile_faceit(p: dict) -> tuple[str, list[str]]:
    links = p.get("links") if isinstance(p.get("links"), dict) else {}
    m = UUID.search(links.get("faceitdb") or "")
    steam = [x.group(1) for x in (STEAM.search(links.get(k) or "") for k in ("steam64ID", "steam64ID2")) if x]
    return (m.group(0) if m else ""), steam


def elo_change(hist: list, today: date, days: int = 30):
    if not hist:
        return None
    now = hist[-1][1]
    target = (today - timedelta(days=days)).isoformat()
    older = [h for h in hist if h[0] <= (today - timedelta(days=21)).isoformat()]
    if not older or now is None:
        return None
    past = min(older, key=lambda h: abs(date.fromisoformat(h[0]).toordinal() - date.fromisoformat(target).toordinal()))
    return None if past[1] is None else int(now - past[1])


# ------------------------------------------------------------- hidden gems

# Radar row fields 24-27 (added 18 Dec 2026): form, gem score, reasons, flags.
FORM_KEYS = ("n", "n30", "wr", "adr", "lo", "hi", "adrl", "tr", "kr", "mk", "hs", "maps")
GEM_MIN_MATCHES = 30
GEM_WEIGHTS = {"level": 0.25, "climb": 0.20, "form": 0.35, "active": 0.10, "age": 0.10}


def pack_form(f: dict | None) -> list:
    return [f.get(k) for k in FORM_KEYS] if f and f.get("n") else []


def _pct_rank(vals: list) -> list:
    """Each value's share of the others it beats (0..1, ties count half); None stays None."""
    have = sorted(v for v in vals if v is not None)
    if not have:
        return [None] * len(vals)
    n = len(have)
    return [None if v is None else (bisect_left(have, v) + (bisect_right(have, v) - bisect_left(have, v)) / 2) / n for v in vals]


def _age_part(age):
    if age is None:
        return 0.5
    return 1.0 if age <= 17 else 0.85 if age <= 19 else 0.65 if age <= 21 else 0.45 if age <= 23 else 0.2


def gem_scores(rows: list, today: date) -> None:
    """Adds fields 25 (score 0-100 or None), 26 (reasons [[code, value], ...], strongest
    first, at most 3) and 27 (flags) to radar rows that already have field 24 (form).
    Only level 10 players outside the pro pool with 30+ recent 5v5 matches and a match
    in the last 45 days get a score; each part is a percentile among them."""
    active_from = (today - timedelta(days=45)).isoformat()
    new_from = (today - timedelta(days=183)).isoformat()[:7]
    idx = []
    for i, r in enumerate(rows):
        r += [None, [], []]
        f = dict(zip(FORM_KEYS, r[24])) if r[24] else {}
        if r[3] == "pool" or not f or (f.get("n") or 0) < GEM_MIN_MATCHES or (r[20] or "") < active_from:
            continue
        if r[3] == "none" and r[22] and r[22] >= new_from:
            r[27].append("new")     # a new account outside Liquipedia: often a second account
            continue
        idx.append(i)
    if not idx:
        return
    F = [dict(zip(FORM_KEYS, rows[i][24])) for i in idx]
    col = lambda vals: dict(zip(idx, _pct_rank(vals)))
    lvl = {}
    by_region = defaultdict(list)
    for i in idx:
        by_region[rows[i][13] or ""].append(i)
    for reg, members in by_region.items():
        group = members if len(members) >= 30 else idx
        pr = dict(zip(group, _pct_rank([rows[j][11] for j in group])))
        lvl.update({m: pr[m] for m in members})
    climb = col([rows[i][21] for i in idx])
    p = {k: col([f.get(k) for f in F]) for k in ("wr", "adr", "lo", "adrl", "tr", "mk")}
    for i, f in zip(idx, F):
        r = rows[i]
        form_parts = [p[k][i] for k in ("wr", "adr", "lo", "adrl", "tr") if p[k][i] is not None]
        parts = {"level": lvl.get(i) if lvl.get(i) is not None else 0.5,
                 "climb": climb[i] if climb[i] is not None else 0.5,
                 "form": sum(form_parts) / len(form_parts) if form_parts else 0.5,
                 "active": min(1.0, (f.get("n30") or 0) / 25),
                 "age": _age_part(r[2])}
        r[25] = round(100 * sum(GEM_WEIGHTS[k] * v for k, v in parts.items()))
        why = []
        if r[21] is not None and r[21] >= 100 and (climb[i] or 0) >= 0.85:
            why.append((climb[i], "climb", r[21]))
        if r[15] and r[15] <= 25:
            why.append((1 - r[15] / 60, "cty", r[15]))
        if (f.get("wr") or 0) >= 57 and f["n"] >= 50:
            why.append((p["wr"][i], "win", f["wr"]))
        for k, code, cut in (("lo", "floor", 0.85), ("adrl", "loss", 0.85), ("adr", "adr", 0.9), ("mk", "mk", 0.9)):
            if p[k][i] is not None and p[k][i] >= cut:
                why.append((p[k][i] - 0.01, code, f[k]))
        if f.get("tr") is not None and f["tr"] >= 6 and (p["tr"][i] or 0) >= 0.8:
            why.append((p["tr"][i], "rise", f["tr"]))
        if (f.get("n30") or 0) >= 40:
            why.append((0.8, "act", f["n30"]))
        if r[2] is not None and r[2] <= 19:
            why.append((0.9, "young", r[2]))
        r[26] = [[c, v] for _, c, v in sorted(why, key=lambda x: -x[0])[:3]]


def age_on(birth: str, today: date):
    try:
        b = date.fromisoformat(birth[:10])
    except (TypeError, ValueError):
        return None
    if b.year < 1950:
        return None
    return today.year - b.year - ((today.month, today.day) < (b.month, b.day))


# ------------------------------------------------------------ women's circuit

# Team pages that are clearly women's teams by name. Many women's teams have plain
# names, so the set grows from rosters: a player whose playing time is at least 40% on
# women's teams counts as a women's-circuit player, and a team (4+ players) where at
# least 60% of the players are counts as a women's team. Repeated until nothing changes.
WOMENS_TEAM = re.compile(r"female|women|ladies|girls|valkyr|athena|_oya$|equipa|let_her_cook|^(nip|tsm)_impact$"
                         r"|shimmer|javelins|^(flyquest|counter_logic_gaming|team_one)_red$", re.I)


def womens_circuit(stints_by_player: dict):
    """(women's team pages, women's-circuit player pages), from Liquipedia rosters."""
    days = defaultdict(Counter)
    for page, sts in stints_by_player.items():
        for s in sts:
            if s["type"] == "player" and s["start"] and s["end"] and s["end"] >= s["start"]:
                days[page][s["team"]] += max(1, (s["end"] - s["start"]).days)
    members = defaultdict(set)
    for page, c in days.items():
        for t in c:
            members[t].add(page)
    teams = {t for t in members if WOMENS_TEAM.search(t)}
    players: set[str] = set()
    for _ in range(10):
        players = {p for p, c in days.items() if sum(v for t, v in c.items() if t in teams) >= 0.4 * sum(c.values())}
        new = {t for t, m in members.items() if len(m) >= 4 and len(m & players) / len(m) >= 0.6} - teams
        if not new:
            break
        teams |= new
    # Some organisations keep their men's and women's rosters on one page. There, a
    # stint counts as women's when most of the players it overlapped with are.
    by_team = defaultdict(list)
    for page, sts in stints_by_player.items():
        for s in sts:
            if s["type"] == "player" and s["start"] and s["end"] and s["end"] >= s["start"]:
                by_team[s["team"]].append((page, s["start"], s["end"]))
    extra = set()
    for page, c in days.items():
        if page in players:
            continue
        wdays = sum(v for t, v in c.items() if t in teams)
        for t in c:
            if t in teams:
                continue
            for pg, a, b in by_team[t]:
                if pg != page:
                    continue
                mates = {q for q, a2, b2 in by_team[t] if q != page and (min(b, b2) - max(a, a2)).days >= 14}
                if len(mates) >= 3 and len(mates & players) / len(mates) >= 0.6:
                    wdays += max(1, (b - a).days)
        if wdays >= 0.4 * sum(c.values()):
            extra.add(page)
    return teams, players | extra
