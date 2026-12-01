"""Contract estimates, FACEIT links and the talent radar, for build_map.py.

Contracts
  Real contract dates in Counter-Strike aren't public. What is public: when a player
  joined (Liquipedia rosters), loans and benchings, and the transfer announcement.
  The estimated end comes from how long similar Liquipedia roster stints lasted
  (Kaplan-Meier, so stints still running count too): given how long a player has
  been on the team, the date by which half of similar stints had ended, with the
  25% and 75% dates as the range. Benchings and loans get their own curves.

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


# ------------------------------------------------------------- tenure curves

def km(obs: list[tuple[int, int]]) -> list[tuple[int, float]]:
    """Kaplan-Meier survival curve from (days, ended) pairs."""
    obs = sorted(obs)
    at_risk, s, out, i = len(obs), 1.0, [(0, 1.0)], 0
    while i < len(obs):
        t, ended, n = obs[i][0], 0, 0
        while i < len(obs) and obs[i][0] == t:
            ended += obs[i][1]; n += 1; i += 1
        if ended and at_risk:
            s *= 1 - ended / at_risk
            out.append((t, s))
        at_risk -= n
    return out


def after(curve, t: int, frac: float) -> int | None:
    """Days at which the share of stints still running, among those that lasted t
    days, falls to frac. None when the data never gets that low."""
    st = next((s for x, s in reversed(curve) if x <= t), 1.0)
    if st <= 0:
        return None
    for x, s in curve:
        if x > t and s / st <= frac:
            return x
    return None


class Tenure:
    def __init__(self, stints_by_player: dict, pages, today: date, since: date = date(2019, 1, 1)):
        self.today = today
        reg, bench, loan = [], [], []
        for page in pages:
            for s in stints_by_player.get(page, []):
                if s["type"] != "player" or not s["start"] or s["start"] < since:
                    continue
                if s["current"]:
                    dur, ended = (today - s["start"]).days, 0
                elif s["end"] and (s["end"] - s["start"]).days >= 14:
                    dur, ended = (s["end"] - s["start"]).days, 1
                else:
                    continue
                if s.get("loanedto") or LOAN_ROLE.search(s["role"] or ""):
                    loan.append((dur, ended))
                    continue
                if TEMP_ROLE.search(s["role"] or ""):
                    continue
                reg.append((dur, ended))
                ina = s.get("inactive")
                if ina and ina >= s["start"]:
                    if s["current"]:
                        bench.append(((today - ina).days, 0))
                    elif s["end"] and s["end"] >= ina:
                        bench.append(((s["end"] - ina).days, 1))
        self.n = {"stints": len(reg), "benchings": len(bench), "loans": len(loan)}
        self.curves = {"reg": km(reg), "bench": km(bench), "loan": km(loan) if len(loan) >= 40 else km(reg)}

    def estimate(self, kind: str, start: date | None):
        """(lo, mid, hi) as YYYY-MM, or empty strings where the data runs out."""
        if not start:
            return "", "", ""
        c = self.curves[kind]
        t = max(0, (self.today - start).days)
        out = []
        for frac in (0.75, 0.5, 0.25):
            d = after(c, t, frac)
            out.append((start + timedelta(days=d)).strftime("%Y-%m") if d is not None else "")
        return tuple(out)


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


def contract_info(sts, status: str, tenure: Tenure, tmpl: dict, team_name, tidx, keys, norm_team):
    """[since, kind, est lo, est mid, est hi, loan from, loan to, benched since, source]
    kind: signed, loan, benched, trial, free, or "" when nothing is known."""
    cur = [s for s in sts if s["current"] and s["type"] == "player"]
    out = {"since": "", "kind": "", "lo": "", "mid": "", "hi": "", "from": "", "to": "", "bench": "", "src": "", "team": ""}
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
        if playing:
            out["lo"], out["mid"], out["hi"] = tenure.estimate("loan", s["start"])
            out["src"] = find_source(tidx, keys, s["start"], s["team"], "to", norm_team)
        return out
    s = pick(cur)
    out.update(since=s["start"].isoformat() if s["start"] else "", team=s["team"],
               src=find_source(tidx, keys, s["start"], s["team"], "to", norm_team))
    if LOAN_ROLE.search(s["role"] or ""):
        out["kind"] = "loan"
        out["lo"], out["mid"], out["hi"] = tenure.estimate("loan", s["start"])
    elif TEMP_ROLE.search(s["role"] or ""):
        out["kind"] = "trial"
    elif s["benched"]:
        out["kind"] = "benched"
        ina = s.get("inactive")
        out["bench"] = ina.isoformat() if ina else ""
        if ina:
            out["lo"], out["mid"], out["hi"] = tenure.estimate("bench", ina)
    else:
        out["kind"] = "signed"
        out["lo"], out["mid"], out["hi"] = tenure.estimate("reg", s["start"])
    return out


def pack_contract(c: dict, team_name) -> list:
    return [c["since"], c["kind"], c["lo"], c["mid"], c["hi"], c["from"], c["to"], c["bench"], c["src"]]


# -------------------------------------------------------------------- FACEIT

def load_faceit(root: Path):
    d = root / "data" / "faceit"
    if not (d / "players.json.gz").exists() and not (d / "rankings.json.gz").exists():
        return None
    out = {}
    for name in ("links", "players", "rankings", "details", "elo"):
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


def age_on(birth: str, today: date):
    try:
        b = date.fromisoformat(birth[:10])
    except (TypeError, ValueError):
        return None
    if b.year < 1950:
        return None
    return today.year - b.year - ((today.month, today.day) < (b.month, b.day))
