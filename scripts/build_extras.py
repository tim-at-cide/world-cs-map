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
    for name in ("links", "players", "rankings", "ranks", "details", "elo", "form", "detail", "teams", "pairs"):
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


def elo_change(hist: list, today: date, days: int = 30, start: str = ""):
    """Elo now minus about `days` ago, both from this season (readings after `start`)."""
    hist = [h for h in hist if h[0] > start]
    if not hist:
        return None
    now = hist[-1][1]
    target = (today - timedelta(days=days)).isoformat()
    older = [h for h in hist if h[0] <= (today - timedelta(days=21)).isoformat()]
    if not older or now is None:
        return None
    past = min(older, key=lambda h: abs(date.fromisoformat(h[0]).toordinal() - date.fromisoformat(target).toordinal()))
    return None if past[1] is None else int(now - past[1])


# ------------------------------------------------------------- recent form

# Radar row fields 24-25 (18 Dec 2026): form from the last 100 FACEIT 5v5 matches, flags.
# Tim (18 Dec): no combined score; sort on the stats instead to find high-impact players.
FORM_KEYS = ("n", "n30", "wr", "adr", "lo", "hi", "adrl", "tr", "kr", "mk", "hs", "maps", "kd", "cv")
FORM_MIN_MATCHES = 20   # fewer recent 5v5 matches than this: too few to show


def pack_form(f: dict | None) -> list:
    return [f.get(k) for k in FORM_KEYS] if f and (f.get("n") or 0) >= FORM_MIN_MATCHES else []


# The same figures from each player's last 20, 30 and 100 matches, to choose between in the lists (29 Dec 2026):
# map/samples.json, FACEIT id -> {matches chosen: [SAMPLE_KEYS]}
SAMPLE_KEYS = ("n", "wr", "adr", "lo", "hi", "adrl", "avk", "kr", "kd", "mk", "cv")


def pack_samples(f: dict | None) -> dict:
    if not pack_form(f):
        return {}
    return {k: [s.get(x) for x in SAMPLE_KEYS] for k, s in (f.get("samples") or {}).items() if (s.get("n") or 0) >= FORM_MIN_MATCHES}


def pack_queue(pairs: dict, shown: set) -> dict:
    """map/queue.json: two who often queue together on FACEIT (queue_pairs() in fetch_faceit.py), when both are in radar.json.
    ids = FACEIT ids, rows = [place in ids of a, of b, matches together, won, a's median ADR, K/D, b's median ADR, K/D]"""
    two = {k: k.split() for k in pairs}
    two = {k: v for k, v in two.items() if set(v) <= shown}
    ids = sorted({p for v in two.values() for p in v})
    at = {p: i for i, p in enumerate(ids)}
    return {"ids": ids, "rows": sorted([at[a], at[b], pairs[k]["n"], pairs[k]["w"], *pairs[k]["a"], *pairs[k]["b"]] for k, (a, b) in two.items())}


def queue_for(pairs: dict, shown: set, last: dict | None) -> dict:
    """The duos to publish. Without any from a night's run (a local build, or the first days after a change), the ones already there stay,
    less those who aren't shown any more: the site would lose them for a day, and check_data.py would hold the whole build back."""
    if pairs or not last:
        return pack_queue(pairs, shown)
    ids = last["ids"]
    return pack_queue({f"{ids[a]} {ids[b]}": {"n": n, "w": w, "a": s[:2], "b": s[2:]} for a, b, n, w, *s in last["rows"]}, shown)


def add_kills(rows: list, form: dict) -> None:
    """Appends kills per match to field 24 (when it has figures), after consistency; None when it isn't known yet."""
    for r in rows:
        if r[24]:
            r[24].append((form.get(r[9]) or {}).get("avk"))


# Field 26 (18 Dec 2026): from single-match stats of up to the last 50 matches, highest Elo first.
DETAIL_KEYS = ("maps", "rounds", "op", "opw", "cl", "cln", "ud", "ef", "fs", "awp")
DETAIL_MIN_MAPS = 5


def pack_detail(d: dict | None) -> list:
    return [d.get(k) for k in DETAIL_KEYS] if d and (d.get("maps") or 0) >= DETAIL_MIN_MAPS else []


def pack_read(f: dict | None, d: dict | None) -> list:
    """Field 30: the days the form and the Impact figures were read, "" when there are none. Impact counts as read with the
    form when it has all the matches the form is from; otherwise it's the day matches were last added."""
    fm, dt = pack_form(f), pack_detail(d)
    if not fm and not dt:
        return []
    have = {i for c in (d or {}).get("c") or [] for i in c.get("ids") or []}
    ids = (f or {}).get("ids") or []
    whole = ids and all(i in have for i in ids)
    return [f.get("t") or "" if fm else "", ((f.get("t") if whole else d.get("t")) or "") if dt else ""]


# Against strong opponents only (20 Dec 2026, Tim: "choose only against above x elo and that adjusts the stats").
# map/opponents.json: per talent, the same stats from this season's matches (at most the last 50) where the other
# team's average Elo was at least so much. Finished figures, and only from 10+ matches, so no single match shows.
OPP_KEYS = ("from", "n", "opp", "wr", "adr", "lo", "hi", "adrl", "kd", "kr", "mk", "cv", "rounds", "op", "opw", "cl", "cln", "ud", "ef", "fs", "awp", "avk")
OPP_MIN = 10
ADR_STEP = 2          # as in fetch_faceit.py


