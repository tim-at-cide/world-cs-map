"""How likely a player is to leave their team soon, for the Players tab and the map.

Real contract dates in Counter-Strike aren't public, so this is an estimate learned
from Liquipedia's roster history: every player stint on a pro team (a team any map
player has played for) since 2019, month by month. For each month a player was on a
team, it looks at what was known then and whether they left within the next 6 and
12 months. Two logistic regressions learn those chances directly from:

  time on the team     months on the team, or months benched; on loan
  time of year         the month
  team level           prize money the team's players won the year before
  region               the player's Liquipedia region
  own history          how long the player's earlier stints lasted
  teammates leaving    how many teammates left in the last 6 months

A third, month-by-month model (no "teammates leaving", since future departures
aren't known) gives the months by which it's 25/50/75% likely they've left, shifted
to agree with the 12-month chance.

Other warning signs were tried and left out because they didn't make the estimate
better: new signings, 6+ active players, a new teammate with the same role, and the
team's prize money halving. scripts/contract_backtest.py checks all of this against
what really happened and writes docs/contract-backtest.md.

Publicly reported contract ends (data/contracts/reported.csv, kept by hand) are
shown next to the estimate, with their source.
"""
from __future__ import annotations

import bisect
import csv
import math
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np

LOAN_ROLE = re.compile(r"loan", re.I)
TEMP_ROLE = re.compile(r"stand-?in|trial|substitute|backup", re.I)
SINCE = date(2019, 1, 1)        # player-months before this aren't used
MIN_DAYS = 14                   # shorter finished stints are left out
MONTH = 30.44
HORIZON = 72                    # months looked ahead

TENURE_EDGES = [0, 2, 4, 6, 9, 12, 15, 18, 24, 30, 36, 48]
BENCH_EDGES = [0, 2, 4, 7, 13]
MONEY_EDGES = [(1, "tl1"), (10_000, "tl2"), (50_000, "tl3"), (200_000, "tl4"), (1_000_000, "tl5")]
REGIONS = {"Europe": "", "CIS": "rg_cis", "North America": "rg_na", "South America": "rg_sa",
           "East Asia": "rg_asia", "Southeast Asia": "rg_asia", "South Asia": "rg_asia",
           "Oceania": "rg_oce", "Middle East": "rg_mea", "Africa": "rg_mea"}

# Feature groups; the backtest switches them on one by one
GROUPS = {
    "season": [f"m{m:02d}" for m in range(2, 13)],
    "level": ["tl0", "tl1", "tl3", "tl4", "tl5"],
    "region": sorted({v for v in REGIONS.values() if v}) + ["rg_x"],
    "history": ["rookie", "hopper", "stayer"],
    "left": ["left1", "left2", "left3"],
    # tested, but they don't make the estimate better (docs/contract-backtest.md)
    "other": ["joined1", "joined2", "roster6", "roster4", "role", "drop"],
}
ALL_GROUPS = list(GROUPS)
USED = ["season", "level", "region", "history", "left"]     # what the map uses
TIMING = ["season", "level", "region", "history"]            # for the month-by-month timing
# Shown on a player when they're on and raise the chance of leaving
SHOWN = ["bench", "left1", "left2", "left3", "hopper"]


def month_start(d: date) -> date:
    return d.replace(day=1)


def add_months(d: date, k: int) -> date:
    y, m = divmod(d.month - 1 + k, 12)
    return date(d.year + y, m + 1, 1)