def _at(hist: dict, q: float) -> float | None:
    """The q-th part (0..1) of the matches, from how many there were at each ADR step: right to within a step."""
    xs = [a + ADR_STEP * (i + .5) / c for a, c in sorted(hist.items()) for i in range(c)]
    if not xs:
        return None
    i = (len(xs) - 1) * q
    lo, hi = int(i), min(int(i) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (i - lo), 1)


def pack_opponents(d: dict | None, start: str) -> list:
    """[[OPP_KEYS], ...], lowest level first: each row holds for every level above the row before it, up to its own.
    The same definitions as the form figures against everyone (parse_form in fetch_faceit.py)."""
    tot = {}
    for c in (d or {}).get("c") or []:
        if c.get("from") == start:
            for k, b in (c.get("b") or {}).items():
                tot.setdefault(int(k), []).append(b)
    out, run, hist = [], None, {"w": {}, "l": {}}
    pct, per = (lambda a, b: round(100 * a / b) if b else None), (lambda a, b, n: round(a / b, n) if b else None)
    for k in sorted(tot, reverse=True):
        for b in tot[k]:
            run = [x + y for x, y in zip(run, b["s"])] if run else b["s"]
            for h in hist:
                for a, c in b[h].items():
                    hist[h][int(a)] = hist[h].get(int(a), 0) + c
        n, r, kills, ec, ew, c1, w1, c2, w2, ud, ef, fc, fs, awp, won, de, mk = run[:17]
        each, sq, esum = run[20:24], run[24:28], run[28]
        if n >= OPP_MIN and r:
            alls = {a: hist["w"].get(a, 0) + hist["l"].get(a, 0) for a in {*hist["w"], *hist["l"]}}
            cvs = [(max(s2 - s1 * s1 / n, 0) / (n - 1)) ** .5 / (s1 / n) for s1, s2 in zip(each, sq) if s1]
            out.append([k, n, round(esum / n), pct(won, n), _at(alls, .5), _at(alls, .1), _at(alls, .9), _at(hist["l"], .5) if sum(hist["l"].values()) >= 5 else None,
                        per(kills, de, 2), per(kills, r, 2), round(100 * mk / r, 1), round(sum(cvs) / 4, 3) if len(cvs) == 4 else None,
                        r, round(100 * ec / r, 1), pct(ew, ec), pct(w1 + w2, c1 + c2), c1 + c2, per(ud, r, 1), per(ef, r, 2), pct(fs, fc), pct(awp, kills), per(kills, n, 1)])
    return out[::-1]


def guess_roles(rows: list) -> None:
    """Appends a role guess to field 26 (when it has figures): AWP when 25%+ of his kills
    are with a sniper; else Entry when he takes opening duels more often than 70% of the
    others; else Utility (called Support until 25 Dec 2026: it finds players who use a lot of
    grenades, not those who play support in a team) when his utility (damage and enemies flashed) beats 70% of the
    others and he takes fewer opening duels than most; else Rifler. The others are the talents,
    for pros too, so that pros coming and going don't change a talent's role."""
    have = [r for r in rows if r[26]]
    tal = [r for r in have if r[3] != "pool"]
    if len(tal) < 20:
        for r in have:
            r[26].append("")
        return
    from bisect import bisect_left
    rank = lambda vals: (lambda up: {id(r): bisect_left(up, x) / len(up) for r, x in zip(have, vals)})(sorted(x for r, x in zip(have, vals) if r[3] != "pool"))
    op = rank([dict(zip(DETAIL_KEYS, r[26]))["op"] or 0 for r in have])
    ut = rank([(dict(zip(DETAIL_KEYS, r[26]))["ud"] or 0) / 10 + (dict(zip(DETAIL_KEYS, r[26]))["ef"] or 0) for r in have])
    for r in have:
        d = dict(zip(DETAIL_KEYS, r[26]))
        role = ("AWP" if (d["awp"] or 0) >= 25 else "Entry" if op[id(r)] >= 0.7
                else "Utility" if ut[id(r)] >= 0.7 and op[id(r)] < 0.5 else "Rifler")
        r[26].append(role)


def add_consistency(rows: list) -> None:
    """Appends a consistency score to field 24 (when it has figures): 0-100, the share of
    talents outside the pool whose stats swing more between matches (cv) than his;
    100 = steadiest. None when the swing isn't known yet."""
    cvi = FORM_KEYS.index("cv")
    have = [r for r in rows if r[24] and r[3] != "pool" and r[24][cvi] is not None]
    vals = sorted(r[24][cvi] for r in have)
    from bisect import bisect_right
    for r in rows:
        if not r[24]:
            continue
        v = r[24][cvi]
        r[24].append(None if v is None or len(vals) < 20 else round(100 * (len(vals) - bisect_right(vals, v)) / len(vals)))


def radar_flags(rows: list, today: date) -> None:
    """Adds field 25 (flags) to radar rows: "new" = a FACEIT account created in the last
    6 months with no Liquipedia page, which is often a second account."""
    new_from = (today - timedelta(days=183)).isoformat()[:7]
    for r in rows:
        r[25] = ["new"] if r[3] == "none" and r[22] and r[22] >= new_from else []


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