def months_between(a: date, b: date) -> int:
    return max(0, int((b - a).days // MONTH))


def bucket(x: int, edges: list[int], prefix: str) -> str:
    i = bisect.bisect_right(edges, x) - 1
    return f"{prefix}{edges[i]}"


def ym(d: date | None) -> str:
    return d.strftime("%Y-%m") if d else ""


class Roster:
    """Everything the model reads, built once from the Liquipedia stints."""

    def __init__(self, stints_by_player: dict, P: dict, teams: set[str], today: date):
        self.today = today
        self.P = P
        self.teams = teams
        # nationality -> most common Liquipedia region, for people with no player row
        votes = defaultdict(Counter)
        for p in P.values():
            if p.get("nationality") and p.get("region"):
                votes[p["nationality"]][p["region"]] += 1
        nat_region = {n: c.most_common(1)[0][0] for n, c in votes.items()}
        self.region, self.roles, self.history = {}, {}, {}
        self.by_team = defaultdict(list)        # team -> [(page, start, leave, inactive, loan)]
        self.stints = []                         # what the model learns from
        for page, sts in stints_by_player.items():
            p = P.get(page) or {}
            nat = p.get("nationality") or next((s.get("nat") for s in sts if s.get("nat")), "")
            self.region[page] = p.get("region") or nat_region.get(nat, "")
            self.roles[page] = player_roles(p)
            own = sorted((s for s in sts if s["type"] == "player" and s["start"] and not TEMP_ROLE.search(s["role"] or "")),
                         key=lambda s: s["start"])
            done = [(s["start"], s["leave"]) for s in own if s["leave"] and (s["leave"] - s["start"]).days >= 30]
            self.history[page] = done
            for s in own:
                if s["team"] not in teams:
                    continue
                if not s["current"] and not s["leave"]:
                    continue        # former, but no leave date: unknown
                if s["leave"] and (s["leave"] - s["start"]).days < MIN_DAYS:
                    continue
                loan = bool(s.get("loanedto")) or bool(LOAN_ROLE.search(s["role"] or ""))
                self.by_team[s["team"]].append((page, s["start"], s["leave"], s.get("inactive"), loan))
                if (s["leave"] or today) >= SINCE and not s.get("rough"):
                    self.stints.append((page, s))
        self.joins, self.leaves = {}, {}
        for team, xs in self.by_team.items():
            self.joins[team] = sorted((st, pg) for pg, st, lv, ina, ln in xs)
            self.leaves[team] = sorted((lv, pg) for pg, st, lv, ina, ln in xs if lv)
        self.money = team_money(stints_by_player, P, teams)

    # ---- one player-month's features
    def features(self, page: str, s: dict, r: date, known: date, loan: bool | None = None) -> list[str]:
        """Names of the features that are on for stint s at date r, using only what
        happened before date `known` (r itself for past months, today for forecasts).
        Strictly before: Liquipedia often dates a move to the 1st of its month, so a
        teammate "leaving on the 1st" may really have left later that month."""
        k = min(r, known)
        f = []
        ina = s.get("inactive")
        if ina and ina < k:
            f.append(bucket(months_between(ina, r), BENCH_EDGES, "b"))
        else:
            f.append(bucket(months_between(s["start"], r), TENURE_EDGES, "t"))
        if r.month > 1:
            f.append(f"m{r.month:02d}")
        # team level: prize money its players won in the last full year known
        last_full = known.year if known >= date(known.year, 11, 15) else known.year - 1
        y = min(r.year - 1, last_full)
        m1, m2 = self.money.get((s["team"], y), 0), self.money.get((s["team"], y - 1), 0)
        f.append("tl0" if m1 <= 0 else next((n for lo, n in reversed(MONEY_EDGES) if m1 >= lo)))
        if m2 >= 20_000 and m1 < m2 / 2:
            f.append("drop")
        rg = self.region.get(page, "")
        f.append(REGIONS.get(rg, "rg_x") if rg else "rg_x")
        prev = [(a, b) for a, b in self.history.get(page, []) if b <= s["start"]]
        if not prev:
            f.append("rookie")
        else:
            avg = sum((b - a).days for a, b in prev) / len(prev) / MONTH
            f.append("hopper" if avg < 9 else "stayer" if avg >= 18 else "")
        team = s["team"]
        left = self._count(self.leaves.get(team, []), r - timedelta(days=182), k, page)
        if left:
            f.append(f"left{min(left, 3)}")
        joined = self._count(self.joins.get(team, []), r - timedelta(days=91), k, page)
        if joined:
            f.append(f"joined{min(joined, 2)}")
        active, clash = 1, False
        mine = self.roles.get(page, set()) & {"awp", "igl"}
        for pg, st, lv, i2, ln in self.by_team.get(team, ()):
            if pg != page and st < k and (lv is None or lv >= k) and not ln and not (i2 and i2 < k):
                active += 1
                if mine and st > r - timedelta(days=182) and st > s["start"] and self.roles.get(pg, set()) & mine:
                    clash = True
        if active >= 6:
            f.append("roster6")
        elif active <= 4:
            f.append("roster4")
        if clash:
            f.append("role")
        if loan if loan is not None else (bool(s.get("loanedto")) or bool(LOAN_ROLE.search(s["role"] or ""))):
            f.append("loan")
        return [x for x in f if x]

    @staticmethod
    def _count(events, lo: date, hi: date, page: str) -> int:
        """Events by other players with lo <= date < hi."""
        i = bisect.bisect_left(events, (lo, ""))
        j = bisect.bisect_left(events, (hi, ""))
        return sum(1 for d, pg in events[i:j] if pg != page)

    # ---- training rows
    def ahead(self, rows, months: int, cutoff: date):
        """(features, left within `months`) for each player-month whose next `months`
        months had passed by `cutoff`."""
        out = []
        for m, idx, feats, _ in rows:
            end = add_months(m, months)
            if end > cutoff:
                continue
            leave = self.stints[idx][1]["leave"]
            out.append((feats, 1 if leave and leave < end else 0))
        return out

    def rows(self):
        """Every player-month from SINCE to today: (month start, stint index, features, left)."""
        out = []
        for idx, (page, s) in enumerate(self.stints):
            first = max(month_start(s["start"]), SINCE)
            last = month_start(s["leave"]) if s["leave"] else month_start(self.today)
            m = first
            while m <= last:
                r = max(m, s["start"])
                if s["leave"] is None and m == month_start(self.today) and self.today.day < 20:
                    break       # this month has barely started
                left = 1 if s["leave"] and month_start(s["leave"]) == m else 0
                out.append((m, idx, self.features(page, s, r, r), left))
                m = add_months(m, 1)
        return out


def player_roles(p: dict) -> set[str]:
    ex = p.get("extradata") if isinstance(p.get("extradata"), dict) else {}
    rs = ex.get("roles")
    vals = list(rs.values()) if isinstance(rs, dict) else [ex.get("role"), ex.get("role2")]
    out = set()
    for v in vals:
        v = (v or "").lower()
        if v.startswith("awp"):
            out.add("awp")
        elif v in ("igl", "in-game leader", "captain"):
            out.add("igl")
        elif v:
            out.add(v)
    return out


def team_money(stints_by_player: dict, P: dict, teams: set[str]) -> dict:
    """(team, year) -> prize money its players won that year, each player's year
    split over their teams by days on each."""
    out = defaultdict(float)
    for page, sts in stints_by_player.items():
        eby = (P.get(page) or {}).get("earningsbyyear")
        if not isinstance(eby, dict) or not eby:
            continue
        own = [s for s in sts if s["type"] == "player" and s["start"]]
        for ys, amount in eby.items():
            try:
                y, amount = int(ys), float(amount or 0)
            except (TypeError, ValueError):
                continue
            if amount <= 0:
                continue
            a, b = date(y, 1, 1), date(y, 12, 31)
            days = {}
            for s in own:
                e = s["leave"] or s["end"] or b
                d = (min(e, b) - max(s["start"], a)).days
                if d > 0:
                    days[s["team"]] = days.get(s["team"], 0) + d
            tot = sum(days.values())
            for team, d in days.items():
                if team in teams:
                    out[(team, y)] += amount * d / tot
    return out


# ------------------------------------------------------------------- model

class Model:
    def __init__(self, groups: list[str] = ALL_GROUPS, lam: float = 2.0):
        self.groups = groups
        self.lam = lam
        base = [f"t{e}" for e in TENURE_EDGES] + [f"b{e}" for e in BENCH_EDGES] + ["loan"]
        self.cols = base + [c for g in groups for c in GROUPS[g]]
        self.col = {c: i for i, c in enumerate(self.cols)}
        self.pen = np.array([0.0 if c in base else 1.0 for c in self.cols])
        self.beta = np.zeros(len(self.cols))

    def vec(self, feats: list[str]) -> tuple[int, ...]:
        return tuple(sorted(self.col[f] for f in feats if f in self.col))

    def fit(self, rows) -> "Model":
        """rows: (features, left). Logistic regression, Newton steps, light L2."""
        agg = defaultdict(lambda: [0, 0])
        for feats, y in rows:
            a = agg[self.vec(feats)]
            a[0] += 1
            a[1] += y
        keys = list(agg)
        X = np.zeros((len(keys), len(self.cols)))
        for i, k in enumerate(keys):
            X[i, list(k)] = 1.0
        n = np.array([agg[k][0] for k in keys], float)
        y = np.array([agg[k][1] for k in keys], float)
        b = np.zeros(len(self.cols))
        b[:] = math.log(max(y.sum(), 1) / max(n.sum() - y.sum(), 1)) * (1 - self.pen)
        for _ in range(50):
            p = 1 / (1 + np.exp(-np.clip(X @ b, -30, 30)))
            g = X.T @ (y - n * p) - self.lam * self.pen * b
            H = (X.T * (n * p * (1 - p))) @ X + np.diag(self.lam * self.pen + 1e-6)
            step = np.linalg.solve(H, g)
            b += step
            if np.abs(step).max() < 1e-7:
                break
        self.beta = b
        self.n_months, self.n_left = int(n.sum()), int(y.sum())
        return self

    def z(self, feats: list[str]) -> float:
        return float(sum(self.beta[i] for i in self.vec(feats)))

    def hazard(self, feats: list[str]) -> float:
        return 1 / (1 + math.exp(-min(max(self.z(feats), -30), 30)))

    def effect(self, feat: str) -> float:
        return float(self.beta[self.col[feat]]) if feat in self.col else 0.0


def month_features(roster: Roster, page: str, s: dict, at: date, loan: bool | None = None,
                   start_from: date | None = None, horizon: int = HORIZON) -> list[list[str]]:
    """Features for the rest of this month and each month after, as known on `at`.
    start_from: when the clock started, if not the stint start (a loan's playing stint)."""
    if start_from:
        s = dict(s, start=start_from)
    m0 = month_start(at)
    return [roster.features(page, s, at if k == 0 else add_months(m0, k), at, loan) for k in range(horizon + 1)]


class Curve:
    """Month-by-month chances of leaving from date `at`: month 0 is the rest of this
    month, then whole months. shift moves every month's log-odds by the same amount."""

    def __init__(self, z: np.ndarray, at: date, shift: float = 0.0):
        self.at, self.m0 = at, month_start(at)
        dim = (add_months(self.m0, 1) - self.m0).days
        self.w0 = (dim - at.day + 1) / dim          # share of this month still to come
        self.h = 1 / (1 + np.exp(-np.clip(z + shift, -30, 30)))
        hw = self.h.copy()
        hw[0] *= self.w0
        self.surv = np.cumprod(1 - hw)
        self.monthly = np.concatenate([[1.0], self.surv[:-1]]) * hw

    def within(self, months: int) -> float:
        """Chance of leaving within `months` months of `at`."""
        return float(1 - self.surv[months - 1] * (1 - self.h[months] * (1 - self.w0)))

    def timing(self) -> dict:
        q = []
        for frac in (0.75, 0.5, 0.25):
            k = next((i for i, v in enumerate(self.surv) if v <= frac), None)
            q.append(ym(add_months(self.m0, int(k))) if k is not None else "")
        return {"lo": q[0], "mid": q[1], "hi": q[2]}


def forecast(model: Model, feats: list[list[str]], at: date) -> dict:
    """Chances from the month-by-month model alone (the backtest compares this)."""
    c = Curve(np.array([model.z(f) for f in feats]), at)
    return {"p6": c.within(6), "p12": c.within(12) if len(feats) > 12 else None, **c.timing()}


class Estimator:
    """What the map shows. The chances of leaving within 6 and 12 months come from
    models that learned those directly from what was known at the time (honest
    percentages, see docs/contract-backtest.md). The months by which it's 25/50/75%
    likely they've left come from a month-by-month model, nudged so it agrees with the
    12-month chance. by_month: how busy each calendar month is for moves (1 = average)."""

    def __init__(self, roster: Roster, today: date):
        self.roster, self.today = roster, today
        rows = roster.rows()
        cut = month_start(today)
        self.m6 = Model(USED).fit(roster.ahead(rows, 6, cut))
        self.m12 = Model(USED).fit(roster.ahead(rows, 12, cut))
        self.timing = Model(TIMING).fit([(f, y) for m, i, f, y in rows])
        self.n = {"stints": len(roster.stints), "player_months": len(rows), "moves": sum(r[3] for r in rows)}
        on, left = Counter(), Counter()
        for m, i, f, y in rows:
            on[m.month] += 1
            left[m.month] += y
        avg = sum(left.values()) / max(sum(on.values()), 1)
        self.n["by_month"] = [round(left[k] / on[k] / avg, 2) if on[k] else 1.0 for k in range(1, 13)]

    def estimate(self, page: str, s: dict, loan: bool | None = None, start_from: date | None = None) -> dict:
        at = self.today
        feats = month_features(self.roster, page, s, at, loan, start_from)
        p6 = self.m6.hazard(feats[0])
        p12 = max(self.m12.hazard(feats[0]), p6)
        z = np.array([self.timing.z(f) for f in feats])
        lo, hi = -8.0, 8.0
        for _ in range(40):                 # shift the curve until it says p12 at 12 months
            mid = (lo + hi) / 2
            if Curve(z, at, mid).within(12) < p12:
                lo = mid
            else:
                hi = mid
        out = Curve(z, at, (lo + hi) / 2).timing()
        on = {"bench" if f[0] == "b" and f[1:].isdigit() else f for f in feats[0]}
        if months_between(start_from or s["start"], at) >= 24:
            on.discard("hopper")        # early-career moves say little about a player settled for 2+ years
        out["flags"] = [f for f in SHOWN if f in on and (f == "bench" or self.m12.effect(f) > 0.05)]
        out["p6"], out["p12"] = round(100 * p6), round(100 * p12)
        return out


# ---------------------------------------------------- the earlier estimate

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


def km_at(curve, t: int) -> float:
    return next((s for x, s in reversed(curve) if x <= t), 1.0)


class Tenure:
    """The estimate used until Dec 2026, kept for the backtest: Kaplan-Meier curves of
    how long map players' stints since 2019 lasted (regular, benched, loans)."""

    def __init__(self, stints_by_player: dict, pages, today: date, since: date = SINCE):
        self.today = today
        reg, bench, loan = [], [], []
        for page in pages:
            for s in stints_by_player.get(page, []):
                if s["type"] != "player" or not s["start"] or s["start"] < since or s["start"] >= today:
                    continue
                leave = s["leave"] if s["leave"] and s["leave"] < today else None
                if not leave and not s["current"] and not (s["leave"] and s["leave"] >= today):
                    continue
                if leave:
                    if (leave - s["start"]).days < 14:
                        continue
                    dur, ended = (leave - s["start"]).days, 1
                else:
                    dur, ended = (today - s["start"]).days, 0
                if s.get("loanedto") or LOAN_ROLE.search(s["role"] or ""):
                    loan.append((dur, ended))
                    continue
                if TEMP_ROLE.search(s["role"] or ""):
                    continue
                reg.append((dur, ended))
                ina = s.get("inactive")
                if ina and s["start"] <= ina < today:
                    bench.append(((leave - ina).days, 1) if leave and leave >= ina else ((today - ina).days, 0))
        self.n = {"stints": len(reg), "benchings": len(bench), "loans": len(loan)}
        self.curves = {"reg": km(reg), "bench": km(bench), "loan": km(loan) if len(loan) >= 40 else km(reg)}

    def chance(self, kind: str, start: date, at: date, days: int) -> float:
        c = self.curves[kind]
        t = max(0, (at - start).days)
        s0 = km_at(c, t)
        return 1 - km_at(c, t + days) / s0 if s0 > 0 else 1.0


# ------------------------------------------------- reported contract ends

def load_reported(path: Path) -> dict[str, list[dict]]:
    """Liquipedia page -> rows of data/contracts/reported.csv"""
    out = defaultdict(list)
    if not path.exists():
        return out
    with path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(line for line in fh if not line.startswith("#")):
            page = (row.get("page") or "").strip().replace(" ", "_")
            end = (row.get("ends") or "").strip()
            if page and re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", end):
                out[page].append({k: (v or "").strip() for k, v in row.items()})
    return out
